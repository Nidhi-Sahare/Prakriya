"""Upper-body skeleton shared by training data and application inference.

StepSense uses nine joints that exist in every supported keypoint format, so the network
sees the same skeleton whether poses come from IKEA ASM's keypoint R-CNN / OpenPose
predictions or from MediaPipe at inference time. "Left" and "right" refer to the
person's own left and right in every source format.
"""
from __future__ import annotations

import numpy as np

JOINT_NAMES = [
    "nose",            # 0
    "left_shoulder",   # 1
    "right_shoulder",  # 2
    "left_elbow",      # 3
    "right_elbow",     # 4
    "left_wrist",      # 5
    "right_wrist",     # 6
    "left_hip",        # 7
    "right_hip",       # 8
]
NUM_JOINTS = len(JOINT_NAMES)
L_SHOULDER, R_SHOULDER, L_HIP, R_HIP = 1, 2, 7, 8
WRISTS = (5, 6)

EDGES = [
    (0, 1), (0, 2), (1, 2),
    (1, 3), (3, 5),
    (2, 4), (4, 6),
    (1, 7), (2, 8), (7, 8),
]
ROOT = 0  # graph root used for centripetal / centrifugal partitions

# Source format -> index of each StepSense joint in that format.
FORMAT_MAPS = {
    "coco17": [0, 5, 6, 7, 8, 9, 10, 11, 12],        # keypoint R-CNN (IKEA ASM human_pose/joint_ids.py order)
    "body25": [0, 5, 2, 6, 3, 7, 4, 12, 9],          # OpenPose BODY_25
    "coco18": [0, 5, 2, 6, 3, 7, 4, 11, 8],          # OpenPose COCO-18
    "mediapipe33": [0, 11, 12, 13, 14, 15, 16, 23, 24],  # MediaPipe Pose (33 landmarks)
}
FORMAT_BY_COUNT = {17: "coco17", 25: "body25", 18: "coco18", 33: "mediapipe33"}


def detect_format(num_keypoints: int) -> str:
    if num_keypoints not in FORMAT_BY_COUNT:
        raise ValueError(f"unsupported keypoint count {num_keypoints}; expected one of {sorted(FORMAT_BY_COUNT)}")
    return FORMAT_BY_COUNT[num_keypoints]


def map_to_stepsense(keypoints: np.ndarray, fmt: str | None = None) -> np.ndarray:
    """Map (..., K, 3) keypoints in a source format to (..., 9, 3)."""
    keypoints = np.asarray(keypoints, dtype=np.float32)
    if keypoints.shape[-1] != 3:
        raise ValueError("keypoints must have a trailing dimension of 3 (x, y, confidence)")
    fmt = fmt or detect_format(keypoints.shape[-2])
    if fmt not in FORMAT_MAPS:
        raise ValueError(f"unknown keypoint format '{fmt}'")
    idx = FORMAT_MAPS[fmt]
    if keypoints.shape[-2] <= max(idx):
        raise ValueError(f"format {fmt} needs at least {max(idx) + 1} keypoints, got {keypoints.shape[-2]}")
    return keypoints[..., idx, :]


def adjacency_partitions(num_joints: int = NUM_JOINTS, edges=EDGES, root: int = ROOT) -> np.ndarray:
    """Return (3, J, J) normalized adjacency: self, centripetal, centrifugal.

    A[k, i, j] is the weight of the message from joint j to joint i.
    """
    adj = np.zeros((num_joints, num_joints), dtype=np.float32)
    for i, j in edges:
        adj[i, j] = adj[j, i] = 1.0
    depth = np.full(num_joints, np.inf)
    depth[root] = 0
    frontier = [root]
    while frontier:
        nxt = []
        for node in frontier:
            for nb in np.nonzero(adj[node])[0]:
                if depth[nb] == np.inf:
                    depth[nb] = depth[node] + 1
                    nxt.append(int(nb))
        frontier = nxt
    if np.isinf(depth).any():
        raise ValueError("skeleton graph is not connected")
    a_self = np.eye(num_joints, dtype=np.float32)
    a_in = np.zeros_like(adj)
    a_out = np.zeros_like(adj)
    for i in range(num_joints):
        for j in range(num_joints):
            if adj[i, j] == 0:
                continue
            if depth[j] > depth[i]:      # message flows toward the root
                a_in[i, j] = 1.0
            else:                        # message flows away from the root (or same depth)
                a_out[i, j] = 1.0

    def _norm(a: np.ndarray) -> np.ndarray:
        deg = a.sum(axis=1, keepdims=True)
        deg[deg == 0] = 1.0
        return a / deg

    return np.stack([a_self, _norm(a_in), _norm(a_out)]).astype(np.float32)
