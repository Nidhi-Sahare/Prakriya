"""Causal dilated temporal convolution network (no access to future frames)."""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


class CausalBlock(nn.Module):
    def __init__(self, channels: int, kernel: int, dilation: int, dropout: float):
        super().__init__()
        self.pad = (kernel - 1) * dilation
        self.conv = nn.Conv1d(channels, channels, kernel, dilation=dilation)
        self.pointwise = nn.Conv1d(channels, channels, 1)
        self.drop = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:          # (B, C, T)
        h = self.conv(F.pad(x, (self.pad, 0)))
        h = self.pointwise(self.drop(F.gelu(h)))
        return x + h


class CausalTCN(nn.Module):
    def __init__(self, channels: int, layers: int, kernel: int, dropout: float):
        super().__init__()
        self.blocks = nn.ModuleList([CausalBlock(channels, kernel, 2 ** i, dropout) for i in range(layers)])
        self.norm = nn.LayerNorm(channels)
        self.receptive_field = 1 + (kernel - 1) * sum(2 ** i for i in range(layers))

    def forward(self, x: torch.Tensor) -> torch.Tensor:          # (B, T, C) -> (B, T, C)
        h = x.transpose(1, 2)
        for block in self.blocks:
            h = block(h)
        return self.norm(h.transpose(1, 2))
