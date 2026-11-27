"""Model loading and (ensemble) progress inference on single sequences."""
from __future__ import annotations

from pathlib import Path
from typing import Sequence

import numpy as np
import torch

from stepsense.models.factory import build_model


class CheckpointError(RuntimeError):
    pass


def load_checkpoint(path: str | Path) -> tuple[torch.nn.Module, dict]:
    path = Path(path)
    if not path.exists():
        raise CheckpointError(f"checkpoint not found: {path}")
    try:
        # The original trainer saves NumPy's MT19937 uint32 RNG array for resuming training.
        rng_globals = [np.ndarray, np.dtype, np.core.multiarray._reconstruct, type(np.dtype(np.uint32))]
        with torch.serialization.safe_globals(rng_globals):
            ckpt = torch.load(path, map_location="cpu", weights_only=True)
    except Exception as exc:  # corrupted / incompatible file
        raise CheckpointError(f"cannot read checkpoint {path}: {exc}") from exc
    for key in ("model_name", "model_kwargs", "state_dict", "meta"):
        if key not in ckpt:
            raise CheckpointError(f"checkpoint {path} lacks '{key}'")
    model = build_model(ckpt["model_name"], ckpt["model_kwargs"])
    model.load_state_dict(ckpt["state_dict"])
    model.eval()
    return model, ckpt


@torch.no_grad()
def predict_sequence(model: torch.nn.Module, features: np.ndarray, task: int) -> dict:
    """Run one (T, J, C) sequence; returns numpy arrays."""
    model.eval()
    x = torch.from_numpy(np.asarray(features, np.float32)).unsqueeze(0)
    out = model(x, torch.tensor([int(task)]))
    return {
        "progress": out["progress"][0].numpy(),
        "delta": out["delta"][0].numpy(),
        "verb_probs": torch.softmax(out["verb_logits"][0], dim=-1).numpy(),
        "embedding": out["embedding"][0].numpy(),
    }


def ensemble_predict(models: Sequence[torch.nn.Module], features: np.ndarray, task: int) -> dict:
    """Mean and standard deviation of progress across seeds; mean verb probabilities and embeddings."""
    if not models:
        raise ValueError("empty ensemble")
    preds = [predict_sequence(m, features, task) for m in models]
    prog = np.stack([p["progress"] for p in preds])
    emb = np.mean([p["embedding"] for p in preds], axis=0)
    emb = emb / np.maximum(np.linalg.norm(emb, axis=-1, keepdims=True), 1e-8)
    return {
        "progress": prog.mean(axis=0).astype(np.float32),
        "progress_std": prog.std(axis=0).astype(np.float32),
        "progress_members": prog.astype(np.float32),
        "verb_probs": np.mean([p["verb_probs"] for p in preds], axis=0).astype(np.float32),
        "embedding": emb.astype(np.float32),
        "delta": np.mean([p["delta"] for p in preds], axis=0).astype(np.float32),
    }
