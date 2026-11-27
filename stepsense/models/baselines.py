"""GRU baseline supported by the model loader."""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

from stepsense.models.papnet import ProgressHead


class GRUBaseline(nn.Module):
    def __init__(self, num_joints: int = 9, in_channels: int = 5, num_verbs: int = 14, num_tasks: int = 4,
                 hidden: int = 64, use_task_conditioning: bool = True, progress_head: str = "cumulative",
                 dropout: float = 0.1, init_steps: int = 600, **_ignored):
        super().__init__()
        self.inp = nn.Sequential(nn.Linear(num_joints * in_channels, hidden), nn.GELU())
        self.task_emb = nn.Embedding(max(1, num_tasks), hidden) if use_task_conditioning else None
        self.gru = nn.GRU(hidden, hidden, num_layers=2, batch_first=True, dropout=dropout)
        self.verb_head = nn.Linear(hidden, num_verbs)
        self.progress_head = ProgressHead(hidden, progress_head, init_steps)

    def forward(self, x: torch.Tensor, task: torch.Tensor | None = None) -> dict:
        B, T, J, C = x.shape
        h = self.inp(x.reshape(B, T, J * C))
        if self.task_emb is not None:
            if task is None:
                raise ValueError("this model was trained with task conditioning; pass the task index")
            h = h + self.task_emb(task).unsqueeze(1)
        g = self.gru(h)[0]
        out = self.progress_head(g)
        out["verb_logits"] = self.verb_head(g)
        out["embedding"] = F.normalize(g, dim=-1)
        return out
