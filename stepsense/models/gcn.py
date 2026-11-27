"""Spatial encoders over the 9-joint upper-body graph."""
from __future__ import annotations

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


class GraphConv(nn.Module):
    """y_i = sum_k sum_j (A_k + B_k)[i, j] x_j W_k  (+ residual), with learnable B initialised at 0."""

    def __init__(self, in_channels: int, out_channels: int, adjacency: np.ndarray, adaptive: bool = True):
        super().__init__()
        A = torch.as_tensor(adjacency, dtype=torch.float32)
        self.register_buffer("A", A)
        self.K = A.shape[0]
        self.out_channels = out_channels
        self.B = nn.Parameter(torch.zeros_like(A)) if adaptive else None
        self.lin = nn.Linear(in_channels, out_channels * self.K)
        self.res = nn.Linear(in_channels, out_channels) if in_channels != out_channels else nn.Identity()
        self.norm = nn.LayerNorm(out_channels)

    def forward(self, x: torch.Tensor) -> torch.Tensor:          # x: (N, J, C)
        A = self.A + self.B if self.B is not None else self.A
        N, J, _ = x.shape
        h = self.lin(x).view(N, J, self.K, self.out_channels)
        y = torch.einsum("kij,njko->nio", A, h)
        return F.gelu(self.norm(y + self.res(x)))


def masked_attention_pool(h: torch.Tensor, scores: torch.Tensor, joint_mask: torch.Tensor) -> torch.Tensor:
    """Softmax-pool joints; frames with no valid joint pool to zeros."""
    valid = joint_mask > 0
    scores = scores.masked_fill(~valid, -1e9)
    weights = torch.softmax(scores, dim=-1) * valid.float()
    weights = weights / weights.sum(dim=-1, keepdim=True).clamp_min(1e-6)
    return torch.einsum("nj,njc->nc", weights, h)


class GCNSpatialEncoder(nn.Module):
    def __init__(self, in_channels: int, channels: list[int], adjacency: np.ndarray):
        super().__init__()
        layers, c_in = [], in_channels
        for c in channels:
            layers.append(GraphConv(c_in, c, adjacency))
            c_in = c
        self.layers = nn.ModuleList(layers)
        self.score = nn.Linear(c_in, 1)
        self.out_channels = c_in

    def forward(self, x: torch.Tensor) -> torch.Tensor:          # x: (N, J, C) -> (N, H)
        joint_mask = x[..., -1]
        h = x
        for layer in self.layers:
            h = layer(h)
        return masked_attention_pool(h, self.score(h).squeeze(-1), joint_mask)


class MLPSpatialEncoder(nn.Module):
    """Ablation: ignore the graph and flatten joints."""

    def __init__(self, num_joints: int, in_channels: int, out_channels: int):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(num_joints * in_channels, out_channels), nn.GELU(),
                                 nn.Linear(out_channels, out_channels), nn.LayerNorm(out_channels), nn.GELU())
        self.out_channels = out_channels

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x.flatten(1))
