"""Build neural models from checkpoint metadata."""
from __future__ import annotations

import torch.nn as nn

from stepsense.models.baselines import GRUBaseline
from stepsense.models.papnet import PAPNet


def build_model(name: str, kwargs: dict) -> nn.Module:
    if name == "papnet":
        return PAPNet(**kwargs)
    if name == "gru_baseline":
        return GRUBaseline(**kwargs)
    raise ValueError(f"unknown model '{name}'")
