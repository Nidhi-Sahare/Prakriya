"""Product settings loaded from configs/prakriya.yaml (plain dicts; no hidden defaults beyond this file)."""
from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "prakriya.yaml"


class SettingsError(ValueError):
    pass


def load_settings(path: str | Path | None = None) -> dict:
    p = Path(path) if path else DEFAULT_CONFIG
    if not p.exists():
        raise SettingsError(f"settings file not found: {p}")
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    for section in ("storage", "assembly", "server"):
        if section not in data:
            raise SettingsError(f"settings file {p} lacks the '{section}' section")
    return data


def resolve(path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else REPO_ROOT / p
