"""PAPNet (provisional name): Progress-Aware Pose Network. Trained from random initialization.

Shapes (B = batch, T = frames, J = 9 joints, C = 5 channels, H = hidden):
  x (B, T, J, C) -> spatial encoder per frame -> (B, T, H)
  + task embedding (furniture type)            -> (B, T, H)
  causal TCN (local motion, ~20 s receptive field at 6.25 fps) -> local (B, T, H)
      verb head  : local -> (B, T, V)
      embedding  : L2-normalized local -> (B, T, H)   (used for repetition analysis)
  GRU (whole-history state) -> g (B, T, H)
      progress head:
        cumulative: delta_t = softplus(w.g_t + b) >= 0, S_t = sum_{s<=t} delta_s, P_t = clip(S_t, 0, 1)
                    (monotone by construction; a stall is delta ~ 0)
        direct    : P_t = sigmoid(w.g_t + b)  (ablation)

Every module is causal, so a prediction at frame t never sees frames after t; padding at the end
of a batch cannot leak into valid frames.
"""
from __future__ import annotations

import math

import torch
import torch.nn as nn
import torch.nn.functional as F

from stepsense.models.gcn import GCNSpatialEncoder, MLPSpatialEncoder
from stepsense.models.tcn import CausalTCN
from stepsense.skeleton import adjacency_partitions


class ProgressHead(nn.Module):
    def __init__(self, hidden: int, mode: str, init_steps: int = 600):
        super().__init__()
        self.mode = mode
        self.lin = nn.Linear(hidden, 1)
        nn.init.normal_(self.lin.weight, std=0.01)
        if mode == "cumulative":
            target = 1.0 / float(max(init_steps, 2))       # softplus(b) = 1/init_steps
            nn.init.constant_(self.lin.bias, math.log(math.expm1(target)))
        else:
            nn.init.constant_(self.lin.bias, 0.0)

    def forward(self, g: torch.Tensor) -> dict:
        z = self.lin(g).squeeze(-1)
        if self.mode == "cumulative":
            delta = F.softplus(z)
            raw = torch.cumsum(delta, dim=1)
            return {"progress_raw": raw, "progress": raw.clamp(0.0, 1.0), "delta": delta}
        p = torch.sigmoid(z)
        delta = torch.cat([p[:, :1], p[:, 1:] - p[:, :-1]], dim=1)
        return {"progress_raw": p, "progress": p, "delta": delta}


class PAPNet(nn.Module):
    def __init__(self, num_joints: int = 9, in_channels: int = 5, num_verbs: int = 14, num_tasks: int = 4,
                 spatial: str = "gcn", gcn_channels: list[int] | tuple[int, ...] = (32, 64), hidden: int = 64,
                 tcn_layers: int = 6, tcn_kernel: int = 3, use_gru: bool = True, progress_head: str = "cumulative",
                 use_task_conditioning: bool = True, dropout: float = 0.1, drop_joints: list[int] | tuple = (),
                 init_steps: int = 600):
        super().__init__()
        self.drop_joints = list(drop_joints)
        if spatial == "gcn":
            self.spatial = GCNSpatialEncoder(in_channels, list(gcn_channels), adjacency_partitions(num_joints))
        else:
            self.spatial = MLPSpatialEncoder(num_joints, in_channels, hidden)
        self.proj = nn.Linear(self.spatial.out_channels, hidden) if self.spatial.out_channels != hidden else nn.Identity()
        self.task_emb = nn.Embedding(max(1, num_tasks), hidden) if use_task_conditioning else None
        self.tcn = CausalTCN(hidden, tcn_layers, tcn_kernel, dropout)
        self.gru = nn.GRU(hidden, hidden, batch_first=True) if use_gru else None
        self.verb_head = nn.Linear(hidden, num_verbs)
        self.progress_head = ProgressHead(hidden, progress_head, init_steps)

    def forward(self, x: torch.Tensor, task: torch.Tensor | None = None) -> dict:
        B, T, J, C = x.shape
        if self.drop_joints:
            x = x.clone()
            x[:, :, self.drop_joints, :] = 0.0
        h = self.proj(self.spatial(x.reshape(B * T, J, C))).view(B, T, -1)
        if self.task_emb is not None:
            if task is None:
                raise ValueError("this model was trained with task conditioning; pass the task index")
            h = h + self.task_emb(task).unsqueeze(1)
        local = self.tcn(h)
        g = self.gru(local)[0] if self.gru is not None else local
        out = self.progress_head(g)
        out["verb_logits"] = self.verb_head(local)
        out["embedding"] = F.normalize(local, dim=-1)
        return out


def count_parameters(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters() if p.requires_grad)
