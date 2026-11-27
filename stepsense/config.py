"""Configuration loading with validated overrides.

A config is the default YAML deep-merged with an optional override YAML and with
``section.key=value`` command-line overrides. Unknown keys are rejected so that typos
cannot silently change an experiment.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Iterable

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "configs" / "stepsense.yaml"


class ConfigError(ValueError):
    """Raised for invalid configuration files or overrides."""


class Config(dict):
    """Nested dict with attribute access (``cfg.model.hidden``)."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(f"config has no key '{name}'") from exc

    def __setattr__(self, name: str, value: Any) -> None:
        self[name] = value

    def __deepcopy__(self, memo):
        return Config(_wrap(copy.deepcopy(dict(self), memo)))

    def to_dict(self) -> dict:
        return _unwrap(self)


def _wrap(obj: Any) -> Any:
    if isinstance(obj, dict):
        return Config({k: _wrap(v) for k, v in obj.items()})
    if isinstance(obj, list):
        return [_wrap(v) for v in obj]
    return obj


def _unwrap(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _unwrap(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_unwrap(v) for v in obj]
    return obj


def _merge(base: dict, override: dict, path: str = "") -> dict:
    out = dict(base)
    for key, value in override.items():
        full = f"{path}.{key}" if path else key
        if key not in base:
            raise ConfigError(f"unknown config key '{full}'")
        if isinstance(base[key], dict) and isinstance(value, dict):
            out[key] = _merge(base[key], value, full)
        elif isinstance(base[key], dict) and not isinstance(value, dict):
            raise ConfigError(f"config key '{full}' must be a mapping")
        else:
            out[key] = value
    return out


def _parse_override(item: str) -> dict:
    if "=" not in item:
        raise ConfigError(f"override '{item}' must look like section.key=value")
    key, raw = item.split("=", 1)
    value = yaml.safe_load(raw)
    parts = [p for p in key.strip().split(".") if p]
    if not parts:
        raise ConfigError(f"override '{item}' has an empty key")
    nested: dict = {}
    cursor = nested
    for part in parts[:-1]:
        cursor[part] = {}
        cursor = cursor[part]
    cursor[parts[-1]] = value
    return nested


def load_yaml(path: str | Path) -> dict:
    path = Path(path)
    if not path.is_absolute() and not path.exists():
        path = PROJECT_ROOT / path
    if not path.exists():
        raise ConfigError(f"config file not found: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"config file {path} must contain a mapping")
    return data


def load_config(override_file: str | Path | None = None,
                overrides: Iterable[str] | None = None,
                base_file: str | Path = DEFAULT_CONFIG) -> Config:
    """Load the default config, then apply an override file and key=value overrides."""
    cfg = load_yaml(base_file)
    if override_file:
        cfg = _merge(cfg, load_yaml(override_file))
    for item in overrides or []:
        cfg = _merge(cfg, _parse_override(item))
    validate(cfg)
    return _wrap(cfg)


def validate(cfg: dict) -> None:
    required = ["paths", "dataset", "labels", "splits", "augment", "model", "loss", "training",
                "analysis", "evaluation", "inference"]
    for section in required:
        if section not in cfg:
            raise ConfigError(f"missing config section '{section}'")
    if cfg["dataset"]["frame_stride"] < 1:
        raise ConfigError("dataset.frame_stride must be >= 1")
    if cfg["model"]["name"] not in {"papnet", "gru_baseline"}:
        raise ConfigError("model.name must be 'papnet' or 'gru_baseline'")
    if cfg["model"]["spatial"] not in {"gcn", "mlp"}:
        raise ConfigError("model.spatial must be 'gcn' or 'mlp'")
    if cfg["model"]["progress_head"] not in {"cumulative", "direct"}:
        raise ConfigError("model.progress_head must be 'cumulative' or 'direct'")
    if cfg["splits"]["scheme"] not in {"env", "subject", "furniture"}:
        raise ConfigError("splits.scheme must be env, subject or furniture")
    if cfg["splits"]["scheme"] == "furniture" and not cfg["splits"]["heldout_furniture"]:
        raise ConfigError("splits.heldout_furniture is required when splits.scheme == furniture")
    verbs = cfg["labels"]["verbs"]
    if not verbs or verbs[0] != "none":
        raise ConfigError("labels.verbs must start with 'none' (background class)")
    for verb in cfg["labels"]["connective_verbs"]:
        if verb not in verbs:
            raise ConfigError(f"connective verb '{verb}' is not in labels.verbs")
    for jid in cfg["model"]["drop_joints"]:
        if not 0 <= int(jid) < cfg["model"]["num_joints"]:
            raise ConfigError(f"model.drop_joints contains invalid joint index {jid}")


def resolve_path(path: str | Path) -> Path:
    """Resolve a config path relative to the project root."""
    p = Path(path)
    return p if p.is_absolute() else (PROJECT_ROOT / p)


def analysis_fps(cfg: Config) -> float:
    return float(cfg.dataset.source_fps) / float(cfg.dataset.frame_stride)
