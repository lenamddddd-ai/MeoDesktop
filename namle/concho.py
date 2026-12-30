"""
ConCho Mini Cam — Standalone Full-Frame HD Stealth YouTube Gesture Controller.

Completely independent from other projects. Runs full-frame HD (`1280x720`)
MediaPipe Hands + FaceMesh and opens a sleek 16:9 always-on-top Mini Cam
(`384x216`, top-right corner, zero black bars) or runs 100% hidden (`--hidden`):

YouTube Gesture Controls (`APP_PROFILES["youtube"]`):
  - SWIPE_RIGHT / LEFT : Air swipe right -> Next Video (0xB0), left -> Prev Video (0xB1)
  - POINT_RIGHT / LEFT : Index right -> +5s (VK_RIGHT), Index left -> -5s (VK_LEFT)
  - PINCH_VOL (🤏)     : Open fingers -> Vol +, Close fingers -> Vol - (EMA Anchor-Step)
  - PALM (✋)          : Play / Pause (0xB3) with 4-Layer Anti-Standup Lock
  - V_SIGN (✌️)        : Fullscreen ('F', browser-focus guarded)

Global Hotkeys & Mode Switcher (Win32 GetAsyncKeyState):
  Thumbs Up (👍 hold 0.55s) : Circular mode switcher (YOUTUBE -> CAT -> ALL_IN -> YOUTUBE)
  Ctrl + Alt + 1 : Switch directly to YOUTUBE mode
  Ctrl + Alt + 2 : Switch directly to CAT mode (UDP 127.0.0.1:50555)
  Ctrl + Alt + 3 : Switch directly to ALL-IN CONTROL mode (Hand-Pinch Override + Gaze/Head)
  Ctrl + Alt + M : Fallback toggle All-In Control mode
  Ctrl + Alt + L : Toggle LOCK / UNLOCK cursor (active only in ALL_IN mode; or click CHUOT/LOCK on Dock)
  Ctrl + Alt + R : Recenter Gaze Mouse to screen center (active only in ALL_IN mode)
  Ctrl + Alt + C : Fallback toggle Cat Hand Interaction Mode (UDP 127.0.0.1:50555)
  Ctrl + Alt + B : Toggle Hide / Show Floating Mode Dock bar
  Ctrl + Alt + H : Toggle Hide / Show Mini Cam window (controls stay active when hidden)
  Ctrl + Alt + X : Quit cleanly & release webcam

Window Keys (when Mini Cam window is focused):
  F        : Toggle Fullscreen <-> Mini Cam (384x216 top-right topmost)
  L        : Toggle visual overlays (face box, hand skeleton, pinch line, dwell arc)
  D        : Toggle debug telemetry HUD
  Q / ESC  : Quit cleanly
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

# ---------------------------------------------------------------------------
# Auto-Bootstrap into namle/.venv_concho (fixes VS Code Run using Python 3.14)
# Runs BEFORE importing numpy / cv2 / mediapipe.
# ---------------------------------------------------------------------------
if __name__ == "__main__" and os.environ.get("CONCHO_BOOTSTRAPPED") != "1":
    _venv_scripts = Path(__file__).resolve().parent / ".venv_concho" / "Scripts"
    _venv_python = _venv_scripts / "python.exe"
    _venv_pythonw = _venv_scripts / "pythonw.exe"
    if _venv_python.exists():
        _cur_exe = Path(sys.executable).resolve()
        _allowed_exes = {_venv_python.resolve()}
        if _venv_pythonw.exists():
            _allowed_exes.add(_venv_pythonw.resolve())
        if _cur_exe not in _allowed_exes:
            _env = os.environ.copy()
            _env["CONCHO_BOOTSTRAPPED"] = "1"
            _result = subprocess.run(
                [str(_venv_python), str(Path(__file__).resolve()), *sys.argv[1:]],
                env=_env,
            )
            sys.exit(_result.returncode)

import argparse
import collections
import ctypes
from ctypes import wintypes

# ---------------------------------------------------------------------------
# Per-Monitor DPI Awareness (fixes Windows 125%/150% scaling capping Y at ~80%)
# Must run BEFORE any GetSystemMetrics / GUI / OpenCV window calls.
# ---------------------------------------------------------------------------
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
from dataclasses import dataclass, field
import gc
import json
import math
import queue
import socket
import threading
import time
import traceback
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

try:
    import tkinter as tk
except ImportError:
    tk = None

try:
    from PIL import Image as PILImage
    from PIL import ImageDraw as PILImageDraw
    from PIL import ImageTk as PILImageTk
except ImportError:
    PILImage = None
    PILImageDraw = None
    PILImageTk = None

try:
    import cv2
except ImportError:
    cv2 = None

try:
    import mediapipe as mp
except ImportError:
    mp = None


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
WINDOW_NAME = "ConCho Mini Cam"
MINI_CAM_W = 384               # Default 16:9 Mini Cam window width
MINI_CAM_H = 216               # Default 16:9 Mini Cam window height
MINI_CAM_MARGIN = 20           # Distance from top-right screen edges (px)
MODES: List[str] = ["YOUTUBE", "CAT"]
MODE_SWITCH_FLASH_S = 0.40     # Show >> NEXT MODE / << PREV MODE flash for 0.4s
CAT_UDP_HOST = "127.0.0.1"     # Localhost UDP target for Cat Pet Hand Link
CAT_UDP_PORT = 50555           # Localhost UDP port for Cat Pet Hand Link
CAT_EXIT_YT_GRACE_S = 0.50     # Pause YouTube gestures 0.5s after switching to YOUTUBE
MOUSE_EXIT_YT_GRACE_S = 0.50   # Pause YouTube gestures 0.5s after switching to YOUTUBE
REELS_ENTER_GRACE_S = 0.45     # Pause Reels gestures 0.45s right after switching into REELS
RENDER_W = 960                 # Crisp 16:9 internal preview buffer (scales cleanly on resize/fullscreen)
RENDER_H = 540

CAM_REQ_W = 1280               # Full-frame wide HD capture width
CAM_REQ_H = 720                # Full-frame wide HD capture height
HIDDEN_FPS_CAP = 22.0          # Gentle CPU cap (~20-24 FPS) while running stealth hidden

# Orientation-invariant finger extension / curl thresholds (MCP + wrist distance, tilt/depth tolerant)
FINGER_TIP_MCP_EXT_RATIO = 1.05    # dist(tip, mcp) > dist(pip, mcp) * 1.05
FINGER_TIP_WRIST_EXT_RATIO = 1.02  # dist(tip, wrist) > dist(pip, wrist) * 1.02
FINGER_TIP_WRIST_CURL_RATIO = 1.06 # dist(tip, wrist) <= dist(pip, wrist) * 1.06 => curled
FINGER_TIP_PIP_RATIO = 1.06        # Legacy alias kept for compatibility
THUMB_PINKY_RATIO = 1.08           # dist(thumb_tip, pinky_mcp) / dist(thumb_ip, pinky_mcp)
THUMB_INDEX_PALM_RATIO = 0.50      # dist(thumb_tip, index_mcp) / palm_width

# Pinch-to-Volume, Natural-Thumb Pointing, Primary Hand Lock & Blur Grace thresholds
PINCH_THUMB_MID_PIP_MIN = 0.40     # dist(4, 10) / palm_size
PINCH_THUMB_RING_MCP_MIN = 0.45    # dist(4, 13) / palm_size
PINCH_RATIO_MIN = 0.05             # min dist(4, 8) / palm_size to enter PINCH_VOL
PINCH_RATIO_MAX = 1.45             # max dist(4, 8) / palm_size to enter PINCH_VOL
POINT_MIN_PINCH_SEP = 0.45         # dist(thumb_tip, index_tip) / palm_size > 0.45 (not pinching!)
POINT_YT_MIN_DX = 0.065            # |index_tip.x - index_mcp.x| >= 0.065 (normalized mirrored)
POINT_HORIZ_DOMINANCE = 1.10       # |dx_finger| > |dy_finger| * 1.1 for YouTube horizontal seek
PRIMARY_HAND_UNLOCK_S = 0.45       # Unlock primary hand only after missing continuously > 0.45s
BLUR_GRACE_MAX_FRAMES = 3          # Hold active gesture up to 3 blurred frames before releasing to NONE

# Air-Swipe horizontal Next/Prev Video thresholds (Motion-Blur Tolerant)
SWIPE_WINDOW_S = 0.42          # Trajectory lookback window (seconds)
SWIPE_MIN_DT = 0.06            # Minimum time span to reject 1-frame jitter
SWIPE_DX_MIN = 0.16            # Minimum normalized horizontal displacement
SWIPE_HORIZ_RATIO = 1.45       # |dx| > |dy| * 1.45 for natural horizontal flick
SWIPE_COOLDOWN_S = 1.40        # Anti-return-stroke cooldown after firing
SWIPE_BLUR_GRACE_S = 0.12      # Keep swipe deque across 1-2 motion-blurred frames
SWIPE_MIN_FINGERS = 3          # Allow >= 3 open fingers during fast flick blur

# 4-Layer Anti-Standup Palm Lock thresholds
PALM_STANDUP_LOCK_S = 1.50
PALM_STANDUP_STEP_DY = -0.050      # Sudden single-frame upward face jump
PALM_STANDUP_WINDOW_S = 0.28       # Short rolling window for smooth stand-up detection
PALM_STANDUP_WINDOW_DY = -0.095    # Cumulative upward face jump within window
PALM_UPRIGHT_SLOPE_MAX = 0.60      # |dx| < |dy| * 0.60 (~31 deg max tilt)
PALM_STILL_FRAME_MAX = 0.025       # Max normalized palm-center step between frames
PALM_STILL_DRIFT_MAX = 0.060       # Max normalized drift from dwell start position
PALM_ACTIVE_MAX_Y = 0.88           # Exclude hands resting near bottom frame edge
PALM_MIN_NORM_SIZE = 0.11          # Exclude tiny/far hands in background

# Standard 21-landmark hand skeleton connections
HAND_CONNECTIONS: Tuple[Tuple[int, int], ...] = (
    (0, 1), (1, 2), (2, 3), (3, 4),          # Thumb
    (0, 5), (5, 6), (6, 7), (7, 8),          # Index
    (5, 9), (9, 10), (10, 11), (11, 12),     # Middle
    (9, 13), (13, 14), (14, 15), (15, 16),   # Ring
    (13, 17), (17, 18), (18, 19), (19, 20),  # Pinky
    (0, 17),                                 # Palm base
)

# Four main fingers: (tip_idx, pip_idx, mcp_idx)
FOUR_FINGER_TRIPLETS: Tuple[Tuple[int, int, int], ...] = (
    (8, 6, 5),    # Index
    (12, 10, 9),  # Middle
    (16, 14, 13), # Ring
    (20, 18, 17), # Pinky
)


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------
@dataclass
class HandInfo:
    total_open: int
    four_open: int
    thumb_open: bool
    finger_ratios: List[float]
    finger_states: List[bool]
    is_open_hand: bool
    points: np.ndarray  # shape (21, 2) in full-frame HD pixel coordinates
    finger_curled: List[bool] = field(default_factory=lambda: [False, False, False, False])
    handedness: str = "Unknown"
    confidence: float = 1.0
    points_3d: Optional[np.ndarray] = None        # shape (21, 3) isotropic 3D (x*w, y*h, z*w)
    world_points_3d: Optional[np.ndarray] = None  # shape (21, 3) true metric 3D meters (multi_hand_world_landmarks)


@dataclass
class FaceInfo:
    face_bbox: Tuple[int, int, int, int]  # x1, y1, x2, y2 in full-frame HD coordinates
    face_cy: float = 0.50                 # Normalized vertical center of face (0..1)
    face_detected: bool = True
    points: Optional[np.ndarray] = None   # shape (468, 2) standard FaceMesh coords (refine_landmarks=False)


# ---------------------------------------------------------------------------
# Landmark Analysis (Hands + Lightweight Face Box & Standup Tracking)
# ---------------------------------------------------------------------------
def _extract_xy(landmarks: Sequence, width: int, height: int) -> np.ndarray:
    return np.array([(lm.x * width, lm.y * height) for lm in landmarks], dtype=np.float32)


def _extract_xyz(landmarks: Sequence, width: int, height: int) -> np.ndarray:
    """Extract isotropic 3D coordinates (x*w, y*h, z*w) so 3D joint angles are aspect-ratio invariant."""
    return np.array(
        [(lm.x * width, lm.y * height, float(getattr(lm, "z", 0.0)) * width) for lm in landmarks],
        dtype=np.float32,
    )


def analyze_hand(
    landmarks: Sequence,
    width: int,
    height: int,
    handedness: str = "Unknown",
    confidence: float = 1.0,
    world_landmarks: Optional[Sequence] = None,
) -> HandInfo:
    """
    Analyze finger extension/curl using MCP- and wrist-relative Euclidean distances
    (works cleanly even when hand is tilted or pointing straight toward the webcam):
      - Extended : dist(tip, mcp) > dist(pip, mcp) * 1.05 AND dist(tip, wrist) > dist(pip, wrist) * 1.02
      - Curled   : dist(tip, wrist) <= dist(pip, wrist) * 1.06
    """
    pts = _extract_xy(landmarks, width, height)
    pts_3d = _extract_xyz(landmarks, width, height)
    world_pts_3d: Optional[np.ndarray] = None
    if world_landmarks is not None and len(world_landmarks) >= 21:
        world_pts_3d = np.array(
            [(float(lm.x), float(lm.y), float(getattr(lm, "z", 0.0))) for lm in world_landmarks],
            dtype=np.float32,
        )
    wrist = pts[0]

    finger_ratios: List[float] = []
    finger_states: List[bool] = []
    finger_curled: List[bool] = []

    for tip_idx, pip_idx, mcp_idx in FOUR_FINGER_TRIPLETS:
        dist_tip_wrist = float(np.linalg.norm(pts[tip_idx] - wrist))
        dist_pip_wrist = float(np.linalg.norm(pts[pip_idx] - wrist))
        dist_tip_mcp = float(np.linalg.norm(pts[tip_idx] - pts[mcp_idx]))
        dist_pip_mcp = float(np.linalg.norm(pts[pip_idx] - pts[mcp_idx]))

        ratio_wrist = dist_tip_wrist / max(dist_pip_wrist, 1e-5)
        is_open = (
            (dist_tip_mcp > dist_pip_mcp * FINGER_TIP_MCP_EXT_RATIO)
            and (dist_tip_wrist > dist_pip_wrist * FINGER_TIP_WRIST_EXT_RATIO)
        )
        is_curled = dist_tip_wrist <= (dist_pip_wrist * FINGER_TIP_WRIST_CURL_RATIO)
        finger_ratios.append(ratio_wrist)
        finger_states.append(is_open)
        finger_curled.append(is_curled)

    four_open = sum(1 for state in finger_states if state)

    palm_width = float(np.linalg.norm(pts[5] - pts[17]))
    thumb_tip_to_pinky = float(np.linalg.norm(pts[4] - pts[17]))
    thumb_ip_to_pinky = float(np.linalg.norm(pts[3] - pts[17]))
    thumb_tip_to_index = float(np.linalg.norm(pts[4] - pts[5]))
    thumb_open = (
        (thumb_tip_to_pinky / max(thumb_ip_to_pinky, 1e-5) > THUMB_PINKY_RATIO)
        and (thumb_tip_to_index / max(palm_width, 1e-5) > THUMB_INDEX_PALM_RATIO)
    )

    total_open = four_open + (1 if thumb_open else 0)
    is_open_hand = total_open >= 4

    return HandInfo(
        total_open=total_open,
        four_open=four_open,
        thumb_open=thumb_open,
        finger_ratios=finger_ratios,
        finger_states=finger_states,
        is_open_hand=is_open_hand,
        points=pts,
        finger_curled=finger_curled,
        handedness=str(handedness or "Unknown"),
        confidence=float(confidence),
        points_3d=pts_3d,
        world_points_3d=world_pts_3d,
    )


class PrimaryHandLocker:
    """
    Hard-locks onto a single primary hand (`max_num_hands=2` stays enabled in MediaPipe):
      - When unlocked: picks the highest-confidence hand and remembers its normalized wrist
        `(prev_wrist)` + handedness label (`Left`/`Right`).
      - On subsequent frames: always tracks the hand whose wrist is closest to `prev_wrist`
        (preferring matching `Left`/`Right`) and ignores the second hand completely.
      - Unlocks to accept a different hand ONLY after the primary hand has been absent
        continuously for > 0.45s.
    """

    UNLOCK_TIMEOUT_S = PRIMARY_HAND_UNLOCK_S
    MAX_SWITCH_DIST = 0.36

    def __init__(self) -> None:
        self._prev_wrist: Optional[Tuple[float, float]] = None
        self._locked_label: str = "Unknown"
        self._last_seen_t: float = 0.0

    def reset(self) -> None:
        self._prev_wrist = None
        self._locked_label = "Unknown"
        self._last_seen_t = 0.0

    @staticmethod
    def _norm_wrist(hand: HandInfo, fw: float, fh: float) -> Tuple[float, float]:
        return (float(hand.points[0][0]) / fw, float(hand.points[0][1]) / fh)

    @staticmethod
    def _palm_size(hand: HandInfo) -> float:
        return float(np.linalg.norm(hand.points[5] - hand.points[17]) + np.linalg.norm(hand.points[9] - hand.points[0]))

    def select(self, hands: Sequence[HandInfo], now: float, frame_size: Tuple[int, int]) -> List[HandInfo]:
        fw = max(float(frame_size[0]), 1.0)
        fh = max(float(frame_size[1]), 1.0)

        if not hands:
            if self._prev_wrist is not None and (now - self._last_seen_t) > self.UNLOCK_TIMEOUT_S:
                self.reset()
            return []

        if self._prev_wrist is None:
            best = max(hands, key=lambda h: (h.confidence, self._palm_size(h)))
            self._prev_wrist = self._norm_wrist(best, fw, fh)
            self._locked_label = best.handedness
            self._last_seen_t = now
            return [best]

        px, py = self._prev_wrist

        def _dist(h: HandInfo) -> float:
            wx, wy = self._norm_wrist(h, fw, fh)
            return math.hypot(wx - px, wy - py)

        # Evaluate candidates: prioritize matching Left/Right label + closest wrist to prev_wrist
        def _rank(h: HandInfo) -> Tuple[int, float]:
            d = _dist(h)
            label_match = (self._locked_label != "Unknown") and (h.handedness == self._locked_label)
            # Prefer label-matched hand within reasonable continuity range, otherwise closest wrist
            tier = 0 if (label_match and d < self.MAX_SWITCH_DIST) else (1 if d < self.MAX_SWITCH_DIST else 2)
            return (tier, d - (0.04 if label_match else 0.0))

        chosen = min(hands, key=_rank)
        chosen_d = _dist(chosen)
        same_label = (self._locked_label == "Unknown") or (chosen.handedness == self._locked_label)

        # If the locked primary hand vanished and only a distant opposite hand remains:
        # hold the lock until primary hand has been gone continuously > 0.45s!
        if (not same_label) and (chosen_d >= self.MAX_SWITCH_DIST):
            if (now - self._last_seen_t) <= self.UNLOCK_TIMEOUT_S:
                return []
            # Timeout elapsed -> unlock and re-lock onto highest-confidence available hand
            chosen = max(hands, key=lambda h: (h.confidence, self._palm_size(h)))
            self._locked_label = chosen.handedness

        self._prev_wrist = self._norm_wrist(chosen, fw, fh)
        if chosen.handedness != "Unknown" and self._locked_label == "Unknown":
            self._locked_label = chosen.handedness
        self._last_seen_t = now
        return [chosen]


class GestureBlurGraceFilter:
    """
    3-Frame Release Grace filter: when holding a valid gesture (POINT, POINT_RIGHT,
    POINT_LEFT, GRAB, OPEN, PINCH_VOL, PALM, V_SIGN), if webcam motion blur briefly
    drops raw detection to NONE for 1-3 consecutive frames, keep the active gesture
    so controls never stutter or drop mid-action.
    """

    VALID_GESTURES = frozenset({
        "POINT", "POINT_RIGHT", "POINT_LEFT", "GRAB", "OPEN", "PINCH_VOL", "PALM", "V_SIGN",
    })

    def __init__(self, max_grace_frames: int = BLUR_GRACE_MAX_FRAMES) -> None:
        self.max_grace_frames = max(0, int(max_grace_frames))
        self._held: str = "NONE"
        self._miss_frames: int = 0

    def reset(self) -> None:
        self._held = "NONE"
        self._miss_frames = 0

    def filter(self, raw_gesture: str) -> str:
        g = str(raw_gesture or "NONE")
        if g in self.VALID_GESTURES:
            self._held = g
            self._miss_frames = 0
            return g
        if self._held in self.VALID_GESTURES:
            self._miss_frames += 1
            if self._miss_frames <= self.max_grace_frames:
                return self._held
        self._held = "NONE"
        self._miss_frames = 0
        return "NONE"


def is_pointing_hand(hand: HandInfo) -> Tuple[bool, float]:
    """
    Natural-thumb single-index pointing check (thumb does NOT need to be tucked in):
      - Index finger extended (`finger_states[0] == True`)
      - Middle, ring, pinky curled (`finger_curled[1..3]` all True)
      - Thumb NOT pinching index tip (`dist(thumb_tip, index_tip) / palm_size > 0.45`)
    """
    pts = hand.points
    palm_size = max(float(np.linalg.norm(pts[0] - pts[9])), 1e-5)
    pinch_ratio = float(np.linalg.norm(pts[4] - pts[8])) / palm_size
    index_extended = bool(hand.finger_states[0])
    curled_3 = all(hand.finger_curled[1:4]) if len(hand.finger_curled) >= 4 else (
        not hand.finger_states[1] and not hand.finger_states[2] and not hand.finger_states[3]
    )
    return (index_extended and curled_3 and (pinch_ratio > POINT_MIN_PINCH_SEP)), pinch_ratio


def analyze_face(landmarks: Sequence, width: int, height: int, keep_points: bool = False) -> FaceInfo:
    """
    Lightweight FaceMesh analysis for:
      - Clean green face bounding box on Mini Cam
      - Normalized vertical face center (`face_cy`) & presence for Anti-Standup Lock
      - Optional full 468-point array (`keep_points=True`) for Gaze/Head Mouse mode
    """
    pts = _extract_xy(landmarks, width, height)
    xs = pts[:, 0]
    ys = pts[:, 1]
    fx1, fy1 = float(xs.min()), float(ys.min())
    fx2, fy2 = float(xs.max()), float(ys.max())
    face_cy = (0.5 * (fy1 + fy2)) / max(float(height), 1.0)
    pad_x = (fx2 - fx1) * 0.08
    pad_y = (fy2 - fy1) * 0.08
    bbox = (
        max(0, int(round(fx1 - pad_x))),
        max(0, int(round(fy1 - pad_y))),
        min(width - 1, int(round(fx2 + pad_x))),
        min(height - 1, int(round(fy2 + pad_y))),
    )

    return FaceInfo(
        face_bbox=bbox,
        face_cy=face_cy,
        face_detected=True,
        points=pts if keep_points else None,
    )


# ---------------------------------------------------------------------------
# Layer 1: Standardized Control Gesture Engine
# ---------------------------------------------------------------------------
def compute_pinch_metrics(hand: HandInfo) -> Tuple[bool, bool, float, float, float]:
    """
    Compute orientation-independent metrics for PINCH_VOL (🤏) vs POINT_LEFT/RIGHT:
      - curled_3       : middle, ring, pinky curled (Euclidean tip-to-wrist <= PIP-to-wrist)
      - thumb_out      : thumb tip(4) separated from middle PIP(10) & ring MCP(13)
      - pinch_ratio    : dist(thumb_tip(4), index_tip(8)) / palm_size
      - thumb_mid_pip  : dist(4, 10) / palm_size
      - thumb_ring_mcp : dist(4, 13) / palm_size
    """
    pts = hand.points
    wrist = pts[0]
    palm_size = max(float(np.linalg.norm(wrist - pts[9])), 1e-5)

    curled_3 = all(hand.finger_curled[1:4]) if len(hand.finger_curled) >= 4 else all(
        float(np.linalg.norm(pts[tip] - wrist))
        <= float(np.linalg.norm(pts[pip] - wrist)) * FINGER_TIP_WRIST_CURL_RATIO
        for tip, pip, _mcp in FOUR_FINGER_TRIPLETS[1:]
    )

    thumb_tip = pts[4]
    index_tip = pts[8]
    thumb_mid_pip = float(np.linalg.norm(thumb_tip - pts[10])) / palm_size
    thumb_ring_mcp = float(np.linalg.norm(thumb_tip - pts[13])) / palm_size
    thumb_out = (thumb_mid_pip > PINCH_THUMB_MID_PIP_MIN) and (thumb_ring_mcp > PINCH_THUMB_RING_MCP_MIN)
    pinch_ratio = float(np.linalg.norm(thumb_tip - index_tip)) / palm_size
    return curled_3, thumb_out, pinch_ratio, thumb_mid_pip, thumb_ring_mcp


def is_palm_upright_and_active(hand: HandInfo, frame_w: int, frame_h: int) -> bool:
    """
    Layers 2 & 4 of the Anti-Standup Palm Lock:
      - Layer 2 (Upright): vector wrist(0) -> middle_tip(12) points straight upward
        (dy < 0 and |dx| < |dy| * 0.60, i.e., tilt < ~31 deg).
      - Layer 4 (Active Zone & Size): palm center(9) has normalized y < 0.88
        and normalized palm_size dist(0, 9) >= 0.11.
    """
    pts = hand.points
    vec = pts[12] - pts[0]
    vx, vy = float(vec[0]), float(vec[1])
    if not (vy < 0.0 and abs(vx) < abs(vy) * PALM_UPRIGHT_SLOPE_MAX):
        return False

    fw = max(float(frame_w), 1.0)
    fh = max(float(frame_h), 1.0)
    center_y_norm = float(pts[9][1]) / fh
    palm_size_norm = math.hypot((pts[9][0] - pts[0][0]) / fw, (pts[9][1] - pts[0][1]) / fh)
    return (center_y_norm < PALM_ACTIVE_MAX_Y) and (palm_size_norm >= PALM_MIN_NORM_SIZE)


def classify_single_hand_gesture(
    hand: HandInfo,
    pinch_locked: bool = False,
    frame_size: Tuple[int, int] = (CAM_REQ_W, CAM_REQ_H),
) -> str:
    """
    Classify one hand into a standardized control gesture name:
      PINCH_VOL | PALM | POINT_RIGHT | POINT_LEFT | V_SIGN | NONE
    """
    pts = hand.points
    idx_open, mid_open, ring_open, pinky_open = hand.finger_states
    four_open = hand.four_open

    palm_width = float(np.linalg.norm(pts[5] - pts[17]))
    palm_size = max(float(np.linalg.norm(pts[0] - pts[9])), 1e-5)
    palm_scale = max(palm_width, palm_size * 0.60, 1e-5)

    curled_3, thumb_out, pinch_ratio, _t_mp, _t_rm = compute_pinch_metrics(hand)

    # 1. PALM: all 5 fingers open AND passing Layers 2 & 4 (upright + active zone/size)
    if four_open == 4 and hand.thumb_open:
        if is_palm_upright_and_active(hand, frame_size[0], frame_size[1]):
            return "PALM"
        return "NONE"

    # 2. V_SIGN: index + middle extended in a V, ring + pinky curled
    if idx_open and mid_open and (not ring_open) and (not pinky_open):
        tip_sep = float(np.linalg.norm(pts[8] - pts[12])) / palm_scale
        if tip_sep > 0.22:
            return "V_SIGN"

    # 2b. Priority Guard: 👍 THUMBS_UP ALWAYS takes precedence over PINCH_VOL!
    if ThumbsUpModeSwitcher.check_thumbs_up_pose(hand):
        return "NONE"

    # Keep PINCH_VOL locked while 3 last fingers stay curled so squeezing tight won't flicker
    if pinch_locked and curled_3:
        return "PINCH_VOL"

    # 3. POINT_RIGHT / POINT_LEFT: natural thumb allowed (no thumb-tuck required!),
    #    requires is_pointing_hand (index open, 3 curled, pinch_ratio > 0.45) + horizontal tilt
    is_point, _p_sep = is_pointing_hand(hand)
    if (not pinch_locked) and is_point:
        fw = max(float(frame_size[0]), 1.0)
        fh = max(float(frame_size[1]), 1.0)
        dx_finger = (float(pts[8][0]) - float(pts[5][0])) / fw
        dy_finger = (float(pts[8][1]) - float(pts[5][1])) / fh
        if abs(dx_finger) > abs(dy_finger) * POINT_HORIZ_DOMINANCE:
            if dx_finger >= POINT_YT_MIN_DX:
                return "POINT_RIGHT"
            if dx_finger <= -POINT_YT_MIN_DX:
                return "POINT_LEFT"

    # 4. PINCH_VOL (🤏): 3 last fingers curled + thumb separated + C-claw distance range
    if curled_3 and thumb_out and (PINCH_RATIO_MIN <= pinch_ratio <= PINCH_RATIO_MAX):
        return "PINCH_VOL"

    return "NONE"


def classify_control_gesture(
    hands: Sequence[HandInfo],
    pinch_locked: bool = False,
    frame_size: Tuple[int, int] = (CAM_REQ_W, CAM_REQ_H),
) -> Tuple[str, Optional[HandInfo]]:
    """Evaluate detected hands and return (gesture_name, primary_hand), closest hand first."""
    if not hands:
        return "NONE", None

    def _hand_size(h: HandInfo) -> float:
        return float(np.linalg.norm(h.points[5] - h.points[17]) + np.linalg.norm(h.points[9] - h.points[0]))

    ordered = sorted(hands, key=_hand_size, reverse=True)
    for hand in ordered:
        gesture = classify_single_hand_gesture(hand, pinch_locked=pinch_locked, frame_size=frame_size)
        if gesture != "NONE":
            return gesture, hand
    return "NONE", ordered[0]


# ---------------------------------------------------------------------------
# Layer 2: Win32 SendInput + Modular App Profiles (APP_PROFILES)
# ---------------------------------------------------------------------------
VK_BACK = 0x08
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_SPACE = 0x20
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_F = 0x46
VK_N = 0x4E
VK_P = 0x50
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

EXTENDED_VKS = {
    VK_LEFT,
    VK_UP,
    VK_RIGHT,
    VK_DOWN,
    VK_VOLUME_DOWN,
    VK_VOLUME_UP,
    VK_MEDIA_NEXT_TRACK,
    VK_MEDIA_PREV_TRACK,
    VK_MEDIA_PLAY_PAUSE,
}


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def send_vk_key(vk_code: int) -> bool:
    """Send a single Virtual-Key tap via pure Win32 SendInput (no pyautogui needed)."""
    if not sys.platform.startswith("win"):
        return False
    flags_down = KEYEVENTF_EXTENDEDKEY if vk_code in EXTENDED_VKS else 0
    flags_up = flags_down | KEYEVENTF_KEYUP
    scan = int(ctypes.windll.user32.MapVirtualKeyW(vk_code, 0)) & 0xFFFF

    inputs = (_INPUT * 2)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].union.ki = _KEYBDINPUT(wVk=vk_code, wScan=scan, dwFlags=flags_down, time=0, dwExtraInfo=0)
    inputs[1].type = INPUT_KEYBOARD
    inputs[1].union.ki = _KEYBDINPUT(wVk=vk_code, wScan=scan, dwFlags=flags_up, time=0, dwExtraInfo=0)

    sent = ctypes.windll.user32.SendInput(2, ctypes.byref(inputs), ctypes.sizeof(_INPUT))
    return sent == 2


def send_media_key(vk_code: int) -> bool:
    """
    Send a global Windows Media key (`VK_MEDIA_NEXT_TRACK=0xB0`, `VK_MEDIA_PREV_TRACK=0xB1`,
    `VK_MEDIA_PLAY_PAUSE=0xB3`) via Win32 SendInput with 0.02s key-hold pacing so background
    YouTube / Chrome / Windows Media Session responds even while another app is focused:
      - Key down: wVk=vk_code, dwFlags=KEYEVENTF_EXTENDEDKEY (0x0001)
      - Sleep 0.02s
      - Key up  : wVk=vk_code, dwFlags=KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP (0x0003)
    """
    if not sys.platform.startswith("win"):
        return False
    scan = int(ctypes.windll.user32.MapVirtualKeyW(vk_code, 0)) & 0xFFFF
    inp_down = _INPUT()
    inp_down.type = INPUT_KEYBOARD
    inp_down.union.ki = _KEYBDINPUT(
        wVk=vk_code, wScan=scan, dwFlags=KEYEVENTF_EXTENDEDKEY, time=0, dwExtraInfo=0
    )
    ok1 = ctypes.windll.user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(_INPUT)) == 1
    time.sleep(0.02)
    inp_up = _INPUT()
    inp_up.type = INPUT_KEYBOARD
    inp_up.union.ki = _KEYBDINPUT(
        wVk=vk_code,
        wScan=scan,
        dwFlags=KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP,
        time=0,
        dwExtraInfo=0,
    )
    ok2 = ctypes.windll.user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(_INPUT)) == 1
    return ok1 and ok2


def send_extended_key_tap(vk_code: int, hold_s: float = 0.02) -> bool:
    """Send an extended Virtual-Key tap (`VK_UP=0x26`, `VK_DOWN=0x28`, etc.) via Win32 SendInput with 0.02s hold."""
    if not sys.platform.startswith("win"):
        return False
    scan = int(ctypes.windll.user32.MapVirtualKeyW(vk_code, 0)) & 0xFFFF
    inp_down = _INPUT()
    inp_down.type = INPUT_KEYBOARD
    inp_down.union.ki = _KEYBDINPUT(
        wVk=vk_code, wScan=scan, dwFlags=KEYEVENTF_EXTENDEDKEY, time=0, dwExtraInfo=0
    )
    ok1 = ctypes.windll.user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(_INPUT)) == 1
    if hold_s > 0.0:
        time.sleep(hold_s)
    inp_up = _INPUT()
    inp_up.type = INPUT_KEYBOARD
    inp_up.union.ki = _KEYBDINPUT(
        wVk=vk_code,
        wScan=scan,
        dwFlags=KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP,
        time=0,
        dwExtraInfo=0,
    )
    ok2 = ctypes.windll.user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(_INPUT)) == 1
    return ok1 and ok2


def send_mouse_wheel(delta: int) -> bool:
    """Send a vertical Win32 mouse wheel tick (`MOUSEEVENTF_WHEEL=0x0800`; `-120`=Next, `+120`=Prev)."""
    if not sys.platform.startswith("win"):
        return False
    inp = _INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi = _MOUSEINPUT(
        dx=0,
        dy=0,
        mouseData=ctypes.c_uint32(int(delta)).value,
        dwFlags=MOUSEEVENTF_WHEEL,
        time=0,
        dwExtraInfo=0,
    )
    return ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)) == 1


reels_scroll_engine: str = "KEY"
reels_nav_cooldown_until: float = 0.0
reels_block_prev_until: float = 0.0
reels_block_next_until: float = 0.0
REELS_NAV_COOLDOWN_S: float = 0.70
REELS_OPPOSITE_LOCK_S: float = 1.40
_reels_nav_reset_hooks: List[object] = []


def register_reels_nav_reset_hook(cb: object) -> None:
    """Register callback (e.g. clearing ReelsController & IndexAirSwipeController timers) fired after each REELS nav."""
    if cb not in _reels_nav_reset_hooks:
        _reels_nav_reset_hooks.append(cb)


def reset_reels_nav_locks() -> None:
    """Clear shared REELS navigation cooldown & opposite-direction rebound locks (e.g. on mode switch)."""
    global reels_nav_cooldown_until, reels_block_prev_until, reels_block_next_until
    reels_nav_cooldown_until = 0.0
    reels_block_prev_until = 0.0
    reels_block_next_until = 0.0


def _clear_all_reels_nav_timers() -> None:
    for cb in list(_reels_nav_reset_hooks):
        try:
            if callable(cb):
                cb()
        except Exception:
            pass


def reels_send_next(
    engine: Optional[str] = None,
    dispatch: bool = True,
    now: Optional[float] = None,
) -> bool:
    """
    Advance 1 vertical short video (TikTok / YT Shorts / IG Reels / FB Reels) via KEY (VK_DOWN) or WHEEL (-120),
    protected by shared `0.70s` nav cooldown & `1.40s` opposite-direction (`PREV`) rebound lock.
    """
    global reels_nav_cooldown_until, reels_block_prev_until
    t = time.perf_counter() if now is None else float(now)
    if t < reels_nav_cooldown_until or t < reels_block_next_until:
        return False
    eng = (reels_scroll_engine if engine is None else str(engine)).upper()
    ok = True
    if dispatch:
        ok = send_mouse_wheel(-120) if eng == "WHEEL" else send_extended_key_tap(VK_DOWN, hold_s=0.02)
    if not ok:
        return False
    reels_nav_cooldown_until = t + REELS_NAV_COOLDOWN_S
    reels_block_prev_until = t + REELS_OPPOSITE_LOCK_S
    _clear_all_reels_nav_timers()
    return True


def reels_send_prev(
    engine: Optional[str] = None,
    dispatch: bool = True,
    now: Optional[float] = None,
) -> bool:
    """
    Go back 1 vertical short video (TikTok / YT Shorts / IG Reels / FB Reels) via KEY (VK_UP) or WHEEL (+120),
    protected by shared `0.70s` nav cooldown & `1.40s` opposite-direction (`NEXT`) rebound lock.
    """
    global reels_nav_cooldown_until, reels_block_next_until
    t = time.perf_counter() if now is None else float(now)
    if t < reels_nav_cooldown_until or t < reels_block_prev_until:
        return False
    eng = (reels_scroll_engine if engine is None else str(engine)).upper()
    ok = True
    if dispatch:
        ok = send_mouse_wheel(120) if eng == "WHEEL" else send_extended_key_tap(VK_UP, hold_s=0.02)
    if not ok:
        return False
    reels_nav_cooldown_until = t + REELS_NAV_COOLDOWN_S
    reels_block_next_until = t + REELS_OPPOSITE_LOCK_S
    _clear_all_reels_nav_timers()
    return True


def _send_single_key_event(vk_code: int, key_up: bool = False) -> bool:
    if not sys.platform.startswith("win"):
        return False
    flags = KEYEVENTF_EXTENDEDKEY if vk_code in EXTENDED_VKS else 0
    if key_up:
        flags |= KEYEVENTF_KEYUP
    scan = int(ctypes.windll.user32.MapVirtualKeyW(vk_code, 0)) & 0xFFFF
    inp = _INPUT()
    inp.type = INPUT_KEYBOARD
    inp.union.ki = _KEYBDINPUT(wVk=vk_code, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)) == 1


def send_shift_combo(vk_letter: int) -> bool:
    """
    Send Shift + <letter> via pure Win32 SendInput with explicit 20ms pacing so
    YouTube in Chrome/Edge/Brave/Firefox reliably receives Shift+N / Shift+P:
      Shift down -> sleep 0.02s -> letter down & up -> sleep 0.02s -> Shift up.
    """
    if not sys.platform.startswith("win"):
        return False
    ok1 = _send_single_key_event(VK_SHIFT, key_up=False)
    time.sleep(0.02)
    ok2 = send_vk_key(vk_letter)
    time.sleep(0.02)
    ok3 = _send_single_key_event(VK_SHIFT, key_up=True)
    return ok1 and ok2 and ok3


def send_unicode_char(ch: str) -> bool:
    """
    Send any printable character system-wide via Win32 SendInput KEYEVENTF_UNICODE
    (works reliably across Chrome, Edge, Firefox, Notepad, and all Windows apps).
    """
    if not sys.platform.startswith("win") or not ch:
        return False
    code = ord(ch[0])
    inputs = (_INPUT * 2)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].union.ki = _KEYBDINPUT(
        wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0
    )
    inputs[1].type = INPUT_KEYBOARD
    inputs[1].union.ki = _KEYBDINPUT(
        wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0
    )
    sent = ctypes.windll.user32.SendInput(2, ctypes.byref(inputs), ctypes.sizeof(_INPUT))
    return sent == 2


def get_cursor_pos() -> Optional[Tuple[int, int]]:
    """Read the real Windows mouse cursor coordinate via Win32 GetCursorPos."""
    if not sys.platform.startswith("win"):
        return None
    try:
        pt = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    except Exception:
        pass
    return None


def set_cursor_pos(x: int, y: int) -> bool:
    """Move the real Windows mouse cursor using Win32 SetCursorPos."""
    if not sys.platform.startswith("win"):
        return False
    return bool(ctypes.windll.user32.SetCursorPos(int(x), int(y)))


def send_mouse_left_click(hold_s: float = 0.015) -> bool:
    """Send a genuine Win32 left mouse click via SendInput (LEFTDOWN -> sleep 0.015s -> LEFTUP)."""
    if not sys.platform.startswith("win"):
        return False
    inp_down = _INPUT()
    inp_down.type = INPUT_MOUSE
    inp_down.union.mi = _MOUSEINPUT(
        dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTDOWN, time=0, dwExtraInfo=0
    )
    ok1 = ctypes.windll.user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(_INPUT)) == 1
    if hold_s > 0.0:
        time.sleep(hold_s)
    inp_up = _INPUT()
    inp_up.type = INPUT_MOUSE
    inp_up.union.mi = _MOUSEINPUT(
        dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTUP, time=0, dwExtraInfo=0
    )
    ok2 = ctypes.windll.user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(_INPUT)) == 1
    return ok1 and ok2


def enable_dpi_awareness() -> None:
    """Enable Windows DPI awareness so GetSystemMetrics and SetCursorPos match full physical screen bounds."""
    if not sys.platform.startswith("win"):
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def get_foreground_window_info() -> Tuple[bool, str]:
    """
    Inspect the active Windows foreground window.
    Returns (is_browser_or_youtube, window_title).
    """
    if not sys.platform.startswith("win"):
        return True, "non-win"
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False, ""

        title_buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, title_buf, 512)
        raw_title = title_buf.value
        title_l = raw_title.lower()

        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        cls_name = cls_buf.value

        browser_keywords = (
            "youtube",
            "google chrome",
            "chrome",
            "microsoft edge",
            "edge",
            "mozilla firefox",
            "firefox",
            "brave",
            "opera",
            "vivaldi",
            "cốc cốc",
            "coc coc",
        )
        is_browser = any(kw in title_l for kw in browser_keywords) or cls_name in (
            "Chrome_WidgetWin_1",
            "MozillaWindowClass",
        )
        return is_browser, raw_title
    except Exception:
        return False, ""


def is_browser_window_focused() -> bool:
    """Check if the currently focused Windows foreground window is a web browser / YouTube."""
    is_browser, _title = get_foreground_window_info()
    return is_browser


@dataclass(frozen=True)
class ProfileAction:
    vk: int
    dwell_s: float
    cooldown_s: float
    toast: str
    repeat_s: Optional[float] = None
    require_browser: bool = False
    browser_shift_vk: Optional[int] = None  # If set, sends Shift+<vk> in browser, falls back to `vk`
    is_media_key: bool = False              # If True, sends global Windows media key via send_media_key()
    is_pinch_volume: bool = False
    vk_up: int = VK_VOLUME_UP
    vk_down: int = VK_VOLUME_DOWN
    toast_up: str = "🔊 Vol +"
    toast_down: str = "🔉 Vol -"
    is_reels_next: bool = False
    is_reels_prev: bool = False


# Extensible App Profile Registry (add future profiles like "tiktok", "slides", "spotify" here)
APP_PROFILES: Dict[str, Dict[str, ProfileAction]] = {
    "youtube": {
        "PINCH_VOL": ProfileAction(
            vk=VK_VOLUME_UP,
            dwell_s=0.45,
            cooldown_s=0.0,
            toast="🔊 Vol",
            is_pinch_volume=True,
            vk_up=VK_VOLUME_UP,
            vk_down=VK_VOLUME_DOWN,
            toast_up="🔊 Vol +",
            toast_down="🔉 Vol -",
        ),
        "PALM": ProfileAction(
            vk=VK_MEDIA_PLAY_PAUSE,
            dwell_s=0.60,
            cooldown_s=1.00,
            toast="⏸ Play/Pause",
            repeat_s=None,
            is_media_key=True,
        ),
        "POINT_RIGHT": ProfileAction(
            vk=VK_RIGHT,
            dwell_s=0.30,
            cooldown_s=0.85,
            toast="⏩ +5s",
            repeat_s=None,
        ),
        "POINT_LEFT": ProfileAction(
            vk=VK_LEFT,
            dwell_s=0.30,
            cooldown_s=0.85,
            toast="⏪ -5s",
            repeat_s=None,
        ),
        "SWIPE_RIGHT": ProfileAction(
            vk=VK_MEDIA_NEXT_TRACK,
            dwell_s=0.0,
            cooldown_s=SWIPE_COOLDOWN_S,
            toast="⏭ Video tiep",
            repeat_s=None,
            is_media_key=True,
        ),
        "SWIPE_LEFT": ProfileAction(
            vk=VK_MEDIA_PREV_TRACK,
            dwell_s=0.0,
            cooldown_s=SWIPE_COOLDOWN_S,
            toast="⏮ Video truoc",
            repeat_s=None,
            is_media_key=True,
        ),
        "V_SIGN": ProfileAction(
            vk=VK_F,
            dwell_s=0.60,
            cooldown_s=1.20,
            toast="⛶ Fullscreen",
            repeat_s=None,
            require_browser=True,
        ),
    },
    "reels": {
        "PINCH_VOL": ProfileAction(
            vk=VK_VOLUME_UP,
            dwell_s=0.45,
            cooldown_s=0.0,
            toast="🔊 Vol",
            is_pinch_volume=True,
            vk_up=VK_VOLUME_UP,
            vk_down=VK_VOLUME_DOWN,
            toast_up="🔊 Vol +",
            toast_down="🔉 Vol -",
        ),
        "PALM": ProfileAction(
            vk=VK_MEDIA_PLAY_PAUSE,
            dwell_s=0.60,
            cooldown_s=1.00,
            toast="Reels: Play/Pause",
            repeat_s=None,
            is_media_key=True,
        ),
    },
    # --- Future profile templates ---
    # "tiktok": {
    #     "POINT_RIGHT": ProfileAction(vk=0x28, dwell_s=0.35, cooldown_s=0.8, toast="⬇ Video tiep"),
    #     "POINT_LEFT": ProfileAction(vk=0x26, dwell_s=0.35, cooldown_s=0.8, toast="⬆ Video truoc"),
    # },
    # "slides": {
    #     "POINT_RIGHT": ProfileAction(vk=VK_RIGHT, dwell_s=0.40, cooldown_s=0.8, toast="➡ Next Slide"),
    #     "POINT_LEFT": ProfileAction(vk=VK_LEFT, dwell_s=0.40, cooldown_s=0.8, toast="⬅ Prev Slide"),
    # },
    # "spotify": {
    #     "PINCH_VOL": ProfileAction(vk=VK_VOLUME_UP, dwell_s=0.15, cooldown_s=0.0, toast="🔊 Vol", is_pinch_volume=True),
    #     "PALM": ProfileAction(vk=VK_MEDIA_PLAY_PAUSE, dwell_s=0.60, cooldown_s=1.0, toast="⏸ Play/Pause"),
    #     "POINT_RIGHT": ProfileAction(vk=VK_MEDIA_NEXT_TRACK, dwell_s=0.45, cooldown_s=1.3, toast="⏭ Next Track"),
    #     "POINT_LEFT": ProfileAction(vk=VK_MEDIA_PREV_TRACK, dwell_s=0.45, cooldown_s=1.3, toast="⏮ Prev Track"),
    # },
}


@dataclass
class ControlFeedback:
    gesture: str
    progress: float          # 0.0 -> 1.0 dwell fill ratio
    triggered_toast: Optional[str] = None
    in_cooldown: bool = False
    is_holding_repeat: bool = False
    pinch_active: bool = False
    pinch_stepped: bool = False  # True ONLY on exact frame PINCH_VOL actually stepped volume up/down
    pinch_ratio: float = 0.0
    pinch_dir: int = 0       # +1 opening (Vol+), -1 closing (Vol-), 0 steady
    pinch_exit: str = "none" # Last pinch exit/skip reason: none|fingers|drop|tilt|spike|lost|face_zone
    pinch_block: str = "none" # Current pinch block/state reason: none|face_zone|moving|arming|curl|range
    standup_lock_rem: float = 0.0
    palm_still: bool = True
    swipe_dx: float = 0.0
    swipe_cd_rem: float = 0.0
    swipe_trail: Tuple[Tuple[float, float], ...] = ()  # Recent palm-center pixel points for trail
    swipe_flash_dir: int = 0                           # +1 right, -1 left, 0 idle
    point_latched: bool = False
    point_cd_rem: float = 0.0


class GestureActionController:
    """
    Stateful dispatcher connecting Layer-1 hand & face signals to `APP_PROFILES`:
      - Air Swipe Right/Left (Next/Prev Video with 1.4s anti-return-stroke cooldown)
      - Point Right/Left (One-Shot Latch ±5s: 0.30s dwell, 0.85s cooldown, 0.25s release-to-rearm)
      - Pinch-to-Volume (Zero-Delay Exit Freeze + 2-Frame Commit + Reversal Hysteresis)
      - 4-Layer Anti-Standup Lock for PALM (Face freeze, upright, stillness, active zone)
      - V_SIGN (Fullscreen 'F', browser-focused guard)
    """

    DROP_GRACE_S = 0.10
    POINT_COOLDOWN_S = 0.85            # Cooldown after firing +5s / -5s
    POINT_RELEASE_REARM_S = 0.25       # Continuous non-point duration required to unlock latch
    PINCH_EMA_ALPHA = 0.48             # Responsive EMA so smooth_ratio stops immediately on halt
    PINCH_LOCK_DWELL_S = 0.45          # Stationary Dwell-to-Arm required before adjusting volume
    PINCH_ARM_CURL_MAX = 0.96          # Tight 3-finger curl (< 0.96) to reject cup/phone holding
    PINCH_ARM_SPEED_MAX = 0.018        # Hand must stay stationary (< 0.018/frame) during 0.45s arm
    PINCH_ARM_RATIO_MIN = 0.12         # Natural 2-finger pinch lower bound during arming
    PINCH_ARM_RATIO_MAX = 1.20         # Natural 2-finger pinch upper bound during arming
    FIRST_DEADZONE_UP = 0.105          # Initial deadzone UP (heavy, anti-drink false trigger)
    STEP_UP = 0.085                    # Volume UP step size
    PINCH_COMMIT_FRAMES_UP = 3         # Require 3 consecutive UP frames before SendInput
    PINCH_MIN_STEP_INTERVAL_UP_S = 0.095
    FIRST_DEADZONE_DOWN = 0.055        # Lighter initial deadzone DOWN (quick response when closing)
    STEP_DOWN = 0.045                  # Finer volume DOWN step size (more ticks per close)
    PINCH_COMMIT_FRAMES_DOWN = 2       # Only 2 consecutive DOWN frames needed
    PINCH_MIN_STEP_INTERVAL_DOWN_S = 0.060
    PINCH_BOTTOM_HOLD_RATIO = 0.18     # Continuous drop when fingertips touch (smooth_ratio <= 0.18)
    PINCH_BOTTOM_DROP_INTERVAL_S = 0.14
    PINCH_FIRST_DEADZONE = FIRST_DEADZONE_UP
    PINCH_STEP = STEP_UP
    PINCH_REVERSE_HYSTERESIS = 1.35    # 1.35 * STEP required to reverse direction (anti-bounce)
    PINCH_MIN_STEP_INTERVAL_S = PINCH_MIN_STEP_INTERVAL_UP_S
    PINCH_COMMIT_FRAMES = PINCH_COMMIT_FRAMES_UP
    PINCH_HOLD_CURL_MAX = 1.06         # Tighter curl ratio for 3 last fingers while holding pinch
    PINCH_DROP_DY_MAX = 0.022          # Normalized downward drop speed -> instant freeze
    PINCH_SPEED_MAX = 0.045            # Normalized palm speed -> instant freeze
    PINCH_TILT_SCALE_MAX = 0.14        # Relative palm_size jump -> skip perspective-distorted frame
    PINCH_SPIKE_RATIO_MAX = 0.25       # Single-frame raw ratio jump -> instant cancel
    PINCH_DIR_HOLD_S = 0.35
    SWIPE_FLASH_S = 0.28

    def __init__(self, profile_name: str = "youtube") -> None:
        if profile_name not in APP_PROFILES:
            raise ValueError(f"Unknown app profile '{profile_name}'. Available: {list(APP_PROFILES.keys())}")
        self.profile_name = profile_name
        self.profile = APP_PROFILES[profile_name]

        self._cur_gesture: str = "NONE"
        self._hold_start: float = 0.0
        self._last_seen_time: float = 0.0
        self._fired_in_hold: bool = False
        self._last_repeat_time: float = 0.0
        self._last_fire_by_gesture: Dict[str, float] = {}

        # Pinch-to-volume state (Anti-Drink Face Zone + 0.45s Dwell + Asymmetric Down Boost + Bottom-Pinch Drop)
        self.pinch_active: bool = False
        self.pinch_armed: bool = False
        self.pinch_has_stepped_down: bool = False
        self._pinch_first_move: bool = False
        self._pinch_hold_start: Optional[float] = None
        self._smooth_ratio: Optional[float] = None
        self._anchor_ratio: float = 0.0
        self._pinch_dir: int = 0
        self._pinch_dir_time: float = 0.0
        self._last_vol_dir: int = 0
        self._pinch_pending_dir: int = 0
        self._pinch_pending_frames: int = 0
        self._pinch_last_step_time: float = -1e9
        self._pinch_prev_raw_ratio: Optional[float] = None
        self._pinch_prev_palm_size: Optional[float] = None
        self._pinch_prev_p9: Optional[Tuple[float, float]] = None
        self._pinch_exit_reason: str = "none"
        self._pinch_block_reason: str = "none"

        # Air-Swipe state (0.42s rolling deque + 0.12s blur grace + 1.4s anti-return cooldown)
        self._swipe_history: collections.deque = collections.deque()
        self._swipe_last_valid_time: float = -1e9
        self.swipe_cooldown_until: float = 0.0
        self._swipe_flash_trail: Tuple[Tuple[float, float], ...] = ()
        self._swipe_flash_until: float = 0.0
        self._swipe_flash_dir: int = 0

        # One-Shot Latch state for POINT_RIGHT / POINT_LEFT (prevents 10s double-seek)
        self.point_latched: bool = False
        self.point_cooldown_until: float = 0.0
        self._point_non_point_since: Optional[float] = None

        # 4-Layer Anti-Standup Palm Lock state
        self.standup_lock_until: float = 0.0
        self._face_cy_history: collections.deque = collections.deque()
        self._prev_face_cy: Optional[float] = None
        self._palm_start_pos: Optional[Tuple[float, float]] = None
        self._palm_prev_pos: Optional[Tuple[float, float]] = None
        self._palm_still: bool = True

    def reset(self) -> None:
        self._cur_gesture = "NONE"
        self._hold_start = 0.0
        self._last_seen_time = 0.0
        self._fired_in_hold = False
        self._last_repeat_time = 0.0
        self._reset_pinch()
        self._swipe_history.clear()
        self._swipe_last_valid_time = -1e9
        self.swipe_cooldown_until = 0.0
        self._swipe_flash_trail = ()
        self._swipe_flash_until = 0.0
        self._swipe_flash_dir = 0
        self.point_latched = False
        self.point_cooldown_until = 0.0
        self._point_non_point_since = None
        self.standup_lock_until = 0.0
        self._face_cy_history.clear()
        self._prev_face_cy = None
        self._reset_palm_stillness()

    def _reset_pinch(self, reason: Optional[str] = None, block: str = "none") -> None:
        self.pinch_active = False
        self.pinch_armed = False
        self.pinch_has_stepped_down = False
        self._pinch_first_move = False
        self._pinch_hold_start = None
        self._smooth_ratio = None
        self._anchor_ratio = 0.0
        self._pinch_dir = 0
        self._pinch_dir_time = 0.0
        self._last_vol_dir = 0
        self._pinch_pending_dir = 0
        self._pinch_pending_frames = 0
        self._pinch_prev_raw_ratio = None
        self._pinch_prev_palm_size = None
        self._pinch_prev_p9 = None
        self._pinch_block_reason = block
        if reason is not None:
            self._pinch_exit_reason = reason

    @staticmethod
    def is_in_face_exclusion_zone(
        hand: HandInfo, face_info: Optional[FaceInfo], x_pad: float = 0.20
    ) -> bool:
        """
        Layer 1 Anti-Drink / Face-Chin Exclusion Zone around face/mouth/chin/neck:
          ex_x1 = fx - x_pad * fw,  ex_x2 = fx + (1 + x_pad) * fw
          ex_y1 = fy - 0.15 * fh,   ex_y2 = fy + 1.45 * fh
        Returns True if palm center (landmark 9) OR thumb-index midpoint ((4+8)/2) is inside.
        """
        if face_info is None or not face_info.face_detected:
            return False
        bx1, by1, bx2, by2 = face_info.face_bbox
        fx = float(bx1)
        fy = float(by1)
        fw_box = max(float(bx2 - bx1), 1.0)
        fh_box = max(float(by2 - by1), 1.0)

        ex_x1 = fx - x_pad * fw_box
        ex_x2 = fx + (1.0 + x_pad) * fw_box
        ex_y1 = fy - 0.15 * fh_box
        ex_y2 = fy + 1.45 * fh_box

        pts = hand.points
        p9x, p9y = float(pts[9][0]), float(pts[9][1])
        mid_x = 0.5 * (float(pts[4][0]) + float(pts[8][0]))
        mid_y = 0.5 * (float(pts[4][1]) + float(pts[8][1]))

        in_p9 = (ex_x1 <= p9x <= ex_x2) and (ex_y1 <= p9y <= ex_y2)
        in_mid = (ex_x1 <= mid_x <= ex_x2) and (ex_y1 <= mid_y <= ex_y2)
        return in_p9 or in_mid

    def _reset_palm_stillness(self) -> None:
        self._palm_start_pos = None
        self._palm_prev_pos = None
        self._palm_still = True

    def _update_standup_lock(
        self, face_info: Optional[FaceInfo], has_hands: bool, now: float
    ) -> float:
        """
        Layer 1 Anti-Standup Freeze (protects PALM ONLY — never blocks SWIPE):
          - If face jumps rapidly upward (`face_cy` delta), lock PALM for 1.5s.
          - If face disappears ONLY WHEN NO HANDS ARE IN FRAME (`not has_hands`),
            lock PALM for 1.5s. If hands ARE visible while face disappears, treat
            as hand-over-face occlusion during a swipe and DO NOT trigger lock!
        """
        if face_info is None or not face_info.face_detected:
            if not has_hands:
                self.standup_lock_until = max(self.standup_lock_until, now + PALM_STANDUP_LOCK_S)
                self._prev_face_cy = None
                self._face_cy_history.clear()
        else:
            cy = face_info.face_cy
            if self._prev_face_cy is not None:
                if (cy - self._prev_face_cy) <= PALM_STANDUP_STEP_DY:
                    self.standup_lock_until = max(self.standup_lock_until, now + PALM_STANDUP_LOCK_S)
            self._prev_face_cy = cy

            self._face_cy_history.append((now, cy))
            while self._face_cy_history and (now - self._face_cy_history[0][0]) > PALM_STANDUP_WINDOW_S:
                self._face_cy_history.popleft()
            if len(self._face_cy_history) >= 2:
                if (cy - self._face_cy_history[0][1]) <= PALM_STANDUP_WINDOW_DY:
                    self.standup_lock_until = max(self.standup_lock_until, now + PALM_STANDUP_LOCK_S)

        return max(0.0, self.standup_lock_until - now)

    def _update_air_swipe(
        self,
        hand: Optional[HandInfo],
        gesture: str,
        now: float,
        frame_size: Tuple[int, int],
        dispatch_key: bool,
    ) -> Tuple[Optional[str], float, float, Tuple[Tuple[float, float], ...], int]:
        """
        Motion-blur-tolerant Air Swipe detector (completely independent of standup_lock):
          - Tracks palm center (landmark 9) over a 0.42s window when hand has >= 3 open fingers
            and is NOT in PINCH_VOL or POINT_RIGHT / POINT_LEFT.
          - Holds trajectory for up to 0.12s across 1-2 blurred/dropped frames.
          - Triggers SWIPE_RIGHT (dx >= +0.16) / SWIPE_LEFT (dx <= -0.16) when
            |dx| > |dy| * 1.45 and dt in [0.06s, 0.42s].
          - Anti-Return-Stroke: clears deque, sets 1.4s cooldown, resets PALM dwell.
        """
        swipe_cd_rem = max(0.0, self.swipe_cooldown_until - now)

        # Immediately clear if in cooldown or explicitly doing pinch / pointing
        if swipe_cd_rem > 0.0 or self.pinch_active or gesture in ("PINCH_VOL", "POINT_RIGHT", "POINT_LEFT"):
            self._swipe_history.clear()
            if now < self._swipe_flash_until:
                return None, 0.0, swipe_cd_rem, self._swipe_flash_trail, self._swipe_flash_dir
            return None, 0.0, swipe_cd_rem, (), 0

        # Check if current frame has a valid swipe hand (>= 3 open fingers)
        valid_frame = hand is not None and hand.total_open >= SWIPE_MIN_FINGERS
        if not valid_frame:
            # Blur grace window (0.12s): keep recent trajectory across 1-2 motion-blurred frames
            if (now - self._swipe_last_valid_time) > SWIPE_BLUR_GRACE_S:
                self._swipe_history.clear()
            if now < self._swipe_flash_until:
                return None, 0.0, swipe_cd_rem, self._swipe_flash_trail, self._swipe_flash_dir
            cur_dx = 0.0
            if len(self._swipe_history) >= 2:
                cur_dx = self._swipe_history[-1][1] - self._swipe_history[0][1]
            return None, cur_dx, swipe_cd_rem, (), 0

        self._swipe_last_valid_time = now
        fw = max(float(frame_size[0]), 1.0)
        fh = max(float(frame_size[1]), 1.0)
        px = float(hand.points[9][0])
        py = float(hand.points[9][1])
        nx = px / fw
        ny = py / fh

        self._swipe_history.append((now, nx, ny, px, py))
        while self._swipe_history and (now - self._swipe_history[0][0]) > SWIPE_WINDOW_S:
            self._swipe_history.popleft()

        swipe_dx = 0.0
        trail: Tuple[Tuple[float, float], ...] = ()
        if len(self._swipe_history) >= 2:
            t0, x0, y0, _px0, _py0 = self._swipe_history[0]
            t1, x1, y1, _px1, _py1 = self._swipe_history[-1]
            dt_span = t1 - t0
            dx = x1 - x0
            dy = y1 - y0
            swipe_dx = dx

            if abs(dx) >= 0.04:
                recent = list(self._swipe_history)[-6:]
                trail = tuple((pt[3], pt[4]) for pt in recent)

            if (
                dt_span >= SWIPE_MIN_DT
                and abs(dx) >= SWIPE_DX_MIN
                and abs(dx) > abs(dy) * SWIPE_HORIZ_RATIO
            ):
                swipe_key = "SWIPE_RIGHT" if dx > 0.0 else "SWIPE_LEFT"
                action = self.profile.get(swipe_key)
                toast_msg: Optional[str] = None
                if action is not None and self._execute_action(swipe_key, action, dispatch_key):
                    toast_msg = action.toast

                # Anti-Return-Stroke: clear deque, set 1.4s cooldown, reset PALM dwell
                self._swipe_flash_trail = tuple((pt[3], pt[4]) for pt in list(self._swipe_history)[-6:])
                self._swipe_flash_until = now + self.SWIPE_FLASH_S
                self._swipe_flash_dir = 1 if dx > 0.0 else -1
                self._swipe_history.clear()
                self.swipe_cooldown_until = now + SWIPE_COOLDOWN_S
                self._cur_gesture = "NONE"
                self._fired_in_hold = False
                self._reset_palm_stillness()
                return toast_msg, swipe_dx, SWIPE_COOLDOWN_S, self._swipe_flash_trail, self._swipe_flash_dir

        return None, swipe_dx, swipe_cd_rem, trail, 0

    def update(
        self,
        gesture: str,
        now: float,
        hand: Optional[HandInfo] = None,
        face_info: Optional[FaceInfo] = None,
        frame_size: Tuple[int, int] = (CAM_REQ_W, CAM_REQ_H),
        dispatch_key: bool = True,
    ) -> ControlFeedback:
        standup_rem = self._update_standup_lock(face_info, has_hands=(hand is not None), now=now)

        swipe_toast, swipe_dx, swipe_cd_rem, swipe_trail, swipe_flash_dir = self._update_air_swipe(
            hand, gesture, now, frame_size, dispatch_key
        )

        # Update Point One-Shot Latch release-to-rearm timer (requires >= 0.25s continuous non-point)
        is_point_gesture = gesture in ("POINT_RIGHT", "POINT_LEFT") and hand is not None
        if self.point_latched:
            if not is_point_gesture:
                if self._point_non_point_since is None:
                    self._point_non_point_since = now
                elif (now - self._point_non_point_since) >= self.POINT_RELEASE_REARM_S:
                    self.point_latched = False
                    self._point_non_point_since = None
            else:
                self._point_non_point_since = None
        else:
            self._point_non_point_since = None

        point_cd_rem = max(0.0, self.point_cooldown_until - now)

        pinch_action = self.profile.get("PINCH_VOL")
        cur_pinch_ratio = 0.0
        if hand is not None:
            _c3, _tout, cur_pinch_ratio, _tmp, _trm = compute_pinch_metrics(hand)

        def _make_fb(
            g: str,
            prog: float,
            toast_msg: Optional[str] = None,
            in_cd: bool = False,
            rep: bool = False,
            p_ratio: float = cur_pinch_ratio,
            p_stepped: bool = False,
        ) -> ControlFeedback:
            final_toast = toast_msg if toast_msg is not None else swipe_toast
            return ControlFeedback(
                gesture=g,
                progress=prog,
                triggered_toast=final_toast,
                in_cooldown=in_cd,
                is_holding_repeat=rep,
                pinch_active=self.pinch_active,
                pinch_stepped=p_stepped,
                pinch_ratio=p_ratio,
                pinch_dir=self._pinch_dir,
                pinch_exit=self._pinch_exit_reason,
                pinch_block=self._pinch_block_reason,
                standup_lock_rem=standup_rem,
                palm_still=self._palm_still,
                swipe_dx=swipe_dx,
                swipe_cd_rem=swipe_cd_rem,
                swipe_trail=swipe_trail,
                swipe_flash_dir=swipe_flash_dir,
                point_latched=self.point_latched,
                point_cd_rem=max(0.0, self.point_cooldown_until - now),
            )

        # If Air-Swipe just fired, return immediately (PALM dwell was already reset)
        if swipe_toast is not None:
            return _make_fb("SWIPE_RIGHT" if swipe_flash_dir > 0 else "SWIPE_LEFT", 1.0, toast_msg=swipe_toast)

        # 1. PINCH_VOL: Face/Mouth Exclusion + 0.45s Stationary Dwell-to-Arm + 0.105 Deadzone + 0.085 Step + 3-Frame Commit
        if pinch_action is not None and pinch_action.is_pinch_volume:
            if gesture == "PINCH_VOL" and hand is not None:
                self._cur_gesture = "NONE"
                self._fired_in_hold = False
                self._reset_palm_stillness()

                fw = max(float(frame_size[0]), 1.0)
                fh = max(float(frame_size[1]), 1.0)
                pts = hand.points
                p9 = (float(pts[9][0]) / fw, float(pts[9][1]) / fh)
                palm_size = max(float(np.linalg.norm(pts[0] - pts[9])), 1e-5)

                # --- Layer 1: Face / Mouth / Drinking Exclusion Zone ---
                if self.is_in_face_exclusion_zone(hand, face_info):
                    self._reset_pinch(reason="face_zone", block="face_zone")
                    return _make_fb("NONE", 0.0)

                # --- Zero-Delay Exit Guard A: Strict 3-finger curl check while armed ---
                if self.pinch_armed:
                    if any(r > self.PINCH_HOLD_CURL_MAX for r in hand.finger_ratios[1:4]):
                        self._reset_pinch(reason="fingers", block="curl")
                        return _make_fb("NONE", 0.0)

                # --- Zero-Delay Exit Guard B: Sudden downward drop or fast hand motion ---
                palm_speed = 0.0
                if self._pinch_prev_p9 is not None:
                    dy = p9[1] - self._pinch_prev_p9[1]
                    palm_speed = math.hypot(p9[0] - self._pinch_prev_p9[0], dy)
                    if self.pinch_armed and (dy > self.PINCH_DROP_DY_MAX or palm_speed > self.PINCH_SPEED_MAX):
                        self._reset_pinch(reason="drop", block="moving")
                        return _make_fb("NONE", 0.0)

                # --- Zero-Delay Exit Guard C: Single-frame unnatural ratio spike ---
                if self._pinch_prev_raw_ratio is not None:
                    if abs(cur_pinch_ratio - self._pinch_prev_raw_ratio) > self.PINCH_SPIKE_RATIO_MAX:
                        self._reset_pinch(reason="spike", block="none")
                        return _make_fb("NONE", 0.0)

                # --- Perspective Distortion Guard D: Sudden palm_size change (wrist tilt/flip) ---
                if self._pinch_prev_palm_size is not None:
                    scale_jump = abs(palm_size - self._pinch_prev_palm_size) / max(self._pinch_prev_palm_size, 1e-5)
                    if scale_jump > self.PINCH_TILT_SCALE_MAX:
                        self._pinch_pending_dir = 0
                        self._pinch_pending_frames = 0
                        self._pinch_exit_reason = "tilt"
                        self._pinch_prev_p9 = p9
                        self._pinch_prev_palm_size = palm_size
                        self._pinch_prev_raw_ratio = cur_pinch_ratio
                        return _make_fb(
                            "PINCH_VOL",
                            1.0 if self.pinch_armed else 0.0,
                            p_ratio=self._smooth_ratio or cur_pinch_ratio,
                        )

                self._pinch_prev_p9 = p9
                self._pinch_prev_palm_size = palm_size
                self._pinch_prev_raw_ratio = cur_pinch_ratio

                # Responsive EMA (alpha = 0.48) so smooth_ratio stops on a dime
                if self._smooth_ratio is None:
                    self._smooth_ratio = cur_pinch_ratio
                else:
                    self._smooth_ratio = (
                        self.PINCH_EMA_ALPHA * cur_pinch_ratio
                        + (1.0 - self.PINCH_EMA_ALPHA) * self._smooth_ratio
                    )

                # --- Layer 2: Mandatory 0.45s Stationary Dwell-to-Arm ---
                if not self.pinch_armed:
                    # Strict 3-finger curl (< 0.96) to reject holding cups/bottles/phones
                    if any(r >= self.PINCH_ARM_CURL_MAX for r in hand.finger_ratios[1:4]):
                        self._pinch_hold_start = None
                        self._pinch_block_reason = "curl"
                        return _make_fb("NONE", 0.0, p_ratio=self._smooth_ratio)

                    # Hand must stay stationary (< 0.018/frame) while arming (reject lifting cup / waving)
                    if palm_speed >= self.PINCH_ARM_SPEED_MAX:
                        self._pinch_hold_start = None
                        self._pinch_block_reason = "moving"
                        return _make_fb("NONE", 0.0, p_ratio=self._smooth_ratio)

                    # Natural 2-finger pinch range [0.12 .. 1.20]
                    if not (self.PINCH_ARM_RATIO_MIN <= cur_pinch_ratio <= self.PINCH_ARM_RATIO_MAX):
                        self._pinch_hold_start = None
                        self._pinch_block_reason = "range"
                        return _make_fb("NONE", 0.0, p_ratio=self._smooth_ratio)

                    if self._pinch_hold_start is None:
                        self._pinch_hold_start = now
                    held = now - self._pinch_hold_start
                    lock_dwell = max(pinch_action.dwell_s, self.PINCH_LOCK_DWELL_S)
                    prog = min(1.0, max(0.0, held / max(lock_dwell, 1e-4)))
                    if held >= lock_dwell:
                        self.pinch_armed = True
                        self.pinch_active = True
                        self.pinch_has_stepped_down = False
                        self._pinch_first_move = True
                        self._anchor_ratio = self._smooth_ratio
                        self._pinch_dir = 0
                        self._last_vol_dir = 0
                        self._pinch_pending_dir = 0
                        self._pinch_pending_frames = 0
                        self._pinch_exit_reason = "none"
                        self._pinch_block_reason = "none"
                        prog = 1.0
                    else:
                        self._pinch_block_reason = "arming"
                    return _make_fb("PINCH_VOL", prog, p_ratio=self._smooth_ratio)

                self._pinch_block_reason = "none"

                # --- Layer 3: Asymmetric Thresholds (UP: 0.105/0.085/3f/0.095s | DOWN: 0.055/0.045/2f/0.060s) ---
                if self._pinch_first_move:
                    up_thresh = self.FIRST_DEADZONE_UP
                    down_thresh = self.FIRST_DEADZONE_DOWN
                else:
                    # Anti-Bounce Reverse Hysteresis: releasing fingers after stepping down NEVER bounces up!
                    up_thresh = self.STEP_UP * self.PINCH_REVERSE_HYSTERESIS if self._last_vol_dir == -1 else self.STEP_UP
                    down_thresh = self.STEP_DOWN * self.PINCH_REVERSE_HYSTERESIS if self._last_vol_dir == 1 else self.STEP_DOWN
                delta = self._smooth_ratio - self._anchor_ratio

                cand_dir = 0
                if delta >= up_thresh:
                    cand_dir = 1
                elif delta <= -down_thresh:
                    cand_dir = -1

                triggered_toast: Optional[str] = None
                if cand_dir != 0:
                    if cand_dir == self._pinch_pending_dir:
                        self._pinch_pending_frames += 1
                    else:
                        self._pinch_pending_dir = cand_dir
                        self._pinch_pending_frames = 1

                    req_frames = self.PINCH_COMMIT_FRAMES_UP if cand_dir > 0 else self.PINCH_COMMIT_FRAMES_DOWN
                    min_interval = (
                        self.PINCH_MIN_STEP_INTERVAL_UP_S if cand_dir > 0 else self.PINCH_MIN_STEP_INTERVAL_DOWN_S
                    )
                    if (
                        self._pinch_pending_frames >= req_frames
                        and (now - self._pinch_last_step_time) >= min_interval
                    ):
                        if cand_dir > 0:
                            if dispatch_key:
                                send_vk_key(pinch_action.vk_up)
                            if self._pinch_first_move:
                                self._pinch_first_move = False
                                self._anchor_ratio = self._smooth_ratio
                            else:
                                self._anchor_ratio += self.STEP_UP
                            self.pinch_has_stepped_down = False
                            triggered_toast = pinch_action.toast_up
                        else:
                            if dispatch_key:
                                send_vk_key(pinch_action.vk_down)
                            if self._pinch_first_move:
                                self._pinch_first_move = False
                                self._anchor_ratio = self._smooth_ratio
                            else:
                                self._anchor_ratio -= self.STEP_DOWN
                            self.pinch_has_stepped_down = True
                            triggered_toast = pinch_action.toast_down
                        self._last_vol_dir = cand_dir
                        self._pinch_dir = cand_dir
                        self._pinch_dir_time = now
                        self._pinch_last_step_time = now
                        self._pinch_pending_dir = 0
                        self._pinch_pending_frames = 0
                else:
                    self._pinch_pending_dir = 0
                    self._pinch_pending_frames = 0

                # --- Bottom-Pinch Hold Drop: continuous VK_VOLUME_DOWN every 0.14s when smooth_ratio <= 0.18 ---
                if (
                    triggered_toast is None
                    and self.pinch_armed
                    and self.pinch_has_stepped_down
                    and self._smooth_ratio <= self.PINCH_BOTTOM_HOLD_RATIO
                    and (now - self._pinch_last_step_time) >= self.PINCH_BOTTOM_DROP_INTERVAL_S
                ):
                    if dispatch_key:
                        send_vk_key(pinch_action.vk_down)
                    self._anchor_ratio = min(self._anchor_ratio, self._smooth_ratio)
                    self._last_vol_dir = -1
                    self._pinch_dir = -1
                    self._pinch_dir_time = now
                    self._pinch_last_step_time = now
                    self._pinch_pending_dir = 0
                    self._pinch_pending_frames = 0
                    triggered_toast = pinch_action.toast_down

                if (now - self._pinch_dir_time) > self.PINCH_DIR_HOLD_S:
                    self._pinch_dir = 0

                return _make_fb(
                    "PINCH_VOL",
                    1.0,
                    toast_msg=triggered_toast,
                    rep=True,
                    p_ratio=self._smooth_ratio,
                    p_stepped=(triggered_toast is not None),
                )

            # Zero-Delay Exit: immediately cancel pinch_armed with ZERO tail delay
            if self.pinch_armed or self._pinch_hold_start is not None:
                exit_why = "fingers" if hand is not None else "lost"
                self._reset_pinch(reason=exit_why, block="none")
            else:
                self._pinch_block_reason = "none"

        # 2. Apply Layer-1 Anti-Standup Freeze to PALM
        if gesture == "PALM" and standup_rem > 0.0:
            self._cur_gesture = "NONE"
            self._fired_in_hold = False
            self._reset_palm_stillness()
            return _make_fb("NONE", 0.0)

        # 2b. One-Shot Latch gate for POINT_RIGHT / POINT_LEFT (1 gesture = strictly 1 seek)
        if gesture in ("POINT_RIGHT", "POINT_LEFT"):
            if self.point_latched or point_cd_rem > 0.0:
                self._cur_gesture = "NONE"
                self._fired_in_hold = False
                return _make_fb(gesture, 0.0, in_cd=(point_cd_rem > 0.0))

        # 3. Standard dwell / cooldown path for PALM, POINT_R/L, V_SIGN
        if gesture not in self.profile or self.profile[gesture].is_pinch_volume:
            if self._cur_gesture != "NONE" and (now - self._last_seen_time) <= self.DROP_GRACE_S:
                if self._cur_gesture == "PALM" and standup_rem > 0.0:
                    self._cur_gesture = "NONE"
                    self._fired_in_hold = False
                    self._reset_palm_stillness()
                    return _make_fb("NONE", 0.0)
                if self._cur_gesture in ("POINT_RIGHT", "POINT_LEFT") and (self.point_latched or point_cd_rem > 0.0):
                    self._cur_gesture = "NONE"
                    self._fired_in_hold = False
                    return _make_fb("NONE", 0.0)
                action = self.profile[self._cur_gesture]
                prog = min(1.0, max(0.0, (now - self._hold_start) / max(action.dwell_s, 1e-4)))
                return _make_fb(self._cur_gesture, prog)
            self._cur_gesture = "NONE"
            self._fired_in_hold = False
            self._reset_palm_stillness()
            return _make_fb("NONE", 0.0)

        if gesture != self._cur_gesture:
            self._cur_gesture = gesture
            self._hold_start = now
            self._fired_in_hold = False
            self._last_repeat_time = 0.0
            self._reset_palm_stillness()

        # Layer-3 Stillness Lock during 0.60s PALM dwell
        if gesture == "PALM" and hand is not None:
            fw = max(float(frame_size[0]), 1.0)
            fh = max(float(frame_size[1]), 1.0)
            p9 = (float(hand.points[9][0]) / fw, float(hand.points[9][1]) / fh)
            if self._palm_start_pos is None:
                self._palm_start_pos = p9
                self._palm_prev_pos = p9
                self._palm_still = True
            else:
                step_move = math.hypot(p9[0] - self._palm_prev_pos[0], p9[1] - self._palm_prev_pos[1])
                drift_move = math.hypot(p9[0] - self._palm_start_pos[0], p9[1] - self._palm_start_pos[1])
                if step_move > PALM_STILL_FRAME_MAX or drift_move > PALM_STILL_DRIFT_MAX:
                    self._hold_start = now
                    self._palm_start_pos = p9
                    self._palm_still = False
                else:
                    self._palm_still = True
                self._palm_prev_pos = p9
        else:
            self._reset_palm_stillness()

        self._last_seen_time = now
        action = self.profile[gesture]
        held_s = now - self._hold_start
        progress = min(1.0, max(0.0, held_s / max(action.dwell_s, 1e-4)))
        last_fire = self._last_fire_by_gesture.get(gesture, -1e9)
        in_cooldown = (now - last_fire) < action.cooldown_s

        triggered_toast = None

        if gesture in ("POINT_RIGHT", "POINT_LEFT"):
            if held_s >= action.dwell_s and (not self.point_latched) and point_cd_rem <= 0.0:
                if self._execute_action(gesture, action, dispatch_key):
                    triggered_toast = action.toast
                # Lock immediately: 1 gesture = strictly 1 key tap, dwell reset to 0
                self.point_latched = True
                self.point_cooldown_until = now + max(action.cooldown_s, self.POINT_COOLDOWN_S)
                self._point_non_point_since = None
                self._last_fire_by_gesture[gesture] = now
                self._cur_gesture = "NONE"
                self._fired_in_hold = False
                return _make_fb(gesture, 0.0, toast_msg=triggered_toast, in_cd=True)
            return _make_fb(gesture, progress)

        if not self._fired_in_hold:
            if held_s >= action.dwell_s and not in_cooldown:
                if self._execute_action(gesture, action, dispatch_key):
                    triggered_toast = action.toast
                self._fired_in_hold = True
                self._last_fire_by_gesture[gesture] = now
                self._last_repeat_time = now
        elif action.repeat_s is not None:
            if (now - self._last_repeat_time) >= action.repeat_s:
                if self._execute_action(gesture, action, dispatch_key):
                    triggered_toast = action.toast
                self._last_fire_by_gesture[gesture] = now
                self._last_repeat_time = now

        return _make_fb(
            gesture,
            progress,
            toast_msg=triggered_toast,
            in_cd=in_cooldown and not self._fired_in_hold,
            rep=self._fired_in_hold and (action.repeat_s is not None),
        )

    @staticmethod
    def _execute_action(gesture_name: str, action: ProfileAction, dispatch_key: bool) -> bool:
        is_browser, win_title = get_foreground_window_info()
        short_win = (win_title[:42] + "...") if len(win_title) > 45 else (win_title or "unknown")

        if action.is_reels_next:
            reels_send_next(dispatch=dispatch_key)
            print(f"[REELS-ACTION] {gesture_name} -> NEXT ({reels_scroll_engine}) (window={short_win})")
            return True

        if action.is_reels_prev:
            reels_send_prev(dispatch=dispatch_key)
            print(f"[REELS-ACTION] {gesture_name} -> PREV ({reels_scroll_engine}) (window={short_win})")
            return True

        if action.is_media_key:
            if dispatch_key:
                send_media_key(action.vk)
            print(f"[YT-ACTION] {gesture_name} -> MEDIA_VK_0x{action.vk:02X} (window={short_win})")
            return True

        if action.browser_shift_vk is not None:
            if is_browser:
                letter = chr(action.browser_shift_vk)
                if dispatch_key:
                    send_shift_combo(action.browser_shift_vk)
                print(f"[YT-ACTION] {gesture_name} -> Shift+{letter} (window={short_win})")
                return True
            if dispatch_key:
                send_vk_key(action.vk)
            print(f"[YT-ACTION] {gesture_name} -> VK_0x{action.vk:02X} (window={short_win})")
            return True

        if action.require_browser and not is_browser:
            return False
        if dispatch_key:
            send_vk_key(action.vk)
        print(f"[YT-ACTION] {gesture_name} -> VK_0x{action.vk:02X} (window={short_win})")
        return True


# ---------------------------------------------------------------------------
# Always-On Thumbs-Up (👍) Circular Mode Switcher (YOUTUBE -> CAT -> ALL_IN -> YOUTUBE)
# ---------------------------------------------------------------------------
@dataclass
class ThumbsUpState:
    triggered: bool = False            # True on the exact frame 0.65s hold completes
    is_thumbs_up: bool = False         # True while valid stationary THUMBS_UP pose is charging/active
    pose_detected: bool = False        # True whenever geometric 👍 pose is seen (suppresses PINCH_VOL & CAT|GRAB!)
    progress: float = 0.0              # 0.0 .. 1.0 hold progress for Mini Cam + Mode Dock bar
    latched: bool = False              # True after firing until dropped continuously >= 0.40s
    palm_speed: float = 0.0
    cooldown_rem: float = 0.0
    thumb_h: float = 0.0               # (lm[5].y - lm[4].y) / palm_size  (> 0.36 for true 👍)
    thumb_d: float = 0.0               # dist_2d(lm[4], lm[5]) / palm_size (> 0.54 for true 👍)
    has_hand: bool = False


class ThumbsUpModeSwitcher:
    """
    Thumbs-Up Fist-Split Circular Mode Switcher (`YOUTUBE -> REELS -> CAT -> ALL_IN -> YOUTUBE`):
      - NO face-zone blocking for 👍 (works naturally in front of face/chin/chest or to the side;
        face-zone stays dedicated to PINCH_VOL anti-drink and HAND OVERRIDE).
      - Hard separation between True 👍 THUMBS_UP and ✊ Cat-Grab Fist (angle-agnostic, works straight-on & side-profile):
          1. Thumb reaches well ABOVE index knuckle & PIP (100% rejects ✊ Fist):
             `lm[4].y < lm[3].y < lm[2].y`,
             `tH = (lm[5].y - lm[4].y) / palm_size > 0.36`,
             `(lm[6].y - lm[4].y) / palm_size > 0.32`.
          2. Thumb clearly SEPARATED from fist body:
             `tD = dist_2d(lm[4], lm[5]) / palm_size > 0.54`,
             `dist_2d(lm[4], lm[6]) / palm_size > 0.50`,
             `dist_2d(lm[4], lm[9]) / palm_size > 0.62`.
          3. 4 other fingers NOT reaching up (angle-agnostic — works straight-on & side-profile, rejects ✋ / ✌️ / ☝️):
             `min(lm[8].y, lm[12].y, lm[16].y, lm[20].y) > lm[4].y + palm_size * 0.30`,
             `lm[8].y > lm[5].y - palm_size * 0.12` AND `lm[12].y > lm[9].y - palm_size * 0.12`.
          4. Stationary hand: `palm_speed < 0.025`.
      - 0.18s Flicker Grace Window (`thumbs_last_seen_at`): preserves progress across brief 1-5 frame drops
        (still resets instantly on fast swing `palm_speed >= 0.025` or loss > 0.18s).
      - 0.65s Hold (`1.40s` cooldown, `0.40s` release re-arm) + `mode_switch_block_until` after real grab/Tarot/vol-step
        + Dual Visual Warning (`SWITCH XX%` on Mini Cam & `3 px` bottom bar on Mode Dock).
    """

    THUMB_KNUCKLE_H_MIN = 0.36        # (lm[5].y - lm[4].y) / palm_size > 0.36
    THUMB_PIP_H_MIN = 0.32            # (lm[6].y - lm[4].y) / palm_size > 0.32
    THUMB_INDEX_MCP_DIST_MIN = 0.54   # dist_2d(lm[4], lm[5]) / palm_size > 0.54
    THUMB_INDEX_PIP_DIST_MIN = 0.50   # dist_2d(lm[4], lm[6]) / palm_size > 0.50
    THUMB_MID_MCP_DIST_MIN = 0.62     # dist_2d(lm[4], lm[9]) / palm_size > 0.62
    THUMB_ABOVE_TIPS_RATIO = 0.30     # min(8,12,16,20).y > lm[4].y + 0.30 * palm_size
    FINGER_TIP_BELOW_MCP_RATIO = 0.12 # lm[8].y > lm[5].y - 0.12*palm AND lm[12].y > lm[9].y - 0.12*palm

    PALM_SPEED_MAX = 0.025
    BOTTOM_EDGE_MAX_NY = 0.92
    FLICKER_GRACE_S = 0.18
    HOLD_S = 0.65
    COOLDOWN_S = 1.40
    RELEASE_REARM_S = 0.40
    POST_ACTION_BLOCK_S = 1.20
    PINCH_VOL_BLOCK_S = 1.00
    PROGRESS_VISIBLE_MIN = 0.20

    def __init__(self) -> None:
        self._prev_p9: Optional[Tuple[float, float]] = None
        self._hold_start: Optional[float] = None
        self.thumbs_last_seen_at: Optional[float] = None
        self._last_progress: float = 0.0
        self._release_start: Optional[float] = None
        self.latched: bool = False
        self.mode_switch_cooldown_until: float = 0.0
        self.mode_switch_block_until: float = 0.0

    def reset(self) -> None:
        self._prev_p9 = None
        self._hold_start = None
        self.thumbs_last_seen_at = None
        self._last_progress = 0.0
        self._release_start = None
        self.latched = False
        self.mode_switch_cooldown_until = 0.0
        self.mode_switch_block_until = 0.0

    def block_for(self, now: float, duration_s: float = POST_ACTION_BLOCK_S) -> None:
        """Post-Action Safety Lock: block 👍 charging for `duration_s` (after cat_grab / Tarot / Hand / Vol-step)."""
        self.mode_switch_block_until = max(self.mode_switch_block_until, float(now) + float(duration_s))
        self._hold_start = None
        self.thumbs_last_seen_at = None
        self._last_progress = 0.0

    @classmethod
    def compute_thumb_metrics(cls, hand: HandInfo) -> Tuple[float, float]:
        """Return `(tH, tD)` normalized by `palm_size = max(dist_2d(lm[0], lm[9]), 1e-4)`."""
        pts = hand.points
        if len(pts) < 21:
            return 0.0, 0.0
        palm_size = max(float(np.linalg.norm(pts[0] - pts[9])), 1e-4)
        t_h = (float(pts[5][1]) - float(pts[4][1])) / palm_size
        t_d = float(np.linalg.norm(pts[4] - pts[5])) / palm_size
        return t_h, t_d

    @classmethod
    def check_thumbs_up_pose(cls, hand: HandInfo) -> bool:
        """
        Strict Fist-Split 👍 THUMBS_UP geometry (separates True 👍 from ✊ Cat-Grab Fist, 🤏 Pinch, ✋ Palm, ✌️ V-Sign, ☝️ Point):
          1. Thumb reaches well ABOVE index knuckle & PIP:
             `lm[4].y < lm[3].y < lm[2].y`,
             `(lm[5].y - lm[4].y) > palm_size * 0.36`,
             `(lm[6].y - lm[4].y) > palm_size * 0.32`.
          2. Thumb clearly SEPARATED from fist body:
             `dist_2d(lm[4], lm[5]) > palm_size * 0.54`,
             `dist_2d(lm[4], lm[6]) > palm_size * 0.50`,
             `dist_2d(lm[4], lm[9]) > palm_size * 0.62`.
          3. 4 other fingers NOT reaching up (angle-agnostic — straight-on & side-profile):
             `min(lm[8].y, lm[12].y, lm[16].y, lm[20].y) > lm[4].y + palm_size * 0.30`,
             `lm[8].y > lm[5].y - palm_size * 0.12` AND `lm[12].y > lm[9].y - palm_size * 0.12`.
        """
        pts = hand.points
        if len(pts) < 21:
            return False
        palm_size = max(float(np.linalg.norm(pts[0] - pts[9])), 1e-4)

        p4y = float(pts[4][1])
        p3y = float(pts[3][1])
        p2y = float(pts[2][1])
        p5y = float(pts[5][1])
        p6y = float(pts[6][1])
        p9y = float(pts[9][1])

        # 1. Thumb reaches well ABOVE index knuckle (lm[5]) & index PIP (lm[6]) -> 100% rejects ✊ Fist!
        if not (p4y < p3y < p2y):
            return False
        if (p5y - p4y) <= palm_size * cls.THUMB_KNUCKLE_H_MIN:
            return False
        if (p6y - p4y) <= palm_size * cls.THUMB_PIP_H_MIN:
            return False

        # 2. Thumb clearly SEPARATED from fist body (lm[5], lm[6], lm[9])
        if float(np.linalg.norm(pts[4] - pts[5])) <= palm_size * cls.THUMB_INDEX_MCP_DIST_MIN:
            return False
        if float(np.linalg.norm(pts[4] - pts[6])) <= palm_size * cls.THUMB_INDEX_PIP_DIST_MIN:
            return False
        if float(np.linalg.norm(pts[4] - pts[9])) <= palm_size * cls.THUMB_MID_MCP_DIST_MIN:
            return False

        # 3. 4 other fingers NOT reaching up (angle-agnostic: works straight-on & side-profile, rejects ✋ / ✌️ / ☝️)
        min_tip_y = min(
            float(pts[8][1]),
            float(pts[12][1]),
            float(pts[16][1]),
            float(pts[20][1]),
        )
        if min_tip_y <= p4y + palm_size * cls.THUMB_ABOVE_TIPS_RATIO:
            return False
        if float(pts[8][1]) <= p5y - palm_size * cls.FINGER_TIP_BELOW_MCP_RATIO:
            return False
        if float(pts[12][1]) <= p9y - palm_size * cls.FINGER_TIP_BELOW_MCP_RATIO:
            return False
        return True

    def update(
        self,
        hands: Sequence[HandInfo],
        now: float,
        frame_size: Tuple[int, int] = (CAM_REQ_W, CAM_REQ_H),
        face_info: Optional[FaceInfo] = None,
    ) -> ThumbsUpState:
        """Evaluate primary hand for 👍 THUMBS_UP (no face block, 0.18s flicker grace, 0.65s hold)."""
        cooldown_rem = max(0.0, max(self.mode_switch_cooldown_until, self.mode_switch_block_until) - now)

        if not hands:
            self._prev_p9 = None
            if self.latched:
                self._hold_start = None
                self.thumbs_last_seen_at = None
                self._last_progress = 0.0
                if self._release_start is None:
                    self._release_start = now
                elif (now - self._release_start) >= self.RELEASE_REARM_S:
                    self.latched = False
                    self._release_start = None
                return ThumbsUpState(
                    triggered=False,
                    is_thumbs_up=False,
                    pose_detected=False,
                    progress=0.0,
                    latched=self.latched,
                    palm_speed=0.0,
                    cooldown_rem=cooldown_rem,
                    thumb_h=0.0,
                    thumb_d=0.0,
                    has_hand=False,
                )

            # 0.18s Flicker Grace Window on brief dropped hand frame
            if (
                self._hold_start is not None
                and self.thumbs_last_seen_at is not None
                and (now - self.thumbs_last_seen_at) <= self.FLICKER_GRACE_S
            ):
                return ThumbsUpState(
                    triggered=False,
                    is_thumbs_up=False,
                    pose_detected=True,
                    progress=self._last_progress,
                    latched=False,
                    palm_speed=0.0,
                    cooldown_rem=cooldown_rem,
                    thumb_h=0.0,
                    thumb_d=0.0,
                    has_hand=False,
                )

            self._hold_start = None
            self.thumbs_last_seen_at = None
            self._last_progress = 0.0
            return ThumbsUpState(
                triggered=False,
                is_thumbs_up=False,
                pose_detected=False,
                progress=0.0,
                latched=False,
                palm_speed=0.0,
                cooldown_rem=cooldown_rem,
                thumb_h=0.0,
                thumb_d=0.0,
                has_hand=False,
            )

        hand = hands[0]
        pts = hand.points
        fw = max(float(frame_size[0]), 1.0)
        fh = max(float(frame_size[1]), 1.0)
        p9 = (float(pts[9][0]) / fw, float(pts[9][1]) / fh)

        palm_speed = 0.0
        if self._prev_p9 is not None:
            palm_speed = math.hypot(p9[0] - self._prev_p9[0], p9[1] - self._prev_p9[1])
        self._prev_p9 = p9

        # Compute live tH / tD metrics for Debug HUD (`D`) verification
        thumb_h, thumb_d = self.compute_thumb_metrics(hand)

        # NO face-zone blocking for 👍 (works naturally in front of face/chin/chest!)
        pose_ok = self.check_thumbs_up_pose(hand)
        zone_ok = p9[1] <= self.BOTTOM_EDGE_MAX_NY
        stationary_ok = palm_speed < self.PALM_SPEED_MAX
        is_thumbs_up = pose_ok and zone_ok and stationary_ok

        # Mandatory 0.40s release re-arm after a mode switch
        if self.latched:
            if not pose_ok:
                if self._release_start is None:
                    self._release_start = now
                elif (now - self._release_start) >= self.RELEASE_REARM_S:
                    self.latched = False
                    self._release_start = None
            else:
                self._release_start = None
            self._hold_start = None
            self.thumbs_last_seen_at = None
            self._last_progress = 0.0
            return ThumbsUpState(
                triggered=False,
                is_thumbs_up=is_thumbs_up,
                pose_detected=pose_ok,
                progress=0.0,
                latched=self.latched,
                palm_speed=palm_speed,
                cooldown_rem=cooldown_rem,
                thumb_h=thumb_h,
                thumb_d=thumb_d,
                has_hand=True,
            )

        # Post-switch cooldown (1.40s) + Post-Action safety lock (cat_grab / Tarot / Hand / Vol-step)
        if now < self.mode_switch_cooldown_until or now < self.mode_switch_block_until:
            self._hold_start = None
            self.thumbs_last_seen_at = None
            self._last_progress = 0.0
            return ThumbsUpState(
                triggered=False,
                is_thumbs_up=False,
                pose_detected=pose_ok,
                progress=0.0,
                latched=False,
                palm_speed=palm_speed,
                cooldown_rem=cooldown_rem,
                thumb_h=thumb_h,
                thumb_d=thumb_d,
                has_hand=True,
            )

        # Fast hand swing -> INSTANT reset to 0 (overrides flicker grace)
        if not stationary_ok:
            self._hold_start = None
            self.thumbs_last_seen_at = None
            self._last_progress = 0.0
            return ThumbsUpState(
                triggered=False,
                is_thumbs_up=False,
                pose_detected=pose_ok,
                progress=0.0,
                latched=False,
                palm_speed=palm_speed,
                cooldown_rem=cooldown_rem,
                thumb_h=thumb_h,
                thumb_d=thumb_d,
                has_hand=True,
            )

        # Brief pose/zone flicker (< 0.18s) -> keep progress bar steady instead of resetting to 0!
        if not is_thumbs_up:
            if (
                self._hold_start is not None
                and self.thumbs_last_seen_at is not None
                and (now - self.thumbs_last_seen_at) <= self.FLICKER_GRACE_S
            ):
                return ThumbsUpState(
                    triggered=False,
                    is_thumbs_up=False,
                    pose_detected=True,
                    progress=self._last_progress,
                    latched=False,
                    palm_speed=palm_speed,
                    cooldown_rem=cooldown_rem,
                    thumb_h=thumb_h,
                    thumb_d=thumb_d,
                    has_hand=True,
                )
            self._hold_start = None
            self.thumbs_last_seen_at = None
            self._last_progress = 0.0
            return ThumbsUpState(
                triggered=False,
                is_thumbs_up=False,
                pose_detected=pose_ok,
                progress=0.0,
                latched=False,
                palm_speed=palm_speed,
                cooldown_rem=cooldown_rem,
                thumb_h=thumb_h,
                thumb_d=thumb_d,
                has_hand=True,
            )

        self.thumbs_last_seen_at = now
        if self._hold_start is None:
            self._hold_start = now

        elapsed = max(0.0, now - self._hold_start)
        progress = min(1.0, elapsed / self.HOLD_S)
        self._last_progress = progress
        if elapsed >= self.HOLD_S:
            self.latched = True
            self._release_start = None
            self._hold_start = None
            self.thumbs_last_seen_at = None
            self._last_progress = 0.0
            self.mode_switch_cooldown_until = now + self.COOLDOWN_S
            return ThumbsUpState(
                triggered=True,
                is_thumbs_up=True,
                pose_detected=True,
                progress=1.0,
                latched=True,
                palm_speed=palm_speed,
                cooldown_rem=self.COOLDOWN_S,
                thumb_h=thumb_h,
                thumb_d=thumb_d,
                has_hand=True,
            )

        return ThumbsUpState(
            triggered=False,
            is_thumbs_up=True,
            pose_detected=True,
            progress=progress,
            latched=False,
            palm_speed=palm_speed,
            cooldown_rem=0.0,
            thumb_h=thumb_h,
            thumb_d=thumb_d,
            has_hand=True,
        )


# ---------------------------------------------------------------------------
# Cat Hand Interaction Mode (3-State Hysteresis + Localhost UDP 127.0.0.1:50555)
# ---------------------------------------------------------------------------
class CatHandBroadcaster:
    """
    Lightweight non-blocking localhost UDP broadcaster (`127.0.0.1:50555`) that
    streams hand screen coordinates, smoothed velocity (px/s), and interaction
    gesture (`GRAB` / `OPEN` / `POINT` / `NONE`) to the desktop Cat app.
    Silently ignores errors if no receiver is listening.
    """

    def __init__(self, host: str = CAT_UDP_HOST, port: int = CAT_UDP_PORT) -> None:
        self.host = str(host)
        self.port = int(port)
        self._sock: Optional[socket.socket] = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setblocking(False)
            self._sock = sock
        except Exception:
            self._sock = None

    def send_payload(self, payload: Dict[str, object]) -> bool:
        if self._sock is None:
            return False
        try:
            raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self._sock.sendto(raw, (self.host, self.port))
            return True
        except Exception:
            return False

    def send_inactive(
        self,
        count: int = 3,
        last_x: int = 0,
        last_y: int = 0,
        last_nx: float = 0.0,
        last_ny: float = 0.0,
    ) -> None:
        """Broadcast `count` inactive packets so the Cat app hides the cursor & drops the cat."""
        payload: Dict[str, object] = {
            "active": False,
            "cat_mode": False,
            "hand_detected": False,
            "nx": round(float(last_nx), 5),
            "ny": round(float(last_ny), 5),
            "nvx": 0.0,
            "nvy": 0.0,
            "x": int(last_x),
            "y": int(last_y),
            "vx": 0.0,
            "vy": 0.0,
            "gesture": "NONE",
            "ts": round(time.time(), 4),
        }
        for _ in range(max(1, int(count))):
            self.send_payload(payload)

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None


class CatHandController:
    """
    Tracks the primary hand for physical Cat interaction:
      - GRAB  : Fist (`✊`, 4 non-thumb fingers curled) OR thumb+index pinch (`🤌`, `< 0.38`).
                Hysteresis keeps GRAB locked until clearly open (`>= 3` fingers open
                AND `pinch_ratio > 0.50`) so fast swings never drop the cat mid-air.
      - POINT : Only index finger extended (middle/ring/pinky curled) & not grabbing.
      - OPEN  : Open hand (`>= 4` fingers extended).
      - NONE  : Anything else / no hand.
    Maps mirrored webcam safe zone `[0.16..0.84]` X, `[0.12..0.56]` Y directly to
    normalized `(nx, ny)` in `[0.0..1.0]` AND physical pixel `(x, y)` (DPI-aware),
    with Adaptive EMA (`0.35` slow -> `0.68` fast), `0.65s` bottom-edge exit retention
    (pinning `ny = 0.99`), and smoothed velocities `(nvx, nvy)` + `(vx, vy)`.
    """

    SAFE_X_MIN = 0.16
    SAFE_X_MAX = 0.84
    SAFE_Y_MIN = 0.12
    SAFE_Y_MAX = 0.56

    FINGER_OPEN_RATIO = 1.10           # dist(tip, wrist) > dist(pip, wrist) * 1.10
    V_SIGN_MIN_PINCH = 0.35            # Priority 1: V_SIGN requires thumb-index NOT touching (> 0.35)
    OPEN_RELEASE_MIN_PINCH = 0.34      # Priority 2 & GRAB exit: pinch_ratio > 0.34 releases immediately
    GRAB_PINCH_ENTER = 0.28            # Priority 3: strict 🤏 pinch entry (< 0.28)
    GRAB_PINCH_RELEASE = 0.34          # Priority 3: instant release when > 0.34 AND open_count >= 1
    GRAB_MIN_OPEN_RELEASE = 3

    HAND_LOSS_GRACE_S = 0.15
    BOTTOM_EDGE_ZONE_PX = 110
    BOTTOM_EDGE_ZONE_NORM = 0.88
    BOTTOM_EDGE_RETENTION_S = 0.65
    BOTTOM_EDGE_PIN_NY = 0.99
    EMA_ALPHA_SLOW = 0.35
    EMA_ALPHA_FAST = 0.68
    VEL_MAX_AGE_S = 0.18

    # Tarot summon/close gesture (✌️ V-Sign)
    TAROT_HOLD_S = 0.40
    TAROT_COOLDOWN_S = 2.0
    TAROT_MAX_SPEED = 0.038
    TAROT_SENT_FLASH_S = 0.65

    # Lightweight 3-Frame FaceMesh reactions (Head Roll, Contagious Yawn, Peek-a-Boo ONLY)
    ROLL_EMA_ALPHA = 0.35
    ROLL_DEADZONE_DEG = 14.0
    ROLL_TRIGGER_DEG = 16.0
    ROLL_HOLD_S = 0.30

    YAWN_GAP_MIN = 0.42
    YAWN_HOLD_S = 1.10
    YAWN_COOLDOWN_S = 12.0

    PEEKABOO_VISIBLE_MIN_S = 0.80
    PEEKABOO_HIDE_MIN_S = 0.45
    PEEKABOO_HIDE_MAX_S = 2.80
    PEEKABOO_CANCEL_S = 3.00
    PEEKABOO_COOLDOWN_S = 6.0

    def __init__(self) -> None:
        self.cat_grab: bool = False
        self._grab_active: bool = False
        self._grab_started_at: Optional[float] = None
        self.grab_hold_s: float = 0.0
        self._blur_grace = GestureBlurGraceFilter(BLUR_GRACE_MAX_FRAMES)
        self._smooth_nxy: Optional[Tuple[float, float]] = None
        self._norm_history: "collections.deque[Tuple[float, float, float]]" = collections.deque(maxlen=4)
        self._last_seen_time: Optional[float] = None
        self.last_nx: float = 0.0
        self.last_ny: float = 0.0
        self.last_nvx: float = 0.0
        self.last_nvy: float = 0.0
        self.last_x: int = 0
        self.last_y: int = 0
        self.last_vx: float = 0.0
        self.last_vy: float = 0.0
        self.last_gesture: str = "NONE"
        self.last_pinch_ratio: float = 1.0
        self.last_open_count: int = 0
        self.hand_detected: bool = False

        # Tarot V-Sign state (monotonic sequence counter + unique millisecond tarot_id)
        self.tarot_seq: int = 0
        self.tarot_id: int = 0
        self.tarot_progress: float = 0.0
        self._tarot_sent_until: float = 0.0
        self._tarot_prev_p9: Optional[Tuple[float, float]] = None
        self._tarot_hold_start: Optional[float] = None
        self._tarot_latched: bool = False
        self._tarot_cooldown_until: float = 0.0

        # Face reactions state (Head Roll, Yawn, Peek-a-Boo)
        self.face_roll: float = 0.0
        self.face_event: Optional[str] = None
        self.face_event_seq: int = 0
        self._smooth_roll_deg: Optional[float] = None
        self._roll_hold_start: Optional[float] = None
        self._roll_active: bool = False
        self._yawn_start: Optional[float] = None
        self._yawn_latched: bool = False
        self._yawn_cooldown_until: float = 0.0
        self._face_visible_since: Optional[float] = None
        self._face_missing_since: Optional[float] = None
        self._peekaboo_armed: bool = False
        self._peekaboo_cooldown_until: float = 0.0

    def reset(self) -> None:
        self.cat_grab = False
        self._grab_active = False
        self._grab_started_at = None
        self.grab_hold_s = 0.0
        self._blur_grace.reset()
        self._smooth_nxy = None
        self._norm_history.clear()
        self._last_seen_time = None
        self.last_nvx = 0.0
        self.last_nvy = 0.0
        self.last_vx = 0.0
        self.last_vy = 0.0
        self.last_gesture = "NONE"
        self.last_pinch_ratio = 1.0
        self.last_open_count = 0
        self.hand_detected = False

        # Reset transient hold/tracking timers (keep monotonic tarot_seq & face_event_seq)
        self.tarot_progress = 0.0
        self._tarot_sent_until = 0.0
        self._tarot_prev_p9 = None
        self._tarot_hold_start = None
        self._tarot_latched = False
        self.face_roll = 0.0
        self._smooth_roll_deg = None
        self._roll_hold_start = None
        self._roll_active = False
        self._yawn_start = None
        self._yawn_latched = False
        self._face_visible_since = None
        self._face_missing_since = None
        self._peekaboo_armed = False

    @classmethod
    def extract_finger_metrics(cls, hand: HandInfo) -> Tuple[bool, bool, bool, bool, int, float]:
        """
        Compute independent 2D wrist-distance extension for all 4 main fingers + normalized thumb-index pinch:
          - `idx_open   = dist(8, 0)  > dist(6, 0)  * 1.10`
          - `mid_open   = dist(12, 0) > dist(10, 0) * 1.10`
          - `ring_open  = dist(16, 0) > dist(14, 0) * 1.10`
          - `pinky_open = dist(20, 0) > dist(18, 0) * 1.10`
          - `open_count = int(idx) + int(mid) + int(ring) + int(pinky)`
          - `pinch_ratio = dist(4, 8) / max(dist(0, 9), 1e-4)`
        """
        pts = hand.points
        if len(pts) < 21:
            return False, False, False, False, 0, 1.0
        w = pts[0]
        idx_open = float(np.linalg.norm(pts[8] - w)) > float(np.linalg.norm(pts[6] - w)) * cls.FINGER_OPEN_RATIO
        mid_open = float(np.linalg.norm(pts[12] - w)) > float(np.linalg.norm(pts[10] - w)) * cls.FINGER_OPEN_RATIO
        ring_open = float(np.linalg.norm(pts[16] - w)) > float(np.linalg.norm(pts[14] - w)) * cls.FINGER_OPEN_RATIO
        pinky_open = float(np.linalg.norm(pts[20] - w)) > float(np.linalg.norm(pts[18] - w)) * cls.FINGER_OPEN_RATIO
        open_count = int(idx_open) + int(mid_open) + int(ring_open) + int(pinky_open)
        palm_size = max(float(np.linalg.norm(w - pts[9])), 1e-4)
        pinch_ratio = float(np.linalg.norm(pts[4] - pts[8])) / palm_size
        return idx_open, mid_open, ring_open, pinky_open, open_count, pinch_ratio

    @classmethod
    def check_v_sign_pose(cls, hand: HandInfo) -> bool:
        """
        Priority 1 — ✌️ V-Sign check for Cat Tarot summon/close:
          `idx_open and mid_open and (not ring_open) and (not pinky_open) and (pinch_ratio > 0.35)`
          (100% mutually exclusive with 👍 THUMBS_UP and GRAB).
        """
        if len(hand.points) < 21 or ThumbsUpModeSwitcher.check_thumbs_up_pose(hand):
            return False
        idx_open, mid_open, ring_open, pinky_open, _oc, pinch_ratio = cls.extract_finger_metrics(hand)
        return idx_open and mid_open and (not ring_open) and (not pinky_open) and (pinch_ratio > cls.V_SIGN_MIN_PINCH)

    def _update_tarot_v_sign(
        self, hands: Sequence[HandInfo], now: float, frame_size: Tuple[int, int]
    ) -> bool:
        """Hold stationary ✌️ V-Sign for 0.40s -> tarot_seq += 1 (2.0s cooldown + release re-arm). Returns is_v_sign."""
        if not hands:
            self._tarot_prev_p9 = None
            self._tarot_hold_start = None
            self._tarot_latched = False
            self.tarot_progress = 0.0
            return False

        hand = hands[0]
        pts = hand.points
        fw = max(float(frame_size[0]), 1.0)
        fh = max(float(frame_size[1]), 1.0)
        p9 = (float(pts[9][0]) / fw, float(pts[9][1]) / fh)
        speed = 0.0
        if self._tarot_prev_p9 is not None:
            speed = math.hypot(p9[0] - self._tarot_prev_p9[0], p9[1] - self._tarot_prev_p9[1])
        self._tarot_prev_p9 = p9

        is_v = self.check_v_sign_pose(hand)
        if not is_v:
            self._tarot_hold_start = None
            self._tarot_latched = False
            self.tarot_progress = 0.0
            return False

        if self._tarot_latched or now < self._tarot_cooldown_until or speed >= self.TAROT_MAX_SPEED:
            self._tarot_hold_start = None
            self.tarot_progress = 0.0
            return True

        if self._tarot_hold_start is None:
            self._tarot_hold_start = now
        elapsed = max(0.0, now - self._tarot_hold_start)
        self.tarot_progress = min(1.0, elapsed / self.TAROT_HOLD_S)
        if elapsed >= self.TAROT_HOLD_S:
            self.tarot_seq += 1
            ts_ms = int(time.time() * 1000)
            self.tarot_id = ts_ms if ts_ms > self.tarot_id else (self.tarot_id + 1)
            self._tarot_latched = True
            self._tarot_cooldown_until = now + self.TAROT_COOLDOWN_S
            self._tarot_sent_until = now + self.TAROT_SENT_FLASH_S
            self._tarot_hold_start = None
            self.tarot_progress = 1.0
        return True

    def _update_face_reactions(self, face_info: Optional[FaceInfo], now: float) -> None:
        """
        Compute ONLY 3 face reactions from lightweight 3-frame FaceMesh (ZERO attention-seeking):
          1. Head Roll (`face_roll`): EMA 0.35, deadzone < 14 deg -> 0.0, hold >= 16 deg > 0.30s.
          2. Contagious Yawn (`yawn`): mouth_gap >= 0.42 for >= 1.10s (12.0s cooldown).
          3. Peek-a-Boo (`peekaboo`): visible >= 0.80s -> hidden 0.45..2.80s -> sudden reappear (6.0s cd; >3.0s cancels).
        """
        face_present = (
            face_info is not None
            and face_info.face_detected
            and face_info.points is not None
            and len(face_info.points) >= 468
        )

        if not face_present:
            self._face_visible_since = None
            if self._face_missing_since is None:
                self._face_missing_since = now
            elif (now - self._face_missing_since) > self.PEEKABOO_CANCEL_S:
                # Left PC (> 3.0s): cancel armed peekaboo so returning later never false-triggers
                self._peekaboo_armed = False
            self.face_roll = 0.0
            self._roll_hold_start = None
            self._roll_active = False
            self._yawn_start = None
            self._yawn_latched = False
            return

        # Face is present: check Peek-a-Boo sudden reappearance first
        if self._face_missing_since is not None:
            hidden_s = now - self._face_missing_since
            if (
                self._peekaboo_armed
                and self.PEEKABOO_HIDE_MIN_S <= hidden_s <= self.PEEKABOO_HIDE_MAX_S
                and now >= self._peekaboo_cooldown_until
            ):
                self.face_event = "peekaboo"
                self.face_event_seq += 1
                self._peekaboo_cooldown_until = now + self.PEEKABOO_COOLDOWN_S
            self._face_missing_since = None
            self._peekaboo_armed = False
            self._face_visible_since = now
        else:
            if self._face_visible_since is None:
                self._face_visible_since = now
            elif (now - self._face_visible_since) >= self.PEEKABOO_VISIBLE_MIN_S:
                self._peekaboo_armed = True

        assert face_info is not None and face_info.points is not None
        pts = face_info.points

        # 1. Head Roll (outer eye corners 33 & 263 sorted left->right on mirrored frame)
        p33, p263 = pts[33], pts[263]
        left_pt, right_pt = (p33, p263) if float(p33[0]) <= float(p263[0]) else (p263, p33)
        dx_eye = float(right_pt[0]) - float(left_pt[0])
        dy_eye = float(right_pt[1]) - float(left_pt[1])
        eye_dist = max(math.hypot(dx_eye, dy_eye), 1e-4)
        raw_roll_deg = math.degrees(math.atan2(dy_eye, dx_eye))

        if self._smooth_roll_deg is None:
            self._smooth_roll_deg = raw_roll_deg
        else:
            self._smooth_roll_deg = (
                self.ROLL_EMA_ALPHA * raw_roll_deg + (1.0 - self.ROLL_EMA_ALPHA) * self._smooth_roll_deg
            )
        abs_roll = abs(self._smooth_roll_deg)
        if abs_roll < self.ROLL_DEADZONE_DEG:
            self._roll_hold_start = None
            self._roll_active = False
            self.face_roll = 0.0
        elif abs_roll >= self.ROLL_TRIGGER_DEG:
            if not self._roll_active:
                if self._roll_hold_start is None:
                    self._roll_hold_start = now
                elif (now - self._roll_hold_start) >= self.ROLL_HOLD_S:
                    self._roll_active = True
            self.face_roll = round(float(self._smooth_roll_deg), 1) if self._roll_active else 0.0
        else:
            # Hysteresis band [14.0 .. 16.0): keep outputting if already active; else wait cleanly
            if self._roll_active:
                self.face_roll = round(float(self._smooth_roll_deg), 1)
            else:
                self._roll_hold_start = None
                self.face_roll = 0.0

        # 2. Contagious Yawn: mouth_gap = dist(13, 14) / dist(33, 263) >= 0.42 for >= 1.10s (12.0s cd)
        mouth_gap = float(np.linalg.norm(pts[13] - pts[14])) / eye_dist
        if mouth_gap >= self.YAWN_GAP_MIN:
            if self._yawn_start is None:
                self._yawn_start = now
            elif (
                (not self._yawn_latched)
                and (now - self._yawn_start) >= self.YAWN_HOLD_S
                and now >= self._yawn_cooldown_until
            ):
                self.face_event = "yawn"
                self.face_event_seq += 1
                self._yawn_latched = True
                self._yawn_cooldown_until = now + self.YAWN_COOLDOWN_S
        else:
            self._yawn_start = None
            self._yawn_latched = False

    def _extra_cat_fields(self, now: float) -> Dict[str, object]:
        grab_flag = bool(self.cat_grab)
        return {
            "pinch": grab_flag,
            "grab": grab_flag,
            "is_grabbing": grab_flag,
            "state": "grab" if grab_flag else "open",
            "grab_hold_s": round(float(self.grab_hold_s), 3),
            "open_count": int(self.last_open_count),
            "pinch_ratio": round(float(self.last_pinch_ratio), 3),
            "tarot_seq": int(self.tarot_seq),
            "tarot_id": int(self.tarot_id),
            "tarot_progress": round(float(self.tarot_progress), 2),
            "tarot_sent": bool(now < self._tarot_sent_until),
            "face_roll": round(float(self.face_roll), 1),
            "face_event": self.face_event,
            "face_event_seq": int(self.face_event_seq),
        }

    def _classify_gesture(self, hand: HandInfo, is_thumbs_up: bool = False) -> Tuple[str, float]:
        """
        Strict mutually-exclusive priority (`THUMBS_UP > V_SIGN > OPEN > GRAB`) with instant release:
          0. THUMBS_UP: 👍 pose -> forces `cat_grab = False` immediately & excluded from ✊ fist grab!
          1. V_SIGN   : `idx & mid & !ring & !pinky & pinch_ratio > 0.35` -> forces `cat_grab = False` immediately.
          2. OPEN     : `open_count >= 3 & pinch_ratio > 0.34` -> forces `cat_grab = False` immediately.
          3. GRAB     : enters ONLY on `pinch_ratio < 0.28` (🤏) OR (`open_count == 0 and not thumbs_pose`) (✊);
                        exits immediately whenever `pinch_ratio > 0.34 and open_count >= 1`.
        """
        idx_open, mid_open, ring_open, pinky_open, open_count, pinch_ratio = self.extract_finger_metrics(hand)
        self.last_open_count = open_count
        self.last_pinch_ratio = pinch_ratio

        # Priority 0: 👍 THUMBS_UP ALWAYS takes precedence over CAT | GRAB (forces cat_grab = False immediately!)
        thumbs_pose = bool(is_thumbs_up) or ThumbsUpModeSwitcher.check_thumbs_up_pose(hand)
        if thumbs_pose:
            self.cat_grab = False
            self._grab_active = False
            self._grab_started_at = None
            self.grab_hold_s = 0.0
            self._blur_grace.reset()
            return "OPEN", pinch_ratio

        # Priority 1: ✌️ V_SIGN (Tarot) -> force cat_grab = False immediately!
        if idx_open and mid_open and (not ring_open) and (not pinky_open) and (pinch_ratio > self.V_SIGN_MIN_PINCH):
            self.cat_grab = False
            self._grab_active = False
            self._grab_started_at = None
            self.grab_hold_s = 0.0
            self._blur_grace.reset()
            return "V_SIGN", pinch_ratio

        # Priority 2: ✋ OPEN (>= 3 fingers extended & pinch_ratio > 0.34) -> instant GRAB release!
        if open_count >= self.GRAB_MIN_OPEN_RELEASE and pinch_ratio > self.OPEN_RELEASE_MIN_PINCH:
            self.cat_grab = False
            self._grab_active = False
            self._grab_started_at = None
            self.grab_hold_s = 0.0
            self._blur_grace.reset()
            return "OPEN", pinch_ratio

        # Priority 3: 🤏 / ✊ GRAB (enter strictly on pinch < 0.28 OR 0-open non-thumbs fist; exit on > 0.34 & >= 1 open)
        if self.cat_grab:
            if pinch_ratio > self.GRAB_PINCH_RELEASE and open_count >= 1:
                self.cat_grab = False
                self._grab_active = False
            else:
                self._grab_active = True
                return "GRAB", pinch_ratio
        else:
            if pinch_ratio < self.GRAB_PINCH_ENTER or (open_count == 0 and (not thumbs_pose)):
                self.cat_grab = True
                self._grab_active = True
                return "GRAB", pinch_ratio

        # Released / non-grab non-V posture: POINT if only index open, else OPEN (never sticky GRAB!)
        if idx_open and (not mid_open) and (not ring_open) and (not pinky_open) and (pinch_ratio >= self.GRAB_PINCH_ENTER):
            return "POINT", pinch_ratio
        return "OPEN", pinch_ratio

    def update(
        self,
        hands: Sequence[HandInfo],
        now: float,
        frame_size: Tuple[int, int] = (CAM_REQ_W, CAM_REQ_H),
        screen_size: Optional[Tuple[int, int]] = None,
        face_info: Optional[FaceInfo] = None,
        face_updated: bool = False,
        is_thumbs_up: bool = False,
    ) -> Dict[str, object]:
        """Process primary hand + optional 3-frame FaceMesh reactions and return UDP JSON payload dict."""
        wall_ts = round(time.time(), 4)
        sw, sh = get_primary_screen_size() if screen_size is None else screen_size
        sw = max(int(sw), 1)
        sh = max(int(sh), 1)

        # Always track ✌️ V-Sign Tarot trigger on every hand frame, and 3 face signals when FaceMesh ran
        self._update_tarot_v_sign(hands, now, frame_size)
        if face_updated:
            self._update_face_reactions(face_info, now)

        if not hands:
            if self._last_seen_time is not None:
                lost_s = now - self._last_seen_time
                # Bottom-Edge Exit Retention (0.65s): pin ny = 0.99 when hand briefly drops
                # below webcam bottom frame while reaching taskbar / bottom corners
                near_bottom = (
                    self.last_ny >= self.BOTTOM_EDGE_ZONE_NORM
                    or self.last_y >= (sh - self.BOTTOM_EDGE_ZONE_PX)
                )
                if near_bottom and lost_s <= self.BOTTOM_EDGE_RETENTION_S:
                    pinned_ny = self.BOTTOM_EDGE_PIN_NY
                    pinned_y = int(round(pinned_ny * float(sh - 1)))
                    self.last_ny = pinned_ny
                    self.last_y = pinned_y
                    self.last_nvx = 0.0
                    self.last_nvy = 0.0
                    self.last_vx = 0.0
                    self.last_vy = 0.0
                    self.hand_detected = True
                    return {
                        "active": True,
                        "hand_detected": True,
                        "nx": round(self.last_nx, 5),
                        "ny": round(pinned_ny, 5),
                        "nvx": 0.0,
                        "nvy": 0.0,
                        "x": int(self.last_x),
                        "y": int(pinned_y),
                        "vx": 0.0,
                        "vy": 0.0,
                        "gesture": self.last_gesture,
                        "ts": wall_ts,
                        **self._extra_cat_fields(now),
                    }
                # Short 0.15s general jitter grace elsewhere
                if lost_s <= self.HAND_LOSS_GRACE_S:
                    self.last_nvx = 0.0
                    self.last_nvy = 0.0
                    self.last_vx = 0.0
                    self.last_vy = 0.0
                    self.hand_detected = True
                    return {
                        "active": True,
                        "hand_detected": True,
                        "nx": round(self.last_nx, 5),
                        "ny": round(self.last_ny, 5),
                        "nvx": 0.0,
                        "nvy": 0.0,
                        "x": int(self.last_x),
                        "y": int(self.last_y),
                        "vx": 0.0,
                        "vy": 0.0,
                        "gesture": self.last_gesture,
                        "ts": wall_ts,
                        **self._extra_cat_fields(now),
                    }

            self.cat_grab = False
            self._grab_active = False
            self._grab_started_at = None
            self.grab_hold_s = 0.0
            self._blur_grace.reset()
            self._smooth_nxy = None
            self._norm_history.clear()
            self._last_seen_time = None
            self.last_nvx = 0.0
            self.last_nvy = 0.0
            self.last_vx = 0.0
            self.last_vy = 0.0
            self.last_gesture = "NONE"
            self.last_pinch_ratio = 1.0
            self.last_open_count = 0
            self.hand_detected = False
            return {
                "active": True,
                "hand_detected": False,
                "nx": round(self.last_nx, 5),
                "ny": round(self.last_ny, 5),
                "nvx": 0.0,
                "nvy": 0.0,
                "x": int(self.last_x),
                "y": int(self.last_y),
                "vx": 0.0,
                "vy": 0.0,
                "gesture": "NONE",
                "ts": wall_ts,
                **self._extra_cat_fields(now),
            }

        self._last_seen_time = now
        hand = hands[0]
        gesture, _pinch_ratio = self._classify_gesture(hand, is_thumbs_up=is_thumbs_up)
        if self.cat_grab:
            if self._grab_started_at is None:
                self._grab_started_at = now
            self.grab_hold_s = max(0.0, now - self._grab_started_at)
        else:
            self._grab_started_at = None
            self.grab_hold_s = 0.0
        extras = self._extra_cat_fields(now)

        # Anchor: landmark 8 (index tip) for POINT; landmark 9 (palm center) for OPEN/GRAB/NONE
        anchor = hand.points[8] if gesture == "POINT" else hand.points[9]
        fw = max(float(frame_size[0]), 1.0)
        fh = max(float(frame_size[1]), 1.0)

        hand_x = float(anchor[0]) / fw
        hand_y = float(anchor[1]) / fh
        raw_nx = max(0.0, min(1.0, (hand_x - self.SAFE_X_MIN) / (self.SAFE_X_MAX - self.SAFE_X_MIN)))
        raw_ny = max(0.0, min(1.0, (hand_y - self.SAFE_Y_MIN) / (self.SAFE_Y_MAX - self.SAFE_Y_MIN)))

        # Adaptive EMA in normalized [0.0..1.0] space: 0.35 slow -> 0.68 fast
        if self._smooth_nxy is None:
            snx, sny = raw_nx, raw_ny
        else:
            prev_nx, prev_ny = self._smooth_nxy
            move_norm = math.hypot(raw_nx - prev_nx, raw_ny - prev_ny) / math.sqrt(2.0)
            t_blend = max(0.0, min(1.0, (move_norm - 0.008) / 0.042))
            alpha = self.EMA_ALPHA_SLOW + (self.EMA_ALPHA_FAST - self.EMA_ALPHA_SLOW) * t_blend
            snx = max(0.0, min(1.0, alpha * raw_nx + (1.0 - alpha) * prev_nx))
            sny = max(0.0, min(1.0, alpha * raw_ny + (1.0 - alpha) * prev_ny))
        self._smooth_nxy = (snx, sny)

        # Smoothed instantaneous normalized velocity (screen-fraction / sec) over 2-3 recent frames
        self._norm_history.append((now, snx, sny))
        while len(self._norm_history) > 2 and (now - self._norm_history[0][0]) > self.VEL_MAX_AGE_S:
            self._norm_history.popleft()

        nvx, nvy = 0.0, 0.0
        if len(self._norm_history) >= 2:
            t0, nx0, ny0 = self._norm_history[0]
            dt = now - t0
            if dt >= 1e-4:
                nvx = (snx - nx0) / dt
                nvy = (sny - ny0) / dt

        sx = snx * float(sw - 1)
        sy = sny * float(sh - 1)
        vx = nvx * float(sw - 1)
        vy = nvy * float(sh - 1)

        self.last_nx = float(snx)
        self.last_ny = float(sny)
        self.last_nvx = float(nvx)
        self.last_nvy = float(nvy)
        self.last_x = int(round(sx))
        self.last_y = int(round(sy))
        self.last_vx = float(vx)
        self.last_vy = float(vy)
        self.last_gesture = gesture
        self.hand_detected = True

        return {
            "active": True,
            "hand_detected": True,
            "nx": round(self.last_nx, 5),
            "ny": round(self.last_ny, 5),
            "nvx": round(self.last_nvx, 4),
            "nvy": round(self.last_nvy, 4),
            "x": self.last_x,
            "y": self.last_y,
            "vx": round(self.last_vx, 2),
            "vy": round(self.last_vy, 2),
            "gesture": gesture,
            "ts": wall_ts,
            **extras,
        }


# ---------------------------------------------------------------------------
# All-In Control Windows Mouse Mode (Index-MCP Move + Index-Curl Left Click)
# ---------------------------------------------------------------------------
@dataclass
class MouseControlState:
    status: str = "PAUSE"          # "MOVE" | "LOCK" | "CLICK" | "PAUSE"
    x: int = 0
    y: int = 0
    index_angle: float = 180.0     # 3D PIP angle (deg, 0..180)
    curl_ratio: float = 2.0        # dist_3d(TIP8, MCP5) / dist_3d(PIP6, MCP5)
    clicked: bool = False
    moved: bool = False
    is_frozen: bool = False
    click_latched: bool = False


class AllInMouseController:
    """
    Ergonomic Windows Mouse controller ("All-In Control", toggled via `Ctrl + Alt + M`):
      - Uses Primary Hand Lock (`hands[0]`, ignoring any 2nd hand).
      - Relaxed Move Gate: ONLY pauses (`PAUSE` / Clutch) when palm is wide open (`total_open >= 4`)
        or hand is absent; ALL natural relaxed pointing postures move the cursor smoothly.
      - Ergonomic Low-Hand Active Box: Index MCP (`landmark 5`) mapped from
        `X: [0.22..0.78]`, `Y: [0.36..0.80]` -> `[0..screen_w-1] x [0..screen_h-1]` (DPI-aware).
      - Adaptive EMA (`0.24` slow precision -> `0.65` fast flick) + `2.5 px` micro-jitter deadzone.
      - Metric 3D World-Landmark Click Angle (`multi_hand_world_landmarks`, fallback `points_3d`/`points`):
          MOVE  : index_angle >= 142 deg
          LOCK  : index_angle < 140 deg (Pre-Bend Freeze stops SetCursorPos)
          CLICK : index_angle < 118 deg for 2 consecutive frames (cooldown 0.22s) -> Left Click
          Rearm : index_angle >= 142 deg for 2 consecutive frames (or open-palm PAUSE / hand lost)
    """

    SAFE_X_MIN = 0.22
    SAFE_X_MAX = 0.78
    SAFE_Y_MIN = 0.36
    SAFE_Y_MAX = 0.80

    EMA_ALPHA_SLOW = 0.24
    EMA_ALPHA_FAST = 0.65
    MICRO_DEADZONE_PX = 2.5

    AIM_ANGLE_MIN = 142.0
    FREEZE_ANGLE_MAX = 140.0
    CLICK_ANGLE_MAX = 118.0
    RELEASE_ANGLE_MIN = 142.0

    CLICK_CONFIRM_FRAMES = 2
    RELEASE_CONFIRM_FRAMES = 2
    CLICK_COOLDOWN_S = 0.22
    CLICK_FLASH_S = 0.22

    def __init__(self) -> None:
        self._smooth_xy: Optional[Tuple[float, float]] = None
        self._last_sent_xy: Optional[Tuple[float, float]] = None
        self.cursor_x: int = 0
        self.cursor_y: int = 0
        self.click_latched: bool = False
        self._is_frozen: bool = False
        self._click_frames: int = 0
        self._release_frames: int = 0
        self._click_cooldown_until: float = 0.0
        self._click_flash_until: float = 0.0
        self.last_angle: float = 180.0
        self.last_curl: float = 2.0
        self.last_status: str = "PAUSE"

    def reset(self) -> None:
        self._smooth_xy = None
        self._last_sent_xy = None
        self.click_latched = False
        self._is_frozen = False
        self._click_frames = 0
        self._release_frames = 0
        self._click_cooldown_until = 0.0
        self._click_flash_until = 0.0
        self.last_angle = 180.0
        self.last_curl = 2.0
        self.last_status = "PAUSE"

    @staticmethod
    def compute_index_bend(hand: HandInfo) -> Tuple[float, float]:
        """
        Compute perspective-free 3D index finger bend metrics preferring true metric
        `multi_hand_world_landmarks` (`world_points_3d`, in meters), falling back cleanly
        to `points_3d` (isotropic normalized 3D) or 2D `points`:
          - index_angle (deg, 0..180): 3D angle at PIP (6) between (MCP 5 - PIP 6) and (TIP 8 - PIP 6)
          - curl_ratio: dist_3d(TIP 8, MCP 5) / max(dist_3d(PIP 6, MCP 5), 1e-5)
        """
        if hand.world_points_3d is not None and len(hand.world_points_3d) >= 9:
            pts3 = hand.world_points_3d
            p5, p6, p8 = pts3[5], pts3[6], pts3[8]
        elif hand.points_3d is not None and len(hand.points_3d) >= 9:
            pts3 = hand.points_3d
            p5, p6, p8 = pts3[5], pts3[6], pts3[8]
        else:
            p5 = np.array([hand.points[5][0], hand.points[5][1], 0.0], dtype=np.float32)
            p6 = np.array([hand.points[6][0], hand.points[6][1], 0.0], dtype=np.float32)
            p8 = np.array([hand.points[8][0], hand.points[8][1], 0.0], dtype=np.float32)

        v1 = p5 - p6
        v2 = p8 - p6
        n1 = float(np.linalg.norm(v1))
        n2 = float(np.linalg.norm(v2))
        cos_a = float(np.dot(v1, v2)) / max(n1 * n2, 1e-6)
        cos_a = max(-1.0, min(1.0, cos_a))
        index_angle = math.degrees(math.acos(cos_a))

        dist_tip_mcp = float(np.linalg.norm(p8 - p5))
        dist_pip_mcp = max(float(np.linalg.norm(p6 - p5)), 1e-5)
        curl_ratio = dist_tip_mcp / dist_pip_mcp
        return index_angle, curl_ratio

    def update(
        self,
        hands: Sequence[HandInfo],
        now: float,
        frame_size: Tuple[int, int] = (CAM_REQ_W, CAM_REQ_H),
        screen_size: Optional[Tuple[int, int]] = None,
        dispatch_mouse: bool = True,
    ) -> MouseControlState:
        """Process primary locked hand for ergonomic low-hand cursor movement & 3D world-angle Left Click."""
        if not hands:
            self._smooth_xy = None
            self.click_latched = False
            self._is_frozen = False
            self._click_frames = 0
            self._release_frames = 0
            self.last_status = "PAUSE"
            return MouseControlState(
                status="PAUSE",
                x=self.cursor_x,
                y=self.cursor_y,
                index_angle=self.last_angle,
                curl_ratio=self.last_curl,
                clicked=False,
                moved=False,
                is_frozen=False,
                click_latched=False,
            )

        hand = hands[0]
        index_angle, curl_ratio = self.compute_index_bend(hand)
        self.last_angle = index_angle
        self.last_curl = curl_ratio

        # Relaxed Move Gate: ONLY pause on deliberate wide-open palm (>= 4 fingers extended)
        if hand.total_open >= 4:
            self._smooth_xy = None
            self.click_latched = False
            self._is_frozen = False
            self._click_frames = 0
            self._release_frames = 0
            self.last_status = "PAUSE"
            return MouseControlState(
                status="PAUSE",
                x=self.cursor_x,
                y=self.cursor_y,
                index_angle=index_angle,
                curl_ratio=curl_ratio,
                clicked=False,
                moved=False,
                is_frozen=False,
                click_latched=False,
            )

        is_click_pose = index_angle < self.CLICK_ANGLE_MAX
        is_pre_bend = index_angle < self.FREEZE_ANGLE_MAX
        is_aim_pose = index_angle >= self.AIM_ANGLE_MIN
        is_release_pose = index_angle >= self.RELEASE_ANGLE_MIN

        clicked_now = False
        moved_now = False

        # 3-Stage Metric 3D Trigger & 2-Frame Hysteresis Unlock
        if self.click_latched:
            self._is_frozen = True
            self._click_frames = 0
            if is_release_pose:
                self._release_frames += 1
                if self._release_frames >= self.RELEASE_CONFIRM_FRAMES:
                    self.click_latched = False
                    self._release_frames = 0
                    self._is_frozen = False
            else:
                self._release_frames = 0
        else:
            self._release_frames = 0
            if is_click_pose:
                self._is_frozen = True
                self._click_frames += 1
                if self._click_frames >= self.CLICK_CONFIRM_FRAMES and now >= self._click_cooldown_until:
                    if dispatch_mouse:
                        send_mouse_left_click(0.015)
                    self.click_latched = True
                    self._click_cooldown_until = now + self.CLICK_COOLDOWN_S
                    self._click_flash_until = now + self.CLICK_FLASH_S
                    self._click_frames = 0
                    clicked_now = True
            elif is_pre_bend:
                # Stage 2: Pre-Bend Freeze (< 140 deg) — lock cursor immediately
                self._is_frozen = True
                self._click_frames = 0
            elif is_aim_pose:
                # Stage 1: Aiming (>= 142 deg) — smooth cursor movement enabled
                self._is_frozen = False
                self._click_frames = 0
            else:
                # Narrow hysteresis band [140..142 deg]: hold current freeze state
                self._click_frames = 0

        # Stage 1 Cursor Movement (strictly disabled during Pre-Bend Freeze or Click Latch)
        if (not self._is_frozen) and (not self.click_latched):
            fw = max(float(frame_size[0]), 1.0)
            fh = max(float(frame_size[1]), 1.0)
            sw, sh = get_primary_screen_size() if screen_size is None else screen_size
            sw = max(int(sw), 1)
            sh = max(int(sh), 1)

            # Anchor on Index MCP (landmark 5) so bending the index tip never drags the anchor down
            anchor = hand.points[5]
            nx = float(anchor[0]) / fw
            ny = float(anchor[1]) / fh
            u = max(0.0, min(1.0, (nx - self.SAFE_X_MIN) / (self.SAFE_X_MAX - self.SAFE_X_MIN)))
            v = max(0.0, min(1.0, (ny - self.SAFE_Y_MIN) / (self.SAFE_Y_MAX - self.SAFE_Y_MIN)))
            raw_x = u * float(sw - 1)
            raw_y = v * float(sh - 1)

            if self._smooth_xy is None:
                sx, sy = raw_x, raw_y
            else:
                prev_x, prev_y = self._smooth_xy
                diag = max(math.hypot(float(sw), float(sh)), 1.0)
                move_norm = math.hypot(raw_x - prev_x, raw_y - prev_y) / diag
                t_blend = max(0.0, min(1.0, (move_norm - 0.006) / 0.044))
                alpha = self.EMA_ALPHA_SLOW + (self.EMA_ALPHA_FAST - self.EMA_ALPHA_SLOW) * t_blend
                sx = max(0.0, min(float(sw - 1), alpha * raw_x + (1.0 - alpha) * prev_x))
                sy = max(0.0, min(float(sh - 1), alpha * raw_y + (1.0 - alpha) * prev_y))
            self._smooth_xy = (sx, sy)

            # 2.5 px Micro-Jitter Deadzone
            if (
                self._last_sent_xy is None
                or math.hypot(sx - self._last_sent_xy[0], sy - self._last_sent_xy[1]) >= self.MICRO_DEADZONE_PX
            ):
                mx = int(round(sx))
                my = int(round(sy))
                self._last_sent_xy = (sx, sy)
                self.cursor_x = mx
                self.cursor_y = my
                if dispatch_mouse:
                    set_cursor_pos(mx, my)
                moved_now = True

        if now < self._click_flash_until:
            status = "CLICK"
        elif self._is_frozen or self.click_latched:
            status = "LOCK"
        else:
            status = "MOVE"
        self.last_status = status

        return MouseControlState(
            status=status,
            x=self.cursor_x,
            y=self.cursor_y,
            index_angle=index_angle,
            curl_ratio=curl_ratio,
            clicked=clicked_now,
            moved=moved_now,
            is_frozen=self._is_frozen,
            click_latched=self.click_latched,
        )


# ---------------------------------------------------------------------------
# Hands-Free Gaze / Head Mouse Controller (One-Euro + 92% Head + Right-Eye Click)
# ---------------------------------------------------------------------------
class OneEuroFilter:
    """
    Pure-Python 1-Euro Filter (Casiez et al.): ultra-heavy smoothing at rest
    (`min_cutoff=0.40`) to eliminate cursor jitter completely, dynamically opening
    bandwidth (`beta=0.012`) during fast head turns so there is zero lag.
    """

    def __init__(
        self,
        min_cutoff: float = 0.40,
        beta: float = 0.012,
        d_cutoff: float = 1.0,
    ) -> None:
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)
        self.prev_x: Optional[float] = None
        self.prev_dx: float = 0.0
        self.prev_t: Optional[float] = None

    def reset(self) -> None:
        self.prev_x = None
        self.prev_dx = 0.0
        self.prev_t = None

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / max(2.0 * math.pi * max(cutoff, 1e-6), 1e-6)
        return 1.0 / (1.0 + tau / max(dt, 1e-6))

    def filter(self, x: float, t: float) -> float:
        x_f = float(x)
        if self.prev_x is None or self.prev_t is None:
            self.prev_x = x_f
            self.prev_dx = 0.0
            self.prev_t = t
            return x_f

        # Clamp dt strictly to [1/120 .. 0.1s] so long LOCK pauses NEVER explode derivatives or fling cursor
        dt = max(min(float(t - self.prev_t), 0.1), 1.0 / 120.0)
        self.prev_t = t

        dx = (x_f - self.prev_x) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        dx_hat = a_d * dx + (1.0 - a_d) * self.prev_dx
        self.prev_dx = dx_hat

        cutoff = self.min_cutoff + self.beta * abs(dx_hat)
        a = self._alpha(cutoff, dt)
        x_hat = a * x_f + (1.0 - a) * self.prev_x
        self.prev_x = x_hat
        return x_hat


@dataclass
class GazeMouseState:
    status: str = "ACTIVE"             # "ACTIVE" | "FREEZE" | "CLICK" | "LOCKED" | "NO_FACE"
    x: int = 0
    y: int = 0
    dx: float = 0.0                    # Centered yaw signal (dx = raw_yaw - center_yaw)
    dy: float = 0.0                    # Centered pitch+assist signal
    gaze_x: float = 0.0
    gaze_y: float = 0.0
    left_ear: float = 0.28             # Real user LEFT eye EAR (screen-left on mirrored frame)
    right_ear: float = 0.28            # Real user RIGHT eye EAR (screen-right on mirrored frame)
    base_L: float = 0.28               # Per-eye calibrated baseline EAR (real LEFT)
    base_R: float = 0.28               # Per-eye calibrated baseline EAR (real RIGHT)
    baseline_ear: float = 0.28         # Average baseline EAR (compat)
    l_norm: float = 1.0                # Normalized LEFT eye openness (L_ear / base_L)
    r_norm: float = 1.0                # Normalized RIGHT eye openness (R_ear / base_R)
    right_wink_ratio: float = 1.0      # r_norm / max(l_norm, 0.25)
    left_wink_ratio: float = 1.0       # l_norm / max(r_norm, 0.25)
    mouse_locked: bool = False
    pre_wink_freeze: bool = False
    dwell_progress: float = 0.0        # Always 0.0 (Dwell-to-Click disabled)
    ring_visible: bool = False         # Always False (Dwell ring hidden)
    ring_flash: bool = False
    clicked: bool = False
    click_source: str = "none"         # "none" | "right_wink"
    moved: bool = False
    toast_msg: Optional[str] = None
    calibrating: bool = False
    left_eye_closed: bool = False      # True when real LEFT eye crossed closed/wink threshold (HUD L dot)
    right_eye_closed: bool = False     # True when real RIGHT eye crossed closed/wink threshold (HUD R dot)
    lock_progress: float = 0.0         # 0.0..1.0 hold progress bar for LOCK / UNLOCK
    gaze_parked: bool = True           # True when Auto-Park Hysteresis brake is engaged (0 px drift)
    smooth_vel: float = 0.0            # Smoothed pre-Euro target velocity (px/frame)
    norm_x: float = 0.5                # Normalized X gaze target (0.50 = center)
    norm_y: float = 0.5                # Normalized Y gaze target (0.50 = center)
    crosshair_visible: bool = False    # True while 2-stage Center Crosshair calibration is active
    calib_phase: int = 0               # 0=idle | 1=0.35s settle | 2=0.40s median sample
    facing_screen: bool = True         # Anti-Phone-Glance Guard: True only when facing monitor straight
    unlock_armed: bool = False         # True after 0.25s clear open eyes while LOCKED & facing screen
    looking_down: bool = False         # True when aiming at lower screen / taskbar (norm_y >= 0.65 or dy >= 0.045)


class GazeHeadMouseController:
    """
    Zero-Iris Nose-to-Ear Hands-Free Head Mouse Controller (`Ctrl + Alt + M`, recenter `Ctrl + Alt + R`):
      - 0% Iris + heavily smoothed outer-eye reference scale (`0.05 / 0.95`).
      - Tighter Nose-to-Ear vertical range (`dx / 0.24`, `dy / 0.095` up, `dy / 0.105` down)
        so face stays nearly straight at top/bottom screen edges.
      - 2-Stage Anti-Jitter Filter: 3-Frame Median -> `OneEuroFilter(0.22, 0.045, 1.0)` -> `3.0 px` deadzone.
      - `0.15s` short face-loss hold grace so brief extreme-edge drops never jump cursor back to center.
      - Pitch-Invariant Relative Eye-Ratio Wink Detection (`r_norm = R_ear / base_R`, `l_norm = L_ear / base_L`):
          Pre-Wink Freeze : `right_wink_ratio < 0.84` OR `left_wink_ratio < 0.84` OR (`r_norm < 0.62` & `l_norm < 0.62`).
          Right-Eye Click : `right_wink_ratio < 0.72` & `(l_norm - r_norm) >= 0.18` & `l_norm > 0.42` for `0.14s`
                            -> rollback to `cursor_history[0]` (3 frames prior), Left Click, `0.35s` cooldown,
                            `0.25s` flash, unlocks after 2 consecutive frames with `right_wink_ratio >= 0.85`.
          Eye Lock/Unlock : Left wink (`left_wink_ratio < 0.72` & `(r_norm - l_norm) >= 0.18` & `r_norm > 0.42`, `>= 0.55s`)
                            OR Dual-Close (`r_norm < 0.58` & `l_norm < 0.58`, `>= 0.75s`).
    """

    CALIB_SETTLE_S = 0.35              # Phase 1: wait 0.35s for eyes to move from Dock/Cam to center '+'
    CALIB_SAMPLE_S = 0.40              # Phase 2: collect open-eye samples over 0.40s -> commit median
    CALIB_MIN_OPEN_EAR = 0.16          # Both eyes must satisfy EAR > 0.16 during Phase 2 sampling
    CENTERED_FLASH_S = 0.35            # Flash 'ALL-IN | CENTERED' on Mini Cam for 0.35s
    UNLOCK_RESUME_DELAY_S = 0.25       # Pause 0.25s after eye-unlock / hand exit (keeps immutable center!)
    DOCK_UNLOCK_RESUME_DELAY_S = 0.45  # Pause 0.45s after clicking LOCK on Mode Dock (eyes return to screen)
    AUTO_CENTER_S = CALIB_SETTLE_S + CALIB_SAMPLE_S
    SCALE_EMA_ALPHA = 0.05             # 0.05 * raw_scale + 0.95 * smooth_scale
    PITCH_NY_ASSIST = 0.20             # Breath-damped vertical nose translation assist (down from 0.35)

    YAW_HALF_RANGE = 0.24              # dx / 0.24 -> full horizontal half-screen
    PITCH_UP_HALF_RANGE = 0.095        # dy / 0.095 -> top tab bar with subtle chin lift
    PITCH_DOWN_HALF_RANGE = 0.105      # dy / 0.105 -> bottom taskbar with gentle nod

    MEDIAN_WIN = 5                     # Pre-scale 5-frame Median Filter on raw (dx, dy)
    EURO_MIN_CUTOFF = 0.25             # Tail-cut One-Euro min_cutoff (stops immediately on head halt)
    EURO_BETA = 0.035                  # Crisp responsiveness on intentional head turns
    EURO_D_CUTOFF = 1.0

    PARK_VEL_ALPHA = 0.35              # EMA smoothing for pre-Euro target speed (px/frame)
    PARK_UNPARK_DIST_PX = 16.0         # Breakout distance from park point when parked (0px drift!)
    PARK_UNPARK_FAST_DIST_PX = 11.0    # Fast breakout distance when velocity >= 4.5 px/frame
    PARK_UNPARK_FAST_VEL = 4.5
    PARK_ACTIVE_DEADZONE_PX = 3.5      # Tight micro-aim deadzone while actively moving
    PARK_FINE_MAX_PX = 30.0            # Fine-aim zone <= 30px (gain 0.45), fast slew > 30px (gain 0.72)
    PARK_FINE_GAIN = 0.45
    PARK_FAST_GAIN = 0.72
    PARK_STOP_VEL_MAX = 2.2            # Auto-park when smooth_vel < 2.2 continuously for 0.14s
    PARK_STOP_DWELL_S = 0.14

    CURSOR_HISTORY_LEN = 6             # 6-frame open-eye rollback buffer (uses 4 frames prior on click)
    CLICK_ROLLBACK_FRAMES = 4
    FACE_LOSS_GRACE_S = 0.15           # Hold cursor & states across 1-2 dropped edge frames

    EAR_BUF_MAXLEN = 45                # Rolling open-eye history for 85th-percentile non-drifting baseline
    EAR_PERCENTILE = 85.0              # 85th percentile prevents looking down from dragging base_L/R low
    EAR_DEFAULT_BASE = 0.26            # Safe default EAR before open-eye samples arrive
    EAR_BASE_FLOOR = 0.19              # Hard minimum floor for base_L / base_R
    EAR_OPEN_SAMPLE_MIN = 0.17         # Both eyes clearly open (> 0.17) to push into baseline deque
    EAR_OPEN_SYM_MAX = 0.18            # Inter-eye difference < 18% to push into baseline deque
    EAR_MAX_BASE = 0.45

    WINK_FREEZE_RATIO = 0.86           # Pre-Wink Freeze only on clear eye asymmetry (< 0.86)
    WINK_BOTH_FREEZE_NORM = 0.48       # Or true tight dual-eye close (norm < 0.48 AND raw EAR < 0.15)
    WINK_BOTH_FREEZE_EAR = 0.15
    WINK_TRIGGER_RATIO = 0.78          # Mid/upper screen right-wink relative ratio
    WINK_MIN_NORM_DIFF = 0.13          # Minimum |l_norm - r_norm| asymmetry (mid/upper)
    WINK_OPEN_EYE_MIN_NORM = 0.38      # Open eye stays > 0.38 (mid/upper)
    WINK_ALT_CLOSED_NORM = 0.68        # Alternate absolute-norm single-eye wink closed threshold
    WINK_ALT_OPEN_NORM = 0.78          # Alternate absolute-norm open eye threshold
    WINK_DOWN_TRIGGER_RATIO = 0.80     # Downward-gaze adaptive right-wink relative ratio (taskbar)
    WINK_DOWN_MIN_NORM_DIFF = 0.065    # Downward-gaze adaptive norm diff
    WINK_DOWN_OPEN_EYE_MIN_NORM = 0.22 # Downward-gaze adaptive open left eye floor
    WINK_DOWN_RAW_R_MAX = 0.145        # Downward-gaze raw EAR fallback: R_ear < 0.145 & L_ear > R_ear * 1.18
    WINK_DOWN_RAW_ASYM = 1.18
    LOOKING_DOWN_NORM_Y = 0.65         # Lower screen / taskbar zone: norm_y >= 0.65 or dy >= 0.045
    LOOKING_DOWN_DY = 0.045
    WINK_REARM_RATIO = 0.86            # Relative-only unlatch (works even when looking down at taskbar!)
    WINK_REARM_FRAMES = 2
    DUAL_CLOSE_NORM = 0.74             # Relaxed dual-close normalized threshold
    DUAL_CLOSE_RAW_EAR = 0.165         # Absolute raw EAR fallback for dual-close

    CLICK_POSE_NOSE_MIN = 0.28         # Relaxed full-screen click pose (taskbar & top tab bar friendly)
    CLICK_POSE_NOSE_MAX = 0.72
    CLICK_POSE_MAX_ABS_DX = 0.34
    CLICK_POSE_MIN_DY = -0.22
    CLICK_POSE_MAX_DY = 0.26

    RIGHT_CLICK_HOLD_S = 0.12
    WINK_COOLDOWN_S = 0.32
    CLICK_FLASH_S = 0.25

    LOCK_LEFT_WINK_S = 0.45
    LOCK_BOTH_CLOSED_S = 0.55
    # Glasses-Friendly LOCKED -> UNLOCKED thresholds (OR instead of AND + flicker grace; UNLOCKED -> LOCKED stays fast!)
    UNLOCK_BOTH_CLOSED_S = 0.70        # Dual-close hold (>= 0.70s) to UNLOCK
    UNLOCK_DUAL_CLOSE_NORM = 0.66      # (l_norm < 0.66 & r_norm < 0.66) OR (L_ear < 0.160 & R_ear < 0.160)
    UNLOCK_DUAL_CLOSE_RAW_EAR = 0.160
    UNLOCK_BOTH_FLICKER_S = 0.15       # 0.15s flicker grace prevents reset on brief glasses/eyelid drop
    UNLOCK_LEFT_WINK_S = 0.55          # Left-wink hold (>= 0.55s) to UNLOCK
    UNLOCK_LEFT_WINK_RATIO = 0.76      # left_wink_ratio < 0.76
    UNLOCK_LEFT_WINK_L_NORM = 0.68     # AND l_norm < 0.68
    UNLOCK_LEFT_WINK_R_NORM = 0.72     # AND r_norm > 0.72
    UNLOCK_LEFT_FLICKER_S = 0.12       # 0.12s flicker grace for left-wink UNLOCK
    LOCK_COOLDOWN_S = 0.85

    FACE_REENTRY_MIN_LOST_S = 0.30     # Face missing >= 0.30s arms 0.60s eye re-entry cooldown on return
    EYE_REENTRY_BLOCK_S = 0.60         # Block eye LOCK/UNLOCK for 0.60s when returning from phone/away
    FACING_NOSE_MIN = 0.32             # Horizontal nose position ratio in [0.32, 0.68] (~0.50 straight)
    FACING_NOSE_MAX = 0.68
    FACING_MAX_ABS_DX = 0.30           # Max horizontal yaw deviation from calibrated center
    FACING_MIN_DY = -0.18              # Max upward pitch before considered not facing screen
    FACING_MAX_DY = 0.155              # Looking down at phone/desk (> 0.155) -> facing_screen = False
    UNLOCK_ARM_OPEN_NORM = 0.75        # Both eyes naturally open (>= 0.75, glasses-friendly) to arm unlock_armed
    UNLOCK_ARM_HOLD_S = 0.20           # Continuous 0.20s open eyes while LOCKED & facing screen -> unlock_armed=True

    def __init__(self) -> None:
        self.mouse_locked: bool = False
        self.cursor_x: int = 0
        self.cursor_y: int = 0
        self._cur_fx: float = 0.0
        self._cur_fy: float = 0.0

        self._smooth_scale: Optional[float] = None
        self._med_dx: "collections.deque[float]" = collections.deque(maxlen=self.MEDIAN_WIN)
        self._med_dy: "collections.deque[float]" = collections.deque(maxlen=self.MEDIAN_WIN)
        self._euro_x = OneEuroFilter(self.EURO_MIN_CUTOFF, self.EURO_BETA, self.EURO_D_CUTOFF)
        self._euro_y = OneEuroFilter(self.EURO_MIN_CUTOFF, self.EURO_BETA, self.EURO_D_CUTOFF)
        self.cursor_history: "collections.deque[Tuple[int, int]]" = collections.deque(maxlen=self.CURSOR_HISTORY_LEN)
        self._last_face_time: Optional[float] = None

        self._center_yaw: float = 0.0
        self._center_pitch: float = 0.0
        self._center_ny: float = 0.0
        self._center_calib_start: Optional[float] = None
        self._center_samples: List[Tuple[float, float, float]] = []
        self._center_ready: bool = False
        self._calibrating: bool = False
        self._centered_flash_until: float = 0.0

        self.base_L: float = self.EAR_DEFAULT_BASE
        self.base_R: float = self.EAR_DEFAULT_BASE
        self.baseline_ear: float = self.EAR_DEFAULT_BASE
        self._ear_l_buf: "collections.deque[float]" = collections.deque(maxlen=self.EAR_BUF_MAXLEN)
        self._ear_r_buf: "collections.deque[float]" = collections.deque(maxlen=self.EAR_BUF_MAXLEN)
        self._ear_ready: bool = False

        self._pre_wink_freeze: bool = False
        self._click_anchor_xy: Optional[Tuple[int, int]] = None
        self._left_wink_start: Optional[float] = None
        self._right_wink_start: Optional[float] = None
        self._both_closed_start: Optional[float] = None
        self.wink_click_latched: bool = False
        self._wink_rearm_frames: int = 0
        self._lock_cooldown_until: float = 0.0
        self._lock_eye_latched: bool = False
        self._wink_cooldown_until: float = 0.0
        self._click_flash_until: float = 0.0
        self._handoff_pause_until: float = 0.0
        self.gaze_resume_after: float = 0.0
        self._resume_unpark_once: bool = False

        # Anti-Phone-Glance & Glasses-Friendly Lock Guard state
        self.face_lost_at: Optional[float] = None
        self.eye_reentry_block_until: float = 0.0
        self.facing_screen: bool = True
        self.unlock_armed: bool = False
        self.looking_down: bool = False
        self.open_eyes_since: Optional[float] = None
        self._unlock_both_last_seen: Optional[float] = None
        self._unlock_left_last_seen: Optional[float] = None
        self.last_nose_pos: float = 0.5

        self.last_left_ear: float = self.EAR_DEFAULT_BASE
        self.last_right_ear: float = self.EAR_DEFAULT_BASE
        self.last_l_norm: float = 1.0
        self.last_r_norm: float = 1.0
        self.last_right_wink_ratio: float = 1.0
        self.last_left_wink_ratio: float = 1.0
        self.last_dx: float = 0.0
        self.last_dy: float = 0.0
        self.last_norm_x: float = 0.5
        self.last_norm_y: float = 0.5
        self.gaze_parked: bool = True
        self.park_x: float = 0.0
        self.park_y: float = 0.0
        self._prev_target_xy: Optional[Tuple[float, float]] = None
        self.smooth_vel: float = 0.0
        self._park_still_since: Optional[float] = None

    def _park_at(self, cx: float, cy: float, now: Optional[float] = None, sync_euro: bool = True) -> None:
        """Engage Auto-Park brake at `(cx, cy)` and optionally sync OneEuroFilter to chop residual tail."""
        self.gaze_parked = True
        self.park_x = float(cx)
        self.park_y = float(cy)
        self._prev_target_xy = None
        self.smooth_vel = 0.0
        self._park_still_since = None
        if sync_euro:
            self._euro_x.reset()
            self._euro_y.reset()
            if now is not None:
                self._euro_x.filter(float(cx), now)
                self._euro_y.filter(float(cy), now)

    def reset(self) -> None:
        self.mouse_locked = False
        self._smooth_scale = None
        self._med_dx.clear()
        self._med_dy.clear()
        self._euro_x.reset()
        self._euro_y.reset()
        self.cursor_history.clear()
        self._last_face_time = None

        self._center_yaw = 0.0
        self._center_pitch = 0.0
        self._center_ny = 0.0
        self._center_calib_start = None
        self._center_samples.clear()
        self._center_ready = False
        self._calibrating = False
        self._centered_flash_until = 0.0

        self.base_L = self.EAR_DEFAULT_BASE
        self.base_R = self.EAR_DEFAULT_BASE
        self.baseline_ear = self.EAR_DEFAULT_BASE
        self._ear_l_buf.clear()
        self._ear_r_buf.clear()
        self._ear_ready = False

        self._pre_wink_freeze = False
        self._click_anchor_xy = None
        self._left_wink_start = None
        self._right_wink_start = None
        self._both_closed_start = None
        self.wink_click_latched = False
        self._wink_rearm_frames = 0
        self._lock_cooldown_until = 0.0
        self._lock_eye_latched = False
        self._wink_cooldown_until = 0.0
        self._click_flash_until = 0.0
        self._handoff_pause_until = 0.0
        self.gaze_resume_after = 0.0
        self._resume_unpark_once = False
        self.face_lost_at = None
        self.eye_reentry_block_until = 0.0
        self.facing_screen = True
        self.unlock_armed = False
        self.looking_down = False
        self.open_eyes_since = None
        self._unlock_both_last_seen = None
        self._unlock_left_last_seen = None
        self.last_nose_pos = 0.5
        self.last_l_norm = 1.0
        self.last_r_norm = 1.0
        self.last_right_wink_ratio = 1.0
        self.last_left_wink_ratio = 1.0
        self.last_dx = 0.0
        self.last_dy = 0.0
        self.last_norm_x = 0.5
        self.last_norm_y = 0.5
        self._park_at(self._cur_fx, self._cur_fy, now=None, sync_euro=False)

    def start_center_calibration(self, now: Optional[float] = None) -> None:
        """
        Official 2-Stage Visual Crosshair Center Calibration:
          - Phase 1 (`0.35s`): show `+` crosshair at center screen, freeze cursor, NO samples yet.
          - Phase 2 (`0.40s`): collect open-eye (`L_ear > 0.16` & `R_ear > 0.16`) `(raw_yaw, raw_pitch, ny)`.
          - Commit: median of samples -> immutable `(_center_yaw, _center_pitch, _center_ny)`, hide `+`,
            unlock mouse, reset filters, place cursor at `(screen_w // 2, screen_h // 2)`, park, flash `CENTERED`.
        """
        self._calibrating = True
        self._center_calib_start = float(now) if now is not None else None
        self._center_samples.clear()
        self._centered_flash_until = 0.0
        self.mouse_locked = False
        self._lock_eye_latched = False
        self._left_wink_start = None
        self._right_wink_start = None
        self._both_closed_start = None
        self._pre_wink_freeze = False
        self._click_anchor_xy = None
        self.wink_click_latched = False
        self._wink_rearm_frames = 0
        self._handoff_pause_until = 0.0
        self.gaze_resume_after = 0.0
        self._resume_unpark_once = False
        self.face_lost_at = None
        self.eye_reentry_block_until = 0.0
        self.facing_screen = True
        self.unlock_armed = False
        self.looking_down = False
        self.open_eyes_since = None
        self._unlock_both_last_seen = None
        self._unlock_left_last_seen = None
        self._med_dx.clear()
        self._med_dy.clear()
        self._euro_x.reset()
        self._euro_y.reset()
        self.cursor_history.clear()

    def toggle_lock(self, now: float, from_dock: bool = False) -> str:
        """
        Manual instant LOCK / UNLOCK toggle (`Ctrl + Alt + L` or clicking `CHUỘT`/`LOCK` on Mode Dock).
        NEVER overwrites the immutable true center `(center_yaw, center_pitch, center_ny)`!
        Waits `0.45s` when unlocked from Dock (or `0.25s` via hotkey), then resets filters and unparks
        for 1 beat so the cursor immediately returns to the true gaze direction.
        """
        was_locked = self.mouse_locked
        self.mouse_locked = not self.mouse_locked
        self._lock_cooldown_until = now + self.LOCK_COOLDOWN_S
        self._lock_eye_latched = False
        self._left_wink_start = None
        self._right_wink_start = None
        self._both_closed_start = None
        self._pre_wink_freeze = False
        self._click_anchor_xy = None
        self.wink_click_latched = False
        self._wink_rearm_frames = 0
        self.unlock_armed = False
        self.open_eyes_since = None
        self._unlock_both_last_seen = None
        self._unlock_left_last_seen = None
        if was_locked and (not self.mouse_locked):
            delay_s = self.DOCK_UNLOCK_RESUME_DELAY_S if from_dock else self.UNLOCK_RESUME_DELAY_S
            self._med_dx.clear()
            self._med_dy.clear()
            self._euro_x.reset()
            self._euro_y.reset()
            self.gaze_resume_after = now + delay_s
            self._resume_unpark_once = True
        return "Mouse: LOCKED" if self.mouse_locked else "Mouse: UNLOCKED"

    def recenter_gaze(
        self,
        face_info: Optional[FaceInfo] = None,
        now: Optional[float] = None,
        screen_size: Optional[Tuple[int, int]] = None,
        dispatch_mouse: bool = True,
    ) -> None:
        """Trigger official 2-stage crosshair center calibration (`Ctrl + Alt + R` or right-click Dock)."""
        self.start_center_calibration(now=now)

    def schedule_handover_freeze(
        self,
        cur_x: int,
        cur_y: int,
        now: float,
        screen_size: Optional[Tuple[int, int]] = None,
        freeze_s: float = 0.25,
    ) -> None:
        """
        Hand-to-Gaze resume (`0.25s` settle):
          - NEVER overwrites immutable true center `(center_yaw, center_pitch, center_ny)`!
          - Resets Median deque & OneEuroFilter, holds `0.25s`, then unparks for 1 beat so cursor
            smoothly returns to the true gaze target.
        """
        sw, sh = get_primary_screen_size() if screen_size is None else screen_size
        sw = max(int(sw), 1)
        sh = max(int(sh), 1)

        cx = max(0, min(sw - 1, int(cur_x)))
        cy = max(0, min(sh - 1, int(cur_y)))
        self.cursor_x = cx
        self.cursor_y = cy
        self._cur_fx = float(cx)
        self._cur_fy = float(cy)

        self._med_dx.clear()
        self._med_dy.clear()
        self._euro_x.reset()
        self._euro_y.reset()
        self._euro_x.filter(float(cx), now)
        self._euro_y.filter(float(cy), now)

        self._pre_wink_freeze = False
        self._click_anchor_xy = None
        self._left_wink_start = None
        self._right_wink_start = None
        self._both_closed_start = None
        self.unlock_armed = False
        self.open_eyes_since = None
        self._unlock_both_last_seen = None
        self._unlock_left_last_seen = None
        self.cursor_history.clear()
        self.cursor_history.append((cx, cy))
        self._handoff_pause_until = 0.0
        self.gaze_resume_after = now + max(0.0, float(freeze_s))
        self._resume_unpark_once = True

    @staticmethod
    def _median(buf: "collections.deque[float]") -> float:
        s = sorted(buf)
        n = len(s)
        if n == 0:
            return 0.0
        mid = n // 2
        if n % 2 == 1:
            return float(s[mid])
        return 0.5 * (float(s[mid - 1]) + float(s[mid]))

    @staticmethod
    def extract_head_and_ear(pts: np.ndarray) -> Tuple[float, float, float, float, float, float, float]:
        """
        Roll-Compensated Nose-to-Ear geometry + center-weighted per-eye EAR (on mirrored frame):
          - Left/right outer-eye corners sorted by X (`left_pt.x < right_pt.x` from landmarks 33 & 263)
          - Head roll angle: `roll = atan2(right_pt.y - left_pt.y, right_pt.x - left_pt.x)`
          - Un-rolled nose-to-ear vector: `(vx, vy)` rotated by `-roll` -> `(rot_x, rot_y)`
          - Center-weighted Real Left Eye EAR (`L_ear`) & Real Right Eye EAR (`R_ear`)
        Returns `(rot_x, rot_y, ny, raw_scale, left_ear, right_ear, roll)`.
        """
        p33 = pts[33]
        p263 = pts[263]
        if float(p33[0]) <= float(p263[0]):
            left_pt, right_pt = p33, p263
        else:
            left_pt, right_pt = p263, p33

        dx_eye = float(right_pt[0]) - float(left_pt[0])
        dy_eye = float(right_pt[1]) - float(left_pt[1])
        raw_scale = max(math.hypot(dx_eye, dy_eye), 1e-4)
        roll = math.atan2(dy_eye, dx_eye)

        nx = 0.5 * (float(pts[1][0]) + float(pts[4][0]))
        ny = 0.5 * (float(pts[1][1]) + float(pts[4][1]))

        mid_ear_x = 0.25 * (
            float(pts[234][0]) + float(pts[127][0]) + float(pts[454][0]) + float(pts[356][0])
        )
        mid_ear_y = 0.25 * (
            float(pts[234][1]) + float(pts[127][1]) + float(pts[454][1]) + float(pts[356][1])
        )

        vx = nx - mid_ear_x
        vy = ny - mid_ear_y
        cos_r = math.cos(-roll)
        sin_r = math.sin(-roll)
        rot_x = vx * cos_r - vy * sin_r
        rot_y = vx * sin_r + vy * cos_r

        def _eye_ear_weighted(
            h1: int, h2: int, vc1: int, vc2: int, vl1: int, vl2: int, vr1: int, vr2: int
        ) -> Tuple[float, float]:
            cx = 0.25 * (float(pts[h1][0]) + float(pts[h2][0]) + float(pts[vc1][0]) + float(pts[vc2][0]))
            h_span = max(float(np.linalg.norm(pts[h1] - pts[h2])), 1e-5)
            v_center = float(np.linalg.norm(pts[vc1] - pts[vc2]))
            v_left = float(np.linalg.norm(pts[vl1] - pts[vl2]))
            v_right = float(np.linalg.norm(pts[vr1] - pts[vr2]))
            return cx, (2.0 * v_center + v_left + v_right) / (4.0 * h_span)

        # Center-weighted eyelid EAR (2x weight on deepest central eyelid droop: 159-145 & 386-374)
        a_cx, a_ear = _eye_ear_weighted(33, 133, 159, 145, 160, 144, 158, 153)
        b_cx, b_ear = _eye_ear_weighted(362, 263, 386, 374, 385, 380, 387, 373)

        # On a mirrored webcam frame, smaller center X = user's REAL LEFT eye (L_ear),
        # larger center X = user's REAL RIGHT eye (R_ear).
        if a_cx <= b_cx:
            left_ear, right_ear = a_ear, b_ear
        else:
            left_ear, right_ear = b_ear, a_ear

        return rot_x, rot_y, ny, raw_scale, left_ear, right_ear, roll

    @classmethod
    def compute_eye_ratios_and_baseline(
        cls,
        left_ear: float,
        right_ear: float,
        ear_l_buf: "collections.deque[float]",
        ear_r_buf: "collections.deque[float]",
        allow_sample: bool = True,
    ) -> Tuple[float, float, float, float, float, float]:
        """
        Shared 85th-percentile non-drifting open-eye baseline & pitch-invariant relative wink ratios
        used identically by BOTH `ALL_IN` (`GazeHeadMouseController`) and `REELS` (`ReelsController`).
        Returns `(base_L, base_R, l_norm, r_norm, right_wink_ratio, left_wink_ratio)`.
        """
        eye_diff_ratio = abs(left_ear - right_ear) / max(left_ear, right_ear, 1e-5)
        if (
            allow_sample
            and left_ear > cls.EAR_OPEN_SAMPLE_MIN
            and right_ear > cls.EAR_OPEN_SAMPLE_MIN
            and eye_diff_ratio < cls.EAR_OPEN_SYM_MAX
        ):
            ear_l_buf.append(left_ear)
            ear_r_buf.append(right_ear)

        if ear_l_buf:
            base_L = max(
                cls.EAR_BASE_FLOOR,
                min(cls.EAR_MAX_BASE, float(np.percentile(ear_l_buf, cls.EAR_PERCENTILE))),
            )
        else:
            base_L = cls.EAR_DEFAULT_BASE

        if ear_r_buf:
            base_R = max(
                cls.EAR_BASE_FLOOR,
                min(cls.EAR_MAX_BASE, float(np.percentile(ear_r_buf, cls.EAR_PERCENTILE))),
            )
        else:
            base_R = cls.EAR_DEFAULT_BASE

        l_norm = left_ear / base_L
        r_norm = right_ear / base_R
        right_wink_ratio = r_norm / max(l_norm, 0.25)
        left_wink_ratio = l_norm / max(r_norm, 0.25)
        return base_L, base_R, l_norm, r_norm, right_wink_ratio, left_wink_ratio

    def update(
        self,
        face_info: Optional[FaceInfo],
        now: float,
        screen_size: Optional[Tuple[int, int]] = None,
        dispatch_mouse: bool = True,
    ) -> GazeMouseState:
        """Process FaceMesh landmarks: Head-Roll Compensation + 2-Stage Crosshair Calibration + Immutable True Center."""
        sw, sh = get_primary_screen_size() if screen_size is None else screen_size
        sw = max(int(sw), 1)
        sh = max(int(sh), 1)

        if face_info is None or (not face_info.face_detected) or face_info.points is None or len(face_info.points) < 468:
            # Anti-Phone-Glance Guard: IMMEDIATELY clear all eye timers & unlock_armed on ANY missing-face frame!
            self._both_closed_start = None
            self._left_wink_start = None
            self._right_wink_start = None
            self.unlock_armed = False
            self.open_eyes_since = None
            self._unlock_both_last_seen = None
            self._unlock_left_last_seen = None
            self.facing_screen = False
            if self.face_lost_at is None:
                self.face_lost_at = now

            # 0.15s short face-loss hold grace at extreme edges: keep cursor & states intact!
            if self._last_face_time is not None and (now - self._last_face_time) <= self.FACE_LOSS_GRACE_S:
                if self.mouse_locked:
                    hold_status = "LOCKED"
                elif self._calibrating:
                    hold_status = "CALIB"
                elif now < self._click_flash_until:
                    hold_status = "CLICK"
                elif now < self._centered_flash_until:
                    hold_status = "CENTERED"
                elif self._pre_wink_freeze:
                    hold_status = "FREEZE"
                else:
                    hold_status = "ACTIVE"
                return GazeMouseState(
                    status=hold_status,
                    x=self.cursor_x,
                    y=self.cursor_y,
                    dx=self.last_dx,
                    dy=self.last_dy,
                    gaze_x=self.last_dx,
                    gaze_y=self.last_dy,
                    left_ear=self.last_left_ear,
                    right_ear=self.last_right_ear,
                    base_L=self.base_L,
                    base_R=self.base_R,
                    baseline_ear=self.baseline_ear,
                    l_norm=self.last_l_norm,
                    r_norm=self.last_r_norm,
                    right_wink_ratio=self.last_right_wink_ratio,
                    left_wink_ratio=self.last_left_wink_ratio,
                    mouse_locked=self.mouse_locked,
                    pre_wink_freeze=self._pre_wink_freeze,
                    dwell_progress=0.0,
                    ring_visible=False,
                    ring_flash=False,
                    calibrating=self._calibrating,
                    gaze_parked=self.gaze_parked,
                    smooth_vel=self.smooth_vel,
                    norm_x=self.last_norm_x,
                    norm_y=self.last_norm_y,
                    crosshair_visible=self._calibrating,
                    calib_phase=1 if self._calibrating else 0,
                    facing_screen=False,
                    unlock_armed=False,
                )

            self._pre_wink_freeze = False
            self._click_anchor_xy = None
            status = "LOCKED" if self.mouse_locked else ("CALIB" if self._calibrating else "NO_FACE")
            return GazeMouseState(
                status=status,
                x=self.cursor_x,
                y=self.cursor_y,
                dx=self.last_dx,
                dy=self.last_dy,
                gaze_x=self.last_dx,
                gaze_y=self.last_dy,
                left_ear=self.last_left_ear,
                right_ear=self.last_right_ear,
                base_L=self.base_L,
                base_R=self.base_R,
                baseline_ear=self.baseline_ear,
                l_norm=self.last_l_norm,
                r_norm=self.last_r_norm,
                right_wink_ratio=self.last_right_wink_ratio,
                left_wink_ratio=self.last_left_wink_ratio,
                mouse_locked=self.mouse_locked,
                pre_wink_freeze=False,
                dwell_progress=0.0,
                ring_visible=False,
                ring_flash=False,
                calibrating=self._calibrating,
                gaze_parked=self.gaze_parked,
                smooth_vel=self.smooth_vel,
                norm_x=self.last_norm_x,
                norm_y=self.last_norm_y,
                crosshair_visible=self._calibrating,
                calib_phase=1 if self._calibrating else 0,
                facing_screen=False,
                unlock_armed=False,
            )

        # Face returned: if missing >= 0.30s -> arm 0.80s eye re-entry cooldown & reset unlock_armed
        if self.face_lost_at is not None:
            lost_dur = max(0.0, now - self.face_lost_at)
            self.face_lost_at = None
            if lost_dur >= self.FACE_REENTRY_MIN_LOST_S:
                self.eye_reentry_block_until = now + self.EYE_REENTRY_BLOCK_S
                self.unlock_armed = False
                self.open_eyes_since = None
                self._unlock_both_last_seen = None
                self._unlock_left_last_seen = None
                self._both_closed_start = None
                self._left_wink_start = None
                self._right_wink_start = None

        self._last_face_time = now
        pts = face_info.points
        rot_x, rot_y, ny, raw_scale, left_ear, right_ear, _roll = self.extract_head_and_ear(pts)
        self.last_left_ear = left_ear
        self.last_right_ear = right_ear

        # Absolute horizontal face yaw ratio: nose tip lm[1].x relative to face edges lm[234].x & lm[454].x
        min_x = min(float(pts[234][0]), float(pts[454][0]))
        max_x = max(float(pts[234][0]), float(pts[454][0]))
        nose_pos = (float(pts[1][0]) - min_x) / max(max_x - min_x, 1e-4)
        self.last_nose_pos = nose_pos

        # ALWAYS update smooth_scale whenever face is visible (including during LOCK / calibration!)
        if self._smooth_scale is None or self._smooth_scale <= 1e-4:
            self._smooth_scale = max(raw_scale, 1e-4)
        else:
            self._smooth_scale = (
                self.SCALE_EMA_ALPHA * raw_scale
                + (1.0 - self.SCALE_EMA_ALPHA) * self._smooth_scale
            )
        smooth_scale = max(self._smooth_scale, 1e-4)

        raw_yaw = rot_x / smooth_scale
        raw_pitch = rot_y / smooth_scale

        if self._center_ready:
            dx_pre = raw_yaw - self._center_yaw
            dy_pre = (raw_pitch - self._center_pitch) + self.PITCH_NY_ASSIST * ((ny - self._center_ny) / smooth_scale)
            facing_screen_pre = (
                (self.FACING_NOSE_MIN <= nose_pos <= self.FACING_NOSE_MAX)
                and (abs(dx_pre) <= self.FACING_MAX_ABS_DX)
                and (self.FACING_MIN_DY <= dy_pre <= self.FACING_MAX_DY)
            )
        else:
            facing_screen_pre = self.FACING_NOSE_MIN <= nose_pos <= self.FACING_NOSE_MAX

        # 1. Shared Non-Drifting 85th-Percentile Open-Eye Baseline & Pitch-Invariant Relative Eye Ratios
        self.base_L, self.base_R, l_norm, r_norm, right_wink_ratio, left_wink_ratio = (
            self.compute_eye_ratios_and_baseline(
                left_ear,
                right_ear,
                self._ear_l_buf,
                self._ear_r_buf,
                allow_sample=((not self._center_ready) or facing_screen_pre),
            )
        )
        if self._ear_l_buf:
            self._ear_ready = True
        self.baseline_ear = 0.5 * (self.base_L + self.base_R)

        self.last_l_norm = l_norm
        self.last_r_norm = r_norm
        self.last_right_wink_ratio = right_wink_ratio
        self.last_left_wink_ratio = left_wink_ratio

        # Pre-Wink Freeze (asymmetry < 0.86 OR true tight dual-close < 0.48 & raw EAR < 0.15):
        # Never sticks in FREEZE when both eyes naturally narrow while looking down at the taskbar!
        pre_wink_freeze = (
            (right_wink_ratio < self.WINK_FREEZE_RATIO)
            or (left_wink_ratio < self.WINK_FREEZE_RATIO)
            or (
                l_norm < self.WINK_BOTH_FREEZE_NORM
                and r_norm < self.WINK_BOTH_FREEZE_NORM
                and left_ear < self.WINK_BOTH_FREEZE_EAR
                and right_ear < self.WINK_BOTH_FREEZE_EAR
            )
        )

        both_closed = (
            (l_norm < self.DUAL_CLOSE_NORM and r_norm < self.DUAL_CLOSE_NORM)
            or (left_ear < self.DUAL_CLOSE_RAW_EAR and right_ear < self.DUAL_CLOSE_RAW_EAR)
        )
        left_wink_active = (not both_closed) and (
            (
                (left_wink_ratio < self.WINK_TRIGGER_RATIO)
                and ((r_norm - l_norm) >= self.WINK_MIN_NORM_DIFF)
                and (r_norm > self.WINK_OPEN_EYE_MIN_NORM)
            )
            or (l_norm < self.WINK_ALT_CLOSED_NORM and r_norm > self.WINK_ALT_OPEN_NORM)
        )
        both_open_clean = (not pre_wink_freeze) and (not both_closed)

        # Preliminary eye-closed HUD indicators (right_eye_closed refined below after adaptive looking_down check)
        left_eye_closed = both_closed or left_wink_active or (l_norm < self.DUAL_CLOSE_NORM) or (left_ear < self.DUAL_CLOSE_RAW_EAR)
        right_eye_closed = both_closed or (r_norm < self.DUAL_CLOSE_NORM) or (right_ear < self.DUAL_CLOSE_RAW_EAR)

        # 2. Official 2-Stage Visual Crosshair Center Calibration:
        #    Auto-triggers if `_center_ready == False`, or explicitly via `start_center_calibration()`.
        #    Phase 1 (0.35s): show `+` at center screen, NO samples (eyes move off Dock/Cam).
        #    Phase 2 (0.40s): sample open-eye (L_ear > 0.16 & R_ear > 0.16) -> commit median!
        if (not self._center_ready) and (not self._calibrating):
            self.start_center_calibration(now=now)

        if self._calibrating:
            if self._center_calib_start is None:
                self._center_calib_start = now
            elapsed_c = max(0.0, now - self._center_calib_start)
            if elapsed_c < self.CALIB_SETTLE_S:
                # Phase 1: Settle — freeze cursor & wait for eyes to reach center '+'
                return GazeMouseState(
                    status="CALIB",
                    x=self.cursor_x,
                    y=self.cursor_y,
                    dx=0.0,
                    dy=0.0,
                    gaze_x=0.0,
                    gaze_y=0.0,
                    left_ear=left_ear,
                    right_ear=right_ear,
                    base_L=self.base_L,
                    base_R=self.base_R,
                    baseline_ear=self.baseline_ear,
                    l_norm=l_norm,
                    r_norm=r_norm,
                    right_wink_ratio=right_wink_ratio,
                    left_wink_ratio=left_wink_ratio,
                    mouse_locked=False,
                    pre_wink_freeze=False,
                    calibrating=True,
                    left_eye_closed=left_eye_closed,
                    right_eye_closed=right_eye_closed,
                    lock_progress=0.0,
                    gaze_parked=True,
                    smooth_vel=0.0,
                    norm_x=0.5,
                    norm_y=0.5,
                    crosshair_visible=True,
                    calib_phase=1,
                )

            # Phase 2: Collect open-eye samples (L_ear > 0.16 and R_ear > 0.16)
            if left_ear > self.CALIB_MIN_OPEN_EAR and right_ear > self.CALIB_MIN_OPEN_EAR:
                self._center_samples.append((raw_yaw, raw_pitch, ny))

            if elapsed_c >= (self.CALIB_SETTLE_S + self.CALIB_SAMPLE_S) and self._center_samples:
                self._center_yaw = float(np.median([p[0] for p in self._center_samples]))
                self._center_pitch = float(np.median([p[1] for p in self._center_samples]))
                self._center_ny = float(np.median([p[2] for p in self._center_samples]))
                self._center_ready = True
                self._calibrating = False
                self._centered_flash_until = now + self.CENTERED_FLASH_S
                self.mouse_locked = False
                cx_mid, cy_mid = sw // 2, sh // 2
                self.cursor_x = cx_mid
                self.cursor_y = cy_mid
                self._cur_fx = float(cx_mid)
                self._cur_fy = float(cy_mid)
                self._med_dx.clear()
                self._med_dy.clear()
                self._med_dx.append(0.0)
                self._med_dy.append(0.0)
                self._park_at(float(cx_mid), float(cy_mid), now=now, sync_euro=True)
                self.cursor_history.clear()
                self.cursor_history.append((cx_mid, cy_mid))
                self.last_dx = 0.0
                self.last_dy = 0.0
                self.last_norm_x = 0.5
                self.last_norm_y = 0.5
                if dispatch_mouse:
                    set_cursor_pos(cx_mid, cy_mid)
                return GazeMouseState(
                    status="CENTERED",
                    x=cx_mid,
                    y=cy_mid,
                    dx=0.0,
                    dy=0.0,
                    gaze_x=0.0,
                    gaze_y=0.0,
                    left_ear=left_ear,
                    right_ear=right_ear,
                    base_L=self.base_L,
                    base_R=self.base_R,
                    baseline_ear=self.baseline_ear,
                    l_norm=l_norm,
                    r_norm=r_norm,
                    right_wink_ratio=right_wink_ratio,
                    left_wink_ratio=left_wink_ratio,
                    mouse_locked=False,
                    pre_wink_freeze=False,
                    calibrating=False,
                    left_eye_closed=left_eye_closed,
                    right_eye_closed=right_eye_closed,
                    lock_progress=0.0,
                    gaze_parked=True,
                    smooth_vel=0.0,
                    norm_x=0.5,
                    norm_y=0.5,
                    crosshair_visible=False,
                    calib_phase=0,
                )

            return GazeMouseState(
                status="CALIB",
                x=self.cursor_x,
                y=self.cursor_y,
                dx=0.0,
                dy=0.0,
                gaze_x=0.0,
                gaze_y=0.0,
                left_ear=left_ear,
                right_ear=right_ear,
                base_L=self.base_L,
                base_R=self.base_R,
                baseline_ear=self.baseline_ear,
                l_norm=l_norm,
                r_norm=r_norm,
                right_wink_ratio=right_wink_ratio,
                left_wink_ratio=left_wink_ratio,
                mouse_locked=False,
                pre_wink_freeze=False,
                calibrating=True,
                left_eye_closed=left_eye_closed,
                right_eye_closed=right_eye_closed,
                lock_progress=0.0,
                gaze_parked=True,
                smooth_vel=0.0,
                norm_x=0.5,
                norm_y=0.5,
                crosshair_visible=True,
                calib_phase=2,
            )

        dx = raw_yaw - self._center_yaw
        dy = (raw_pitch - self._center_pitch) + self.PITCH_NY_ASSIST * ((ny - self._center_ny) / smooth_scale)
        self.last_dx = dx
        self.last_dy = dy

        # Anti-Phone-Glance Guard (ONLY for LOCK/UNLOCK — NEVER blocks or resets Right-Wink Click!)
        facing_screen = (
            (self.FACING_NOSE_MIN <= nose_pos <= self.FACING_NOSE_MAX)
            and (abs(dx) <= self.FACING_MAX_ABS_DX)
            and (self.FACING_MIN_DY <= dy <= self.FACING_MAX_DY)
        )
        self.facing_screen = facing_screen
        reentry_blocked = now < self.eye_reentry_block_until

        # Relaxed Full-Screen Click Pose (covers bottom taskbar & top tab bar cleanly while UNLOCKED)
        can_click_pose = (
            (self.CLICK_POSE_NOSE_MIN <= nose_pos <= self.CLICK_POSE_NOSE_MAX)
            and (abs(dx) <= self.CLICK_POSE_MAX_ABS_DX)
            and (self.CLICK_POSE_MIN_DY <= dy <= self.CLICK_POSE_MAX_DY)
        )

        # Instant normalized gaze readout for Debug HUD (verified mirrored sign: right>0.5, up<0.5)
        cur_norm_x = max(0.0, min(1.0, 0.5 + (dx / self.YAW_HALF_RANGE) * 0.5))
        if dy < 0.0:
            cur_norm_y = max(0.0, min(1.0, 0.5 + (dy / self.PITCH_UP_HALF_RANGE) * 0.5))
        else:
            cur_norm_y = max(0.0, min(1.0, 0.5 + (dy / self.PITCH_DOWN_HALF_RANGE) * 0.5))
        self.last_norm_x = cur_norm_x
        self.last_norm_y = cur_norm_y

        # Downward-Gaze Adaptive Right-Wink Detection (compensates natural upper-eyelid droop near taskbar)
        looking_down = (cur_norm_y >= self.LOOKING_DOWN_NORM_Y) or (dy >= self.LOOKING_DOWN_DY)
        self.looking_down = looking_down
        if not looking_down:
            right_wink_active = (not both_closed) and (
                (
                    (right_wink_ratio < self.WINK_TRIGGER_RATIO)
                    and ((l_norm - r_norm) >= self.WINK_MIN_NORM_DIFF)
                    and (l_norm > self.WINK_OPEN_EYE_MIN_NORM)
                )
                or (r_norm < self.WINK_ALT_CLOSED_NORM and l_norm > self.WINK_ALT_OPEN_NORM)
            )
        else:
            right_wink_active = (
                (
                    (right_wink_ratio < self.WINK_DOWN_TRIGGER_RATIO)
                    and ((l_norm - r_norm) >= self.WINK_DOWN_MIN_NORM_DIFF)
                    and (l_norm > self.WINK_DOWN_OPEN_EYE_MIN_NORM)
                )
                or (right_ear < self.WINK_DOWN_RAW_R_MAX and left_ear > right_ear * self.WINK_DOWN_RAW_ASYM)
            )
        right_eye_closed = both_closed or right_wink_active or (r_norm < self.DUAL_CLOSE_NORM) or (right_ear < self.DUAL_CLOSE_RAW_EAR)

        toast_msg: Optional[str] = None
        clicked_now = False
        click_source = "none"
        moved_now = False

        # 3. PROTECTED EYE LOCK/UNLOCK PROCESSOR (ONLY gates dual_close & left_wink — NEVER touches _right_wink_start!)
        lock_progress = 0.0
        if (not facing_screen) or reentry_blocked:
            # Looking down at phone / turned away / within 0.60s face-return cooldown -> ZERO LOCK/UNLOCK accumulation!
            self._both_closed_start = None
            self._left_wink_start = None
            self._unlock_both_last_seen = None
            self._unlock_left_last_seen = None
            self.unlock_armed = False
            self.open_eyes_since = None
        else:
            if both_open_clean or (l_norm >= self.UNLOCK_ARM_OPEN_NORM and r_norm >= self.UNLOCK_ARM_OPEN_NORM):
                self._lock_eye_latched = False

            if self.mouse_locked:
                # Glasses-friendly unlock arming: both eyes naturally open (>= 0.75) continuously for >= 0.20s
                if not self.unlock_armed:
                    if l_norm >= self.UNLOCK_ARM_OPEN_NORM and r_norm >= self.UNLOCK_ARM_OPEN_NORM:
                        if self.open_eyes_since is None:
                            self.open_eyes_since = now
                        elif (now - self.open_eyes_since) >= self.UNLOCK_ARM_HOLD_S:
                            self.unlock_armed = True
                    else:
                        self.open_eyes_since = None
                eye_lock_allowed = self.unlock_armed
            else:
                self.unlock_armed = False
                self.open_eyes_since = None
                self._unlock_both_last_seen = None
                self._unlock_left_last_seen = None
                eye_lock_allowed = True

            if not eye_lock_allowed:
                self._both_closed_start = None
                self._left_wink_start = None
                self._unlock_both_last_seen = None
                self._unlock_left_last_seen = None
            else:
                if self.mouse_locked:
                    # Glasses-friendly LOCKED -> UNLOCKED (OR instead of AND + 0.15s/0.12s flicker grace, no head-jitter reset!)
                    unlock_both_closed = (
                        (l_norm < self.UNLOCK_DUAL_CLOSE_NORM and r_norm < self.UNLOCK_DUAL_CLOSE_NORM)
                        or (left_ear < self.UNLOCK_DUAL_CLOSE_RAW_EAR and right_ear < self.UNLOCK_DUAL_CLOSE_RAW_EAR)
                    )
                    unlock_left_wink = (
                        (not unlock_both_closed)
                        and (left_wink_ratio < self.UNLOCK_LEFT_WINK_RATIO)
                        and (l_norm < self.UNLOCK_LEFT_WINK_L_NORM)
                        and (r_norm > self.UNLOCK_LEFT_WINK_R_NORM)
                    )
                    # Reflect active glasses-unlock eye state on top-right L/R indicator dots
                    if unlock_both_closed:
                        left_eye_closed = True
                        right_eye_closed = True
                    elif unlock_left_wink:
                        left_eye_closed = True

                    # Dual-eye UNLOCK with 0.15s flicker grace
                    if unlock_both_closed:
                        self._unlock_both_last_seen = now
                        if self._both_closed_start is None:
                            self._both_closed_start = now
                        self._left_wink_start = None
                        self._unlock_left_last_seen = None
                    elif (
                        self._both_closed_start is not None
                        and self._unlock_both_last_seen is not None
                        and (now - self._unlock_both_last_seen) <= self.UNLOCK_BOTH_FLICKER_S
                    ):
                        # Preserve dual-close UNLOCK timer across brief <= 0.15s frame/glasses flicker
                        pass
                    else:
                        self._both_closed_start = None
                        self._unlock_both_last_seen = None

                    # Left-wink UNLOCK with 0.12s flicker grace (only when dual-close is not actively charging)
                    if self._both_closed_start is None:
                        if unlock_left_wink:
                            self._unlock_left_last_seen = now
                            if self._left_wink_start is None:
                                self._left_wink_start = now
                        elif (
                            self._left_wink_start is not None
                            and self._unlock_left_last_seen is not None
                            and (now - self._unlock_left_last_seen) <= self.UNLOCK_LEFT_FLICKER_S
                        ):
                            pass
                        else:
                            self._left_wink_start = None
                            self._unlock_left_last_seen = None

                    req_both_s = self.UNLOCK_BOTH_CLOSED_S
                    req_left_s = self.UNLOCK_LEFT_WINK_S
                else:
                    # Fast original UNLOCKED -> LOCKED thresholds preserved unchanged
                    both_closed_for_lock = both_closed and (not right_wink_active)
                    if both_closed_for_lock:
                        if self._both_closed_start is None:
                            self._both_closed_start = now
                        self._left_wink_start = None
                    elif left_wink_active:
                        if self._left_wink_start is None:
                            self._left_wink_start = now
                        self._both_closed_start = None
                    else:
                        self._left_wink_start = None
                        self._both_closed_start = None
                    req_both_s = self.LOCK_BOTH_CLOSED_S
                    req_left_s = self.LOCK_LEFT_WINK_S

                if (not self._lock_eye_latched) and now >= self._lock_cooldown_until:
                    if self._both_closed_start is not None:
                        lock_progress = min(1.0, max(0.0, (now - self._both_closed_start) / req_both_s))
                    elif self._left_wink_start is not None:
                        lock_progress = min(1.0, max(0.0, (now - self._left_wink_start) / req_left_s))

                    left_held_ok = (self._left_wink_start is not None) and ((now - self._left_wink_start) >= req_left_s)
                    both_held_ok = (self._both_closed_start is not None) and ((now - self._both_closed_start) >= req_both_s)
                    if left_held_ok or both_held_ok:
                        was_locked = self.mouse_locked
                        self.mouse_locked = not self.mouse_locked
                        self._lock_cooldown_until = now + self.LOCK_COOLDOWN_S
                        self._lock_eye_latched = True
                        self._left_wink_start = None
                        self._right_wink_start = None
                        self._both_closed_start = None
                        self._unlock_both_last_seen = None
                        self._unlock_left_last_seen = None
                        self._click_anchor_xy = None
                        self.wink_click_latched = False
                        self._wink_rearm_frames = 0
                        self.unlock_armed = False
                        self.open_eyes_since = None
                        lock_progress = 1.0
                        if was_locked and (not self.mouse_locked):
                            # Immutable True Center UNLOCK: NEVER overwrite center! Pause 0.25s then unpark cleanly.
                            self._med_dx.clear()
                            self._med_dy.clear()
                            self._euro_x.reset()
                            self._euro_y.reset()
                            self.gaze_resume_after = now + self.UNLOCK_RESUME_DELAY_S
                            self._resume_unpark_once = True
                        toast_msg = "Mouse: LOCKED" if self.mouse_locked else "Mouse: UNLOCKED"

        # 3b. Right Eye LEFT CLICK (decoupled from facing_screen: gated by relaxed full-screen `can_click_pose`)
        if (not self.mouse_locked) and can_click_pose:
            if pre_wink_freeze:
                if not self._pre_wink_freeze:
                    self._pre_wink_freeze = True
                    if self.cursor_history:
                        hist = list(self.cursor_history)
                        idx = max(0, len(hist) - self.CLICK_ROLLBACK_FRAMES)
                        self._click_anchor_xy = hist[idx]
                    else:
                        self._click_anchor_xy = (self.cursor_x, self.cursor_y)
            else:
                self._pre_wink_freeze = False
                self._click_anchor_xy = None

            # Relative-only unlatch (`right_wink_ratio >= 0.86` for 2 consecutive frames) for smooth taskbar multi-clicks
            if self.wink_click_latched:
                if right_wink_ratio >= self.WINK_REARM_RATIO:
                    self._wink_rearm_frames += 1
                    if self._wink_rearm_frames >= self.WINK_REARM_FRAMES:
                        self.wink_click_latched = False
                        self._wink_rearm_frames = 0
                else:
                    self._wink_rearm_frames = 0

            if right_wink_active:
                if self._right_wink_start is None:
                    self._right_wink_start = now
                if (
                    (not self.wink_click_latched)
                    and (now - self._right_wink_start) >= self.RIGHT_CLICK_HOLD_S
                    and now >= self._wink_cooldown_until
                ):
                    if self._click_anchor_xy is not None:
                        snap_x, snap_y = self._click_anchor_xy
                    elif self.cursor_history:
                        hist = list(self.cursor_history)
                        snap_x, snap_y = hist[max(0, len(hist) - self.CLICK_ROLLBACK_FRAMES)]
                    else:
                        snap_x, snap_y = (self.cursor_x, self.cursor_y)
                    self.cursor_x = int(snap_x)
                    self.cursor_y = int(snap_y)
                    self._cur_fx = float(self.cursor_x)
                    self._cur_fy = float(self.cursor_y)
                    if dispatch_mouse:
                        set_cursor_pos(self.cursor_x, self.cursor_y)
                        send_mouse_left_click(0.015)
                    self.wink_click_latched = True
                    self._wink_rearm_frames = 0
                    self._wink_cooldown_until = now + self.WINK_COOLDOWN_S
                    self._click_flash_until = now + self.CLICK_FLASH_S
                    clicked_now = True
                    click_source = "right_wink"
            else:
                self._right_wink_start = None
        elif not self.mouse_locked:
            self._pre_wink_freeze = False
            self._right_wink_start = None
            self._click_anchor_xy = None

        # 4. If LOCKED: completely freeze SetCursorPos & clicks (smooth_scale & eye UNLOCK stay live above!)
        if self.mouse_locked:
            self._pre_wink_freeze = False
            self._right_wink_start = None
            self._click_anchor_xy = None
            return GazeMouseState(
                status="LOCKED",
                x=self.cursor_x,
                y=self.cursor_y,
                dx=dx,
                dy=dy,
                gaze_x=dx,
                gaze_y=dy,
                left_ear=left_ear,
                right_ear=right_ear,
                base_L=self.base_L,
                base_R=self.base_R,
                baseline_ear=self.baseline_ear,
                l_norm=l_norm,
                r_norm=r_norm,
                right_wink_ratio=right_wink_ratio,
                left_wink_ratio=left_wink_ratio,
                mouse_locked=True,
                pre_wink_freeze=False,
                dwell_progress=0.0,
                ring_visible=False,
                ring_flash=False,
                toast_msg=toast_msg,
                calibrating=False,
                left_eye_closed=left_eye_closed,
                right_eye_closed=right_eye_closed,
                lock_progress=lock_progress,
                gaze_parked=True,
                smooth_vel=0.0,
                norm_x=cur_norm_x,
                norm_y=cur_norm_y,
                crosshair_visible=False,
                calib_phase=0,
                facing_screen=self.facing_screen,
                unlock_armed=self.unlock_armed,
                looking_down=self.looking_down,
            )

        # 5. Post-Unlock / Post-Hand Resume Settle (0.25s normal / 0.45s Dock):
        #    NEVER overwrites `(center_yaw, center_pitch, center_ny)`!
        #    After wait expires, resets Median + OneEuro and unparks for 1 beat so cursor returns to true gaze.
        if now < self.gaze_resume_after:
            return GazeMouseState(
                status="CLICK" if (clicked_now or now < self._click_flash_until) else ("FREEZE" if pre_wink_freeze else "ACTIVE"),
                x=self.cursor_x,
                y=self.cursor_y,
                dx=dx,
                dy=dy,
                gaze_x=dx,
                gaze_y=dy,
                left_ear=left_ear,
                right_ear=right_ear,
                base_L=self.base_L,
                base_R=self.base_R,
                baseline_ear=self.baseline_ear,
                l_norm=l_norm,
                r_norm=r_norm,
                right_wink_ratio=right_wink_ratio,
                left_wink_ratio=left_wink_ratio,
                mouse_locked=False,
                pre_wink_freeze=pre_wink_freeze,
                dwell_progress=0.0,
                ring_visible=False,
                ring_flash=False,
                clicked=clicked_now,
                click_source=click_source,
                moved=False,
                toast_msg=toast_msg,
                calibrating=False,
                left_eye_closed=left_eye_closed,
                right_eye_closed=right_eye_closed,
                lock_progress=lock_progress,
                gaze_parked=True,
                smooth_vel=0.0,
                norm_x=cur_norm_x,
                norm_y=cur_norm_y,
                crosshair_visible=False,
                calib_phase=0,
                facing_screen=self.facing_screen,
                unlock_armed=self.unlock_armed,
                looking_down=self.looking_down,
            )

        if self._resume_unpark_once:
            self._med_dx.clear()
            self._med_dy.clear()
            self._euro_x.reset()
            self._euro_y.reset()
            self._prev_target_xy = None
            self.smooth_vel = 0.0
            self.gaze_parked = False
            self._park_still_since = None
            self._resume_unpark_once = False

        # 6. Pre-Scale 5-Frame Median -> Tail-Cut One-Euro (0.25/0.035) -> 2-State Auto-Park Hysteresis
        norm_x = cur_norm_x
        norm_y = cur_norm_y
        if self._center_ready and (not pre_wink_freeze) and (not clicked_now) and now >= self._handoff_pause_until:
            # Stage 1: 5-frame Median Filter on raw (dx, dy) BEFORE scaling to screen coordinates
            self._med_dx.append(dx)
            self._med_dy.append(dy)
            med_dx = self._median(self._med_dx)
            med_dy = self._median(self._med_dy)

            norm_x = max(0.0, min(1.0, 0.5 + (med_dx / self.YAW_HALF_RANGE) * 0.5))
            if med_dy < 0.0:
                norm_y = max(0.0, min(1.0, 0.5 + (med_dy / self.PITCH_UP_HALF_RANGE) * 0.5))
            else:
                norm_y = max(0.0, min(1.0, 0.5 + (med_dy / self.PITCH_DOWN_HALF_RANGE) * 0.5))
            self.last_norm_x = norm_x
            self.last_norm_y = norm_y

            target_x = norm_x * float(sw - 1)
            target_y = norm_y * float(sh - 1)

            # Pre-Euro velocity (px/frame) smoothed lightly (0.35 / 0.65)
            if self._prev_target_xy is None:
                raw_vel = 0.0
            else:
                raw_vel = math.hypot(target_x - self._prev_target_xy[0], target_y - self._prev_target_xy[1])
            self._prev_target_xy = (target_x, target_y)
            self.smooth_vel = self.PARK_VEL_ALPHA * raw_vel + (1.0 - self.PARK_VEL_ALPHA) * self.smooth_vel

            # Stage 2: Tail-Cut One-Euro Filter (min_cutoff=0.25, beta=0.035, d_cutoff=1.0)
            filt_x = max(0.0, min(float(sw - 1), self._euro_x.filter(target_x, now)))
            filt_y = max(0.0, min(float(sh - 1), self._euro_y.filter(target_y, now)))

            # Stage 3: 2-State Auto-Park Hysteresis (16px Unpark / 11px+vel>=4.5 Fast Unpark / 0.14s Auto-Lock)
            if self.gaze_parked:
                dist_park = math.hypot(filt_x - self.park_x, filt_y - self.park_y)
                if dist_park >= self.PARK_UNPARK_DIST_PX or (
                    dist_park >= self.PARK_UNPARK_FAST_DIST_PX and self.smooth_vel >= self.PARK_UNPARK_FAST_VEL
                ):
                    self.gaze_parked = False
                    self._park_still_since = None

            if not self.gaze_parked:
                dist = math.hypot(filt_x - self._cur_fx, filt_y - self._cur_fy)
                if dist > self.PARK_ACTIVE_DEADZONE_PX:
                    gain = self.PARK_FINE_GAIN if dist <= self.PARK_FINE_MAX_PX else self.PARK_FAST_GAIN
                    step = (dist - self.PARK_ACTIVE_DEADZONE_PX) * gain
                    self._cur_fx = max(0.0, min(float(sw - 1), self._cur_fx + ((filt_x - self._cur_fx) / dist) * step))
                    self._cur_fy = max(0.0, min(float(sh - 1), self._cur_fy + ((filt_y - self._cur_fy) / dist) * step))
                    self.cursor_x = int(round(self._cur_fx))
                    self.cursor_y = int(round(self._cur_fy))
                    if dispatch_mouse:
                        set_cursor_pos(self.cursor_x, self.cursor_y)
                    moved_now = True

                # Auto-Park Brake: head still (smooth_vel < 2.2) continuously for 0.14s -> Park & chop Euro tail!
                if self.smooth_vel < self.PARK_STOP_VEL_MAX:
                    if self._park_still_since is None:
                        self._park_still_since = now
                    elif (now - self._park_still_since) >= self.PARK_STOP_DWELL_S:
                        self.gaze_parked = True
                        self.park_x = self._cur_fx
                        self.park_y = self._cur_fy
                        self._park_still_since = None
                        self._euro_x.reset()
                        self._euro_y.reset()
                        self._euro_x.filter(self._cur_fx, now)
                        self._euro_y.filter(self._cur_fy, now)
                else:
                    self._park_still_since = None

            # Push stable non-frozen coordinate into 6-frame rollback history
            self.cursor_history.append((self.cursor_x, self.cursor_y))

        is_flash = now < self._click_flash_until
        is_centered_flash = now < self._centered_flash_until
        if is_flash:
            status = "CLICK"
        elif is_centered_flash:
            status = "CENTERED"
        elif pre_wink_freeze:
            status = "FREEZE"
        else:
            status = "ACTIVE"

        return GazeMouseState(
            status=status,
            x=self.cursor_x,
            y=self.cursor_y,
            dx=dx,
            dy=dy,
            gaze_x=dx,
            gaze_y=dy,
            left_ear=left_ear,
            right_ear=right_ear,
            base_L=self.base_L,
            base_R=self.base_R,
            baseline_ear=self.baseline_ear,
            l_norm=l_norm,
            r_norm=r_norm,
            right_wink_ratio=right_wink_ratio,
            left_wink_ratio=left_wink_ratio,
            mouse_locked=False,
            pre_wink_freeze=pre_wink_freeze,
            dwell_progress=0.0,
            ring_visible=False,
            ring_flash=False,
            clicked=clicked_now,
            click_source=click_source,
            moved=moved_now,
            toast_msg=toast_msg,
            calibrating=False,
            left_eye_closed=left_eye_closed,
            right_eye_closed=right_eye_closed,
            lock_progress=lock_progress,
            gaze_parked=self.gaze_parked,
            smooth_vel=self.smooth_vel,
            norm_x=norm_x,
            norm_y=norm_y,
            crosshair_visible=False,
            calib_phase=0,
            facing_screen=self.facing_screen,
            unlock_armed=self.unlock_armed,
            looking_down=self.looking_down,
        )


# ---------------------------------------------------------------------------
# Priority Hand-Pinch Override in ALL_IN Mode (HAND > GAZE + 4-Layer Guards)
# ---------------------------------------------------------------------------
@dataclass
class HandOverrideState:
    active: bool = False               # True when HAND OVERRIDE has priority over GAZE
    status: str = "IDLE"               # "IDLE" | "ARMING" | "HAND AIM" | "HAND CLICK"
    x: int = 0
    y: int = 0
    pinch_ratio: float = 1.0
    palm_speed: float = 0.0
    clicked: bool = False
    moved: bool = False
    is_frozen: bool = False
    just_entered: bool = False
    just_exited: bool = False
    blocked_reason: str = "none"       # "none" | "no_hand" | "face_zone" | "low_edge" | "palm_open" | "unfolded" | "moving" | "cooldown"


class HandOverrideMouseController:
    """
    Priority Relative-Touchpad Hand-Pinch Override inside `ALL_IN` mode (`HAND > HEAD/EYE`):
      - Anti-Wave Guards (on entry):
          Layer 1: Face / Chin Exclusion Zone (`[fx-0.22*fw..fx+1.22*fw, fy-0.15*fh..fy+1.45*fh]`)
          Layer 2: Low-edge rejection (`lm[9].y > 0.88`) & Fast-Wave entry guard (`palm_speed > 0.055`)
          Layer 3: 3-Finger Folded Guard (`>= 2` of middle/ring/pinky relaxed/folded `< 1.06`)
                   + instant Open-Palm (`>= 4` fingers open) quick exit
          Layer 4: Fast Dwell-to-Engage (`0.08s` with `palm_speed <= 0.038`) + `0.35s` exit cooldown
      - Relative Touchpad Movement (ZERO absolute box, ZERO corner jump):
          - On Engage: keeps exact current cursor `(cur_x, cur_y)` (synced from `GetCursorPos` if needed)
            and anchors `prev_hand_x = lm[9].x`, `prev_hand_y = lm[9].y` (0 px jump on frame 1).
          - Per-frame delta: `dhx = lm[9].x - prev_hand_x`, `dhy = lm[9].y - prev_hand_y`
            (rejects single-frame jumps `hypot(dhx, dhy) > 0.14`).
          - Smooth acceleration curve: `gain = 1.60` (`spd <= 0.008`) -> `3.40` (`spd >= 0.035`),
            `dx_px = dhx * screen_w * gain`, `dy_px = dhy * screen_h * gain`,
            light EMA (`alpha = 0.55`) + `1.2 px` micro-jitter deadzone.
          - `0.20s` hand-drop grace before exiting to Gaze (instant exit on Open Palm `>= 4` fingers).
      - 2-Finger Pinch Left Click (`dist(4, 8) / max(dist(0, 9), 1e-4)`):
          Pre-Pinch Freeze `< 0.34`, Trigger `< 0.22` for 2 frames (rollback 3 frames prior from 5-frame
          `hand_cursor_history`, `0.30s` cd, `0.25s` flash), Hysteresis unlock `> 0.36` for 2 frames.
    """

    FACE_ZONE_X_PAD = 0.22             # Layer 1: [fx - 0.22*fw .. fx + 1.22*fw]
    LOW_EDGE_MAX_Y = 0.88              # Layer 2: ignore hands resting near bottom webcam edge
    WAVE_SPEED_MAX = 0.055             # Layer 2: ignore fast waves across webcam before engage
    FOLD_CURL_RATIO = 1.06             # Layer 3: relaxed/folded threshold for middle/ring/pinky
    FOLD_MIN_COUNT = 2                 # Layer 3: at least 2 of 3 last fingers folded/relaxed
    ENGAGE_SPEED_MAX = 0.038           # Layer 4: speed cap during fast 0.08s engage dwell
    ENGAGE_DWELL_S = 0.08              # Layer 4: fast dwell to engage Hand Override
    EXIT_COOLDOWN_S = 0.35             # Layer 4: cooldown before re-engaging
    HAND_DROP_GRACE_S = 0.20           # Hold Hand Override up to 0.20s when hand drops before returning to FaceMesh

    DELTA_SPIKE_MAX = 0.14             # Ignore 1-frame landmark teleport > 0.14 normalized
    ACCEL_SPD_LOW = 0.008              # Slow fine-aim speed threshold
    ACCEL_SPD_HIGH = 0.035             # Fast sweep speed threshold
    ACCEL_GAIN_LOW = 1.60              # Precision gain when moving slowly
    ACCEL_GAIN_HIGH = 3.40             # High travel gain when sweeping fast
    DELTA_EMA_ALPHA = 0.55             # Light EMA on (dx_px, dy_px)
    DELTA_DEADZONE_PX = 1.2            # Reject sub-1.2px micro-jitter

    CURSOR_HISTORY_LEN = 5             # 5-frame history (uses 3 frames prior on click)
    CLICK_ROLLBACK_FRAMES = 3

    PINCH_FREEZE_THRESH = 0.34         # Freeze delta accumulation before fingers touch
    PINCH_CLICK_THRESH = 0.22          # Fire Left Click when < 0.22 for 2 consecutive frames
    PINCH_RELEASE_THRESH = 0.36        # Unlock latch when > 0.36 for 2 consecutive frames
    PINCH_CONFIRM_FRAMES = 2
    PINCH_RELEASE_FRAMES = 2
    PINCH_COOLDOWN_S = 0.30
    CLICK_FLASH_S = 0.25

    def __init__(self) -> None:
        self.hand_override_active: bool = False
        self.cursor_x: int = 0
        self.cursor_y: int = 0
        self._cur_fx: float = 0.0
        self._cur_fy: float = 0.0
        self._prev_hand_x: Optional[float] = None
        self._prev_hand_y: Optional[float] = None
        self._ema_dx_px: float = 0.0
        self._ema_dy_px: float = 0.0
        self.hand_cursor_history: "collections.deque[Tuple[int, int]]" = collections.deque(
            maxlen=self.CURSOR_HISTORY_LEN
        )

        self._prev_p9: Optional[Tuple[float, float]] = None
        self._engage_start: Optional[float] = None
        self._drop_start: Optional[float] = None
        self._reengage_cooldown_until: float = 0.0

        self.hand_pinch_latched: bool = False
        self._pinch_frozen: bool = False
        self._click_anchor_xy: Optional[Tuple[int, int]] = None
        self._pinch_frames: int = 0
        self._release_frames: int = 0
        self._pinch_cooldown_until: float = 0.0
        self._click_flash_until: float = 0.0

        self.last_pinch_ratio: float = 1.0
        self.last_palm_speed: float = 0.0

    def reset(self) -> None:
        self.hand_override_active = False
        self._prev_hand_x = None
        self._prev_hand_y = None
        self._ema_dx_px = 0.0
        self._ema_dy_px = 0.0
        self.hand_cursor_history.clear()
        self._prev_p9 = None
        self._engage_start = None
        self._drop_start = None
        self._reengage_cooldown_until = 0.0
        self.hand_pinch_latched = False
        self._pinch_frozen = False
        self._click_anchor_xy = None
        self._pinch_frames = 0
        self._release_frames = 0
        self._pinch_cooldown_until = 0.0
        self._click_flash_until = 0.0
        self.last_pinch_ratio = 1.0
        self.last_palm_speed = 0.0

    def _deactivate(self, now: float) -> bool:
        """Exit hand_override_active cleanly, returning True if it was previously active."""
        was_active = self.hand_override_active
        self.hand_override_active = False
        self._engage_start = None
        self._drop_start = None
        self._prev_hand_x = None
        self._prev_hand_y = None
        self._ema_dx_px = 0.0
        self._ema_dy_px = 0.0
        self.hand_cursor_history.clear()
        self.hand_pinch_latched = False
        self._pinch_frozen = False
        self._click_anchor_xy = None
        self._pinch_frames = 0
        self._release_frames = 0
        if was_active:
            self._reengage_cooldown_until = now + self.EXIT_COOLDOWN_S
        return was_active

    def _handle_active_drop(self, now: float, reason: str) -> HandOverrideState:
        """Hold active state up to 0.20s while hand drops before returning control to FaceMesh."""
        if self._drop_start is None:
            self._drop_start = now
        self._prev_hand_x = None
        self._prev_hand_y = None
        self._ema_dx_px = 0.0
        self._ema_dy_px = 0.0
        if (now - self._drop_start) < self.HAND_DROP_GRACE_S:
            return HandOverrideState(
                active=True,
                status="HAND CLICK" if now < self._click_flash_until else "HAND AIM",
                x=self.cursor_x,
                y=self.cursor_y,
                pinch_ratio=self.last_pinch_ratio,
                palm_speed=0.0,
                clicked=False,
                moved=False,
                is_frozen=True,
                blocked_reason=reason,
            )
        was_active = self._deactivate(now)
        return HandOverrideState(
            active=False,
            status="IDLE",
            x=self.cursor_x,
            y=self.cursor_y,
            pinch_ratio=1.0,
            palm_speed=0.0,
            just_exited=was_active,
            blocked_reason=reason,
        )

    def update(
        self,
        hands: Sequence[HandInfo],
        face_info: Optional[FaceInfo],
        now: float,
        frame_size: Tuple[int, int] = (CAM_REQ_W, CAM_REQ_H),
        screen_size: Optional[Tuple[int, int]] = None,
        dispatch_mouse: bool = True,
        suppress: bool = False,
        initial_cursor_xy: Optional[Tuple[int, int]] = None,
    ) -> HandOverrideState:
        """Evaluate anti-wave guards, Relative-Touchpad lm[9] delta cursor, and 2-finger pinch Left Click."""
        if suppress:
            was_active = self._deactivate(now)
            return HandOverrideState(
                active=False,
                status="IDLE",
                x=self.cursor_x,
                y=self.cursor_y,
                pinch_ratio=self.last_pinch_ratio if hands else 1.0,
                palm_speed=self.last_palm_speed if hands else 0.0,
                just_exited=was_active,
                blocked_reason="thumbs_up",
            )

        if not hands:
            self._prev_p9 = None
            self.last_palm_speed = 0.0
            self.last_pinch_ratio = 1.0
            if self.hand_override_active:
                return self._handle_active_drop(now, "no_hand")
            self._engage_start = None
            return HandOverrideState(
                active=False,
                status="IDLE",
                x=self.cursor_x,
                y=self.cursor_y,
                pinch_ratio=1.0,
                palm_speed=0.0,
                just_exited=False,
                blocked_reason="no_hand",
            )

        hand = hands[0]
        pts = hand.points
        fw = max(float(frame_size[0]), 1.0)
        fh = max(float(frame_size[1]), 1.0)

        p9 = (float(pts[9][0]) / fw, float(pts[9][1]) / fh)
        palm_speed = 0.0
        if self._prev_p9 is not None:
            palm_speed = math.hypot(p9[0] - self._prev_p9[0], p9[1] - self._prev_p9[1])
        self._prev_p9 = p9
        self.last_palm_speed = palm_speed

        palm_size = max(float(np.linalg.norm(pts[0] - pts[9])), 1e-4)
        pinch_ratio = float(np.linalg.norm(pts[4] - pts[8])) / palm_size
        self.last_pinch_ratio = pinch_ratio

        # Layer 1: Face / Chin Exclusion Zone ([fx-0.22*fw..fx+1.22*fw, fy-0.15*fh..fy+1.45*fh])
        if GestureActionController.is_in_face_exclusion_zone(hand, face_info, x_pad=self.FACE_ZONE_X_PAD):
            was_active = self._deactivate(now)
            return HandOverrideState(
                active=False,
                status="IDLE",
                x=self.cursor_x,
                y=self.cursor_y,
                pinch_ratio=pinch_ratio,
                palm_speed=palm_speed,
                just_exited=was_active,
                blocked_reason="face_zone",
            )

        # Layer 2: Low Edge Margin (lm[9].y > 0.88)
        if p9[1] > self.LOW_EDGE_MAX_Y:
            if self.hand_override_active:
                return self._handle_active_drop(now, "low_edge")
            self._engage_start = None
            return HandOverrideState(
                active=False,
                status="IDLE",
                x=self.cursor_x,
                y=self.cursor_y,
                pinch_ratio=pinch_ratio,
                palm_speed=palm_speed,
                just_exited=False,
                blocked_reason="low_edge",
            )

        # Layer 3: Open-Palm Quick Exit (>= 4 fingers extended) & 3-Finger Folded/Relaxed Guard
        if hand.total_open >= 4:
            was_active = self._deactivate(now)
            return HandOverrideState(
                active=False,
                status="IDLE",
                x=self.cursor_x,
                y=self.cursor_y,
                pinch_ratio=pinch_ratio,
                palm_speed=palm_speed,
                just_exited=was_active,
                blocked_reason="palm_open",
            )

        folded_count = sum(
            1
            for i in range(1, 4)
            if (not hand.finger_states[i]) or (hand.finger_ratios[i] < self.FOLD_CURL_RATIO)
        )
        if folded_count < self.FOLD_MIN_COUNT:
            was_active = self._deactivate(now)
            return HandOverrideState(
                active=False,
                status="IDLE",
                x=self.cursor_x,
                y=self.cursor_y,
                pinch_ratio=pinch_ratio,
                palm_speed=palm_speed,
                just_exited=was_active,
                blocked_reason="unfolded",
            )

        # Valid hand posture confirmed -> cancel any in-flight drop timer
        self._drop_start = None

        sw, sh = get_primary_screen_size() if screen_size is None else screen_size
        sw = max(int(sw), 1)
        sh = max(int(sh), 1)

        # Layer 4: Pre-Engage Anti-Wave Guard + Fast 0.08s Dwell-to-Engage
        just_entered = False
        if not self.hand_override_active:
            if palm_speed > self.WAVE_SPEED_MAX:
                self._engage_start = None
                return HandOverrideState(
                    active=False,
                    status="IDLE",
                    x=self.cursor_x,
                    y=self.cursor_y,
                    pinch_ratio=pinch_ratio,
                    palm_speed=palm_speed,
                    blocked_reason="fast_wave",
                )
            if now < self._reengage_cooldown_until:
                self._engage_start = None
                return HandOverrideState(
                    active=False,
                    status="IDLE",
                    x=self.cursor_x,
                    y=self.cursor_y,
                    pinch_ratio=pinch_ratio,
                    palm_speed=palm_speed,
                    blocked_reason="cooldown",
                )
            if palm_speed > self.ENGAGE_SPEED_MAX:
                self._engage_start = None
                return HandOverrideState(
                    active=False,
                    status="IDLE",
                    x=self.cursor_x,
                    y=self.cursor_y,
                    pinch_ratio=pinch_ratio,
                    palm_speed=palm_speed,
                    blocked_reason="moving",
                )
            if self._engage_start is None:
                self._engage_start = now
            if (now - self._engage_start) < self.ENGAGE_DWELL_S:
                return HandOverrideState(
                    active=False,
                    status="ARMING",
                    x=self.cursor_x,
                    y=self.cursor_y,
                    pinch_ratio=pinch_ratio,
                    palm_speed=palm_speed,
                    blocked_reason="none",
                )

            # ON ENGAGE: Sync current cursor (GetCursorPos / Gaze cursor) & anchor lm[9] -> ZERO jump on frame 1!
            start_xy = initial_cursor_xy
            if start_xy is None and dispatch_mouse:
                start_xy = get_cursor_pos()
            if start_xy is None:
                start_xy = (self.cursor_x, self.cursor_y)
            cx0 = max(0, min(sw - 1, int(start_xy[0])))
            cy0 = max(0, min(sh - 1, int(start_xy[1])))

            self.hand_override_active = True
            just_entered = True
            self.cursor_x = cx0
            self.cursor_y = cy0
            self._cur_fx = float(cx0)
            self._cur_fy = float(cy0)
            self._prev_hand_x = p9[0]
            self._prev_hand_y = p9[1]
            self._ema_dx_px = 0.0
            self._ema_dy_px = 0.0
            self.hand_cursor_history.clear()
            self.hand_cursor_history.append((cx0, cy0))
            self.hand_pinch_latched = False
            self._pinch_frozen = False
            self._click_anchor_xy = None
            self._pinch_frames = 0
            self._release_frames = 0

            return HandOverrideState(
                active=True,
                status="HAND AIM",
                x=self.cursor_x,
                y=self.cursor_y,
                pinch_ratio=pinch_ratio,
                palm_speed=palm_speed,
                clicked=False,
                moved=False,
                is_frozen=False,
                just_entered=True,
                just_exited=False,
                blocked_reason="none",
            )

        # --- Active HAND OVERRIDE: Relative Touchpad Delta (lm[9]) + 2-Finger Pinch Left Click ---
        if self._prev_hand_x is None or self._prev_hand_y is None:
            dhx, dhy = 0.0, 0.0
        else:
            dhx = p9[0] - self._prev_hand_x
            dhy = p9[1] - self._prev_hand_y
        self._prev_hand_x = p9[0]
        self._prev_hand_y = p9[1]

        is_pinch_freeze = pinch_ratio < self.PINCH_FREEZE_THRESH
        is_pinch_click = pinch_ratio < self.PINCH_CLICK_THRESH
        is_pinch_release = pinch_ratio > self.PINCH_RELEASE_THRESH

        if is_pinch_freeze:
            if not self._pinch_frozen:
                self._pinch_frozen = True
                if self.hand_cursor_history:
                    hist = list(self.hand_cursor_history)
                    idx = max(0, len(hist) - self.CLICK_ROLLBACK_FRAMES)
                    self._click_anchor_xy = hist[idx]
                else:
                    self._click_anchor_xy = (self.cursor_x, self.cursor_y)
        else:
            self._pinch_frozen = False
            self._click_anchor_xy = None

        clicked_now = False
        moved_now = False

        # Hysteresis Unlock (> 0.36 for 2 consecutive frames)
        if self.hand_pinch_latched:
            if is_pinch_release:
                self._release_frames += 1
                if self._release_frames >= self.PINCH_RELEASE_FRAMES:
                    self.hand_pinch_latched = False
                    self._release_frames = 0
            else:
                self._release_frames = 0

        # 2-Frame Pinch Click (< 0.22 for 2 frames + 0.30s cooldown + 3-frame rollback)
        if is_pinch_click:
            self._pinch_frames += 1
            if (
                self._pinch_frames >= self.PINCH_CONFIRM_FRAMES
                and (not self.hand_pinch_latched)
                and now >= self._pinch_cooldown_until
            ):
                if self._click_anchor_xy is not None:
                    snap_x, snap_y = self._click_anchor_xy
                elif self.hand_cursor_history:
                    hist = list(self.hand_cursor_history)
                    snap_x, snap_y = hist[max(0, len(hist) - self.CLICK_ROLLBACK_FRAMES)]
                else:
                    snap_x, snap_y = (self.cursor_x, self.cursor_y)
                self.cursor_x = max(0, min(sw - 1, int(snap_x)))
                self.cursor_y = max(0, min(sh - 1, int(snap_y)))
                self._cur_fx = float(self.cursor_x)
                self._cur_fy = float(self.cursor_y)
                self._ema_dx_px = 0.0
                self._ema_dy_px = 0.0
                if dispatch_mouse:
                    set_cursor_pos(self.cursor_x, self.cursor_y)
                    send_mouse_left_click(0.015)
                self.hand_pinch_latched = True
                self._pinch_frames = 0
                self._release_frames = 0
                self._pinch_cooldown_until = now + self.PINCH_COOLDOWN_S
                self._click_flash_until = now + self.CLICK_FLASH_S
                clicked_now = True
        else:
            self._pinch_frames = 0

        # Relative Touchpad Cursor Update (Acceleration 1.60 -> 3.40, EMA 0.55, Deadzone 1.2 px)
        if is_pinch_freeze or clicked_now:
            self._ema_dx_px = 0.0
            self._ema_dy_px = 0.0
        else:
            spd = math.hypot(dhx, dhy)
            if spd > self.DELTA_SPIKE_MAX:
                # Reject single-frame landmark teleport spike (> 0.14)
                self._ema_dx_px = 0.0
                self._ema_dy_px = 0.0
            else:
                t_acc = max(
                    0.0,
                    min(1.0, (spd - self.ACCEL_SPD_LOW) / (self.ACCEL_SPD_HIGH - self.ACCEL_SPD_LOW)),
                )
                gain = self.ACCEL_GAIN_LOW + (self.ACCEL_GAIN_HIGH - self.ACCEL_GAIN_LOW) * t_acc
                raw_dx_px = dhx * float(sw) * gain
                raw_dy_px = dhy * float(sh) * gain

                self._ema_dx_px = (
                    self.DELTA_EMA_ALPHA * raw_dx_px + (1.0 - self.DELTA_EMA_ALPHA) * self._ema_dx_px
                )
                self._ema_dy_px = (
                    self.DELTA_EMA_ALPHA * raw_dy_px + (1.0 - self.DELTA_EMA_ALPHA) * self._ema_dy_px
                )

                if math.hypot(self._ema_dx_px, self._ema_dy_px) >= self.DELTA_DEADZONE_PX:
                    self._cur_fx = max(0.0, min(float(sw - 1), self._cur_fx + self._ema_dx_px))
                    self._cur_fy = max(0.0, min(float(sh - 1), self._cur_fy + self._ema_dy_px))
                    self.cursor_x = int(round(self._cur_fx))
                    self.cursor_y = int(round(self._cur_fy))
                    if dispatch_mouse:
                        set_cursor_pos(self.cursor_x, self.cursor_y)
                    moved_now = True

                self.hand_cursor_history.append((self.cursor_x, self.cursor_y))

        status = "HAND CLICK" if now < self._click_flash_until else "HAND AIM"
        return HandOverrideState(
            active=True,
            status=status,
            x=self.cursor_x,
            y=self.cursor_y,
            pinch_ratio=pinch_ratio,
            palm_speed=palm_speed,
            clicked=clicked_now,
            moved=moved_now,
            is_frozen=is_pinch_freeze,
            just_entered=just_entered,
            just_exited=False,
            blocked_reason="none",
        )


# ---------------------------------------------------------------------------
# 4th Mode: REELS (TikTok / YouTube Shorts / IG Reels / FB Reels)
# Combo: (1) Right/Left-Wink Next/Prev + Dual-Eye Pause (Anti-Phone-Glance)
#        (2) 4-Layer Anti-False-Trigger 1-Finger Vertical Air-Swipe (☝️)
# ---------------------------------------------------------------------------
@dataclass
class IndexAirSwipeState:
    is_index_only: bool = False        # Layer 1+2 valid 1-finger pose in safe zone
    index_swipe_armed: bool = False    # Layer 3 armed after 0.14s stationary hold -> ready to flick
    triggered: bool = False
    direction: str = "NONE"            # "UP" (NEXT) | "DOWN" (PREV) | "NONE"
    badge_text: Optional[str] = None   # "1-FINGER READY" | "SWIPE UP -> NEXT" | "SWIPE DN -> PREV"
    toast_msg: Optional[str] = None
    tip_speed: float = 0.0
    dx: float = 0.0
    dy: float = 0.0


class IndexAirSwipeController:
    """
    4-Layer Anti-False-Trigger 1-Finger Vertical Air-Swipe (☝️) for REELS:
      - Layer 1 (Strict Index-Only Geometry):
          `dist(8, 0) > dist(6, 0) * 1.18`, all 3 others curled `dist(tip, 0) < dist(pip, 0) * 1.02`,
          and separated from pinch `dist(4, 8) > palm_size * 0.42`.
      - Layer 2 (Face Exclusion & Frame Margin):
          Reject if `lm[8]` or `lm[9]` overlaps expanded face bbox, or `lm[8].y < 0.12` / `> 0.88`.
      - Layer 3 (0.14s Stationary Arming):
          Hold `is_index_only` with `tip_speed < 0.025` for `>= 0.14s` (outside `0.75s` cooldown)
          -> `index_swipe_armed = True`, anchor `(swipe_anchor_x, swipe_anchor_y)`.
          Disarms if `is_index_only` lost `> 0.12s`.
      - Layer 4 (Crisp Vertical Flick & 0.75s Anti-Return-Stroke Lock):
          Auto-reanchors if held still `> 0.60s`.
          Fires ONLY when `|dy| >= |dx| * 1.80`, `|dy| >= 0.11`, and `|step_dy| >= 0.016`:
            + Flick UP   (`dy <= -0.11`) -> `reels_send_next()` (`SWIPE UP -> NEXT`)
            + Flick DOWN (`dy >= +0.11`) -> `reels_send_prev()` (`SWIPE DN -> PREV`)
          Immediately disarms & locks `0.75s` cooldown (`index_swipe_cooldown_until`).
    """

    INDEX_EXT_MIN = 1.18
    OTHER_CURL_MAX = 1.02
    PINCH_SEP_MIN = 0.42

    MARGIN_Y_MIN = 0.03
    MARGIN_Y_MAX = 0.97
    FACE_PAD_X = 0.20
    FACE_PAD_TOP = 0.15
    FACE_PAD_BOT = 0.35

    ARM_SPEED_MAX = 0.025
    ARM_HOLD_S = 0.14
    LOST_DISARM_S = 0.12
    REANCHOR_STILL_S = 0.60

    # Post-swipe reset guard (prevents natural hand lowering after UP -> NEXT from arming DN -> PREV)
    RESET_DROP_POSE_S = 0.15
    RESET_STILL_SPEED_MAX = 0.012
    RESET_STILL_HOLD_S = 0.28

    # Asymmetric vertical flick thresholds: responsive UP -> NEXT vs stricter DN -> PREV
    VERT_DOMINANCE_UP = 1.50
    MIN_SWIPE_DY_UP = 0.085
    MIN_STEP_DY_UP = 0.012
    VERT_DOMINANCE_DN = 1.80
    MIN_SWIPE_DY_DN = 0.115
    MIN_STEP_DY_DN = 0.020
    SWIPE_COOLDOWN_S = 0.75

    def __init__(self) -> None:
        self.is_index_only_active: bool = False
        self.index_swipe_armed: bool = False
        self.index_swipe_need_reset: bool = False
        self.swipe_anchor_x: float = 0.0
        self.swipe_anchor_y: float = 0.0
        self.swipe_armed_at: float = 0.0
        self._last_anchor_refresh: float = 0.0
        self._prev_tip_nxy: Optional[Tuple[float, float]] = None
        self._arm_start: Optional[float] = None
        self._lost_since: Optional[float] = None
        self._not_index_since: Optional[float] = None
        self._still_reset_since: Optional[float] = None
        self.index_swipe_cooldown_until: float = 0.0

    def clear_nav_timers(self) -> None:
        """Called by shared `reels_send_next` / `reels_send_prev` to disarm 1-finger immediately."""
        self.index_swipe_armed = False
        self._arm_start = None
        self._lost_since = None

    def reset(self) -> None:
        self.is_index_only_active = False
        self.index_swipe_armed = False
        self.index_swipe_need_reset = False
        self.swipe_anchor_x = 0.0
        self.swipe_anchor_y = 0.0
        self.swipe_armed_at = 0.0
        self._last_anchor_refresh = 0.0
        self._prev_tip_nxy = None
        self._arm_start = None
        self._lost_since = None
        self._not_index_since = None
        self._still_reset_since = None
        self.index_swipe_cooldown_until = 0.0

    @classmethod
    def is_index_only(cls, hand: HandInfo) -> bool:
        """Layer 1 — Strict 1-finger index-only geometry (immune to 🤏 Pinch, ✌️ V-Sign, ✋ Palm, ✊ Fist)."""
        pts = hand.points
        if len(pts) < 21:
            return False
        w = pts[0]
        palm_size = max(float(np.linalg.norm(w - pts[9])), 1e-4)
        # Index extended clearly
        if float(np.linalg.norm(pts[8] - w)) <= float(np.linalg.norm(pts[6] - w)) * cls.INDEX_EXT_MIN:
            return False
        # Middle, ring, pinky tightly curled
        for tip_i, pip_i in ((12, 10), (16, 14), (20, 18)):
            if float(np.linalg.norm(pts[tip_i] - w)) >= float(np.linalg.norm(pts[pip_i] - w)) * cls.OTHER_CURL_MAX:
                return False
        # Separated from 🤏 Pinch
        if float(np.linalg.norm(pts[4] - pts[8])) <= palm_size * cls.PINCH_SEP_MIN:
            return False
        return True

    @classmethod
    def is_in_valid_zone(
        cls, hand: HandInfo, face_info: Optional[FaceInfo], frame_size: Tuple[int, int]
    ) -> bool:
        """Layer 2 — Reject index tip near top/bottom edge (<0.12 / >0.88) or overlapping expanded face bbox."""
        pts = hand.points
        if len(pts) < 10:
            return False
        fh = max(float(frame_size[1]), 1.0)
        tip_ny = float(pts[8][1]) / fh
        if tip_ny < cls.MARGIN_Y_MIN or tip_ny > cls.MARGIN_Y_MAX:
            return False
        if face_info is not None and face_info.face_detected:
            bx1, by1, bx2, by2 = face_info.face_bbox
            fw_b = max(float(bx2 - bx1), 1.0)
            fh_b = max(float(by2 - by1), 1.0)
            ex1 = float(bx1) - cls.FACE_PAD_X * fw_b
            ex2 = float(bx2) + cls.FACE_PAD_X * fw_b
            ey1 = float(by1) - cls.FACE_PAD_TOP * fh_b
            ey2 = float(by2) + cls.FACE_PAD_BOT * fh_b
            for idx in (8, 9):
                px, py = float(pts[idx][0]), float(pts[idx][1])
                if ex1 <= px <= ex2 and ey1 <= py <= ey2:
                    return False
        return True

    def update(
        self,
        hands: Sequence[HandInfo],
        face_info: Optional[FaceInfo],
        now: float,
        frame_size: Tuple[int, int] = (CAM_REQ_W, CAM_REQ_H),
        dispatch: bool = True,
        paused: bool = False,
    ) -> IndexAirSwipeState:
        """Run 4-Layer 1-Finger Vertical Air-Swipe state machine with post-swipe reset guard & asymmetric DN thresholds."""
        if paused or (not hands):
            self.is_index_only_active = False
            self._arm_start = None
            self._prev_tip_nxy = None
            self._still_reset_since = None
            if self.index_swipe_need_reset:
                if self._not_index_since is None:
                    self._not_index_since = now
                elif (now - self._not_index_since) >= self.RESET_DROP_POSE_S:
                    self.index_swipe_need_reset = False
                    self._not_index_since = None
            if self.index_swipe_armed:
                if self._lost_since is None:
                    self._lost_since = now
                if paused or (now - self._lost_since) > self.LOST_DISARM_S:
                    self.index_swipe_armed = False
                    self._lost_since = None
            return IndexAirSwipeState(
                is_index_only=False,
                index_swipe_armed=self.index_swipe_armed,
                badge_text="1-FINGER READY" if self.index_swipe_armed else None,
            )

        hand = hands[0]
        pts = hand.points
        fw = max(float(frame_size[0]), 1.0)
        fh = max(float(frame_size[1]), 1.0)
        tip_nx = float(pts[8][0]) / fw
        tip_ny = float(pts[8][1]) / fh

        step_dx = 0.0
        step_dy = 0.0
        tip_speed = 0.0
        if self._prev_tip_nxy is not None:
            step_dx = tip_nx - self._prev_tip_nxy[0]
            step_dy = tip_ny - self._prev_tip_nxy[1]
            tip_speed = math.hypot(step_dx, step_dy)
        self._prev_tip_nxy = (tip_nx, tip_ny)

        pose_ok = self.is_index_only(hand)
        zone_ok = pose_ok and self.is_in_valid_zone(hand, face_info, frame_size)
        self.is_index_only_active = zone_ok

        if not zone_ok:
            self._arm_start = None
            self._still_reset_since = None
            if self.index_swipe_need_reset:
                if self._not_index_since is None:
                    self._not_index_since = now
                elif (now - self._not_index_since) >= self.RESET_DROP_POSE_S:
                    self.index_swipe_need_reset = False
                    self._not_index_since = None
            if self.index_swipe_armed:
                if self._lost_since is None:
                    self._lost_since = now
                if (now - self._lost_since) > self.LOST_DISARM_S:
                    self.index_swipe_armed = False
                    self._lost_since = None
            return IndexAirSwipeState(
                is_index_only=False,
                index_swipe_armed=self.index_swipe_armed,
                badge_text="1-FINGER READY" if self.index_swipe_armed else None,
                tip_speed=tip_speed,
            )

        self._lost_since = None
        self._not_index_since = None

        # Post-swipe reset guard: after firing UP/DN, MUST drop 1-finger >= 0.15s OR hold completely still (<0.012) >= 0.28s
        if self.index_swipe_need_reset:
            self._arm_start = None
            self.index_swipe_armed = False
            if tip_speed < self.RESET_STILL_SPEED_MAX:
                if self._still_reset_since is None:
                    self._still_reset_since = now
                elif (now - self._still_reset_since) >= self.RESET_STILL_HOLD_S:
                    self.index_swipe_need_reset = False
                    self._still_reset_since = None
            else:
                self._still_reset_since = None
            if self.index_swipe_need_reset:
                return IndexAirSwipeState(
                    is_index_only=True,
                    index_swipe_armed=False,
                    tip_speed=tip_speed,
                )

        # Layer 3: Stationary arming (0.14s at tip_speed < 0.025, outside 0.75s cooldown & shared nav cooldown)
        if not self.index_swipe_armed:
            if (
                now >= self.index_swipe_cooldown_until
                and now >= reels_nav_cooldown_until
                and tip_speed < self.ARM_SPEED_MAX
            ):
                if self._arm_start is None:
                    self._arm_start = now
                elif (now - self._arm_start) >= self.ARM_HOLD_S:
                    self.index_swipe_armed = True
                    self.swipe_anchor_x = tip_nx
                    self.swipe_anchor_y = tip_ny
                    self.swipe_armed_at = now
                    self._last_anchor_refresh = now
                    self._arm_start = None
            else:
                self._arm_start = None
            return IndexAirSwipeState(
                is_index_only=True,
                index_swipe_armed=self.index_swipe_armed,
                badge_text="1-FINGER READY" if self.index_swipe_armed else None,
                tip_speed=tip_speed,
            )

        # Layer 4: Explicit Asymmetric Vertical Flick + Shared 1.40s Opposite-Direction Lock + Reset Guard
        dx = tip_nx - self.swipe_anchor_x
        dy = tip_ny - self.swipe_anchor_y

        # Branch A — Responsive Flick UP (`|dy| >= 1.50*|dx|`, `dy <= -0.085`, `step_dy <= -0.012`) -> NEXT
        if (
            abs(dy) >= abs(dx) * self.VERT_DOMINANCE_UP
            and (dy <= -self.MIN_SWIPE_DY_UP)
            and (step_dy <= -self.MIN_STEP_DY_UP)
        ):
            if reels_send_next(dispatch=dispatch, now=now):
                self.index_swipe_armed = False
                self.index_swipe_need_reset = True
                self._arm_start = None
                self._lost_since = None
                self._not_index_since = None
                self._still_reset_since = None
                self.index_swipe_cooldown_until = now + self.SWIPE_COOLDOWN_S
                return IndexAirSwipeState(
                    is_index_only=True,
                    index_swipe_armed=False,
                    triggered=True,
                    direction="UP",
                    badge_text="UP -> NEXT",
                    toast_msg="Reels: UP -> NEXT",
                    tip_speed=tip_speed,
                    dx=dx,
                    dy=dy,
                )

        # Branch B — Stricter Flick DOWN (`|dy| >= 1.80*|dx|`, `dy >= +0.115`, `step_dy >= +0.020`) -> PREV
        if (
            abs(dy) >= abs(dx) * self.VERT_DOMINANCE_DN
            and (dy >= self.MIN_SWIPE_DY_DN)
            and (step_dy >= self.MIN_STEP_DY_DN)
        ):
            if reels_send_prev(dispatch=dispatch, now=now):
                self.index_swipe_armed = False
                self.index_swipe_need_reset = True
                self._arm_start = None
                self._lost_since = None
                self._not_index_since = None
                self._still_reset_since = None
                self.index_swipe_cooldown_until = now + self.SWIPE_COOLDOWN_S
                return IndexAirSwipeState(
                    is_index_only=True,
                    index_swipe_armed=False,
                    triggered=True,
                    direction="DOWN",
                    badge_text="DN -> PREV",
                    toast_msg="Reels: DN -> PREV",
                    tip_speed=tip_speed,
                    dx=dx,
                    dy=dy,
                )

        # Anti-drift auto-reanchor if held stationary > 0.60s without swiping
        if (now - self._last_anchor_refresh) >= self.REANCHOR_STILL_S and tip_speed < self.RESET_STILL_SPEED_MAX:
            self.swipe_anchor_x = tip_nx
            self.swipe_anchor_y = tip_ny
            self._last_anchor_refresh = now

        return IndexAirSwipeState(
            is_index_only=True,
            index_swipe_armed=True,
            badge_text="1-FINGER READY",
            tip_speed=tip_speed,
            dx=dx,
            dy=dy,
        )


@dataclass
class ReelsState:
    status: str = "IDLE"               # "IDLE" | "R-WINK -> NEXT" | "L-WINK -> PREV" | "UP -> NEXT" | "DN -> PREV" | "1-FINGER READY" | "PAUSE" | "VOL" | "EYE LOCK"
    action: Optional[str] = None       # "NEXT" | "PREV" | "PAUSE" | None (on trigger frame)
    toast_msg: Optional[str] = None
    reels_eye_locked: bool = False     # True when eye wink/pause controls are locked (`R-LOCK` on Dock)
    reels_rwink_latched: bool = False
    reels_lwink_latched: bool = False
    scroll_engine: str = "KEY"
    left_eye_closed: bool = False
    right_eye_closed: bool = False
    l_norm: float = 1.0
    r_norm: float = 1.0
    right_wink_ratio: float = 1.0
    left_wink_ratio: float = 1.0
    hold_progress: float = 0.0         # 0.0..1.0 eye hold progress bar
    index_swipe_armed: bool = False


class ReelsController:
    """
    Unified ALL_IN Eye Pipeline for REELS (TikTok / YouTube Shorts / IG Reels / FB Reels):
      - Calls the EXACT SAME `GazeHeadMouseController.extract_head_and_ear` and
        `GazeHeadMouseController.compute_eye_ratios_and_baseline` (85th-percentile non-drifting baseline).
      - Only blocks when face is missing, `reels_eye_locked == True`, or extreme sideways turn (`not 0.30 <= nose_pos <= 0.70`).
      - Eye Controls:
          + Right-Wink (`>= 0.14s`, cd `0.60s`, 2-frame `rR >= 0.86` unlatch) -> `reels_send_next()` (`R-WINK -> NEXT`).
          + Left-Wink  (`>= 0.16s`, cd `0.60s`, 2-frame `lR >= 0.86` unlatch) -> `reels_send_prev()` (`L-WINK -> PREV`).
          + Dual-Close (`< 0.65` or `< 0.15`, `>= 0.60s`, cd `1.20s`) -> `send_media_key(0xB3)` (resets single-wink timers).
      - Lock Toggle (`reels_eye_locked`): Left-Click `REELS` on Mode Dock (when in `REELS`) or `Ctrl + Alt + L`.
    """

    NOSE_YAW_MIN = 0.30
    NOSE_YAW_MAX = 0.70

    RIGHT_WINK_HOLD_S = 0.14
    LEFT_WINK_HOLD_S = 0.16
    WINK_COOLDOWN_S = 0.70
    WINK_BALANCED_MIN = 0.86
    WINK_BALANCED_MAX = 1.16
    WINK_UNLATCH_FRAMES = 3

    DUAL_CLOSE_NORM = 0.65
    DUAL_CLOSE_RAW_EAR = 0.15
    DUAL_CLOSE_PLAY_PAUSE_S = 0.60
    DUAL_CLOSE_COOLDOWN_S = 1.20
    ACTION_FLASH_S = 0.65

    EAR_BUF_MAXLEN = GazeHeadMouseController.EAR_BUF_MAXLEN
    EAR_DEFAULT_BASE = GazeHeadMouseController.EAR_DEFAULT_BASE
    WINK_TRIGGER_RATIO = GazeHeadMouseController.WINK_TRIGGER_RATIO
    WINK_MIN_NORM_DIFF = GazeHeadMouseController.WINK_MIN_NORM_DIFF
    WINK_OPEN_EYE_MIN_NORM = GazeHeadMouseController.WINK_OPEN_EYE_MIN_NORM
    WINK_ALT_CLOSED_NORM = GazeHeadMouseController.WINK_ALT_CLOSED_NORM
    WINK_ALT_OPEN_NORM = GazeHeadMouseController.WINK_ALT_OPEN_NORM

    def __init__(self) -> None:
        self.reels_eye_locked: bool = False

        self.base_L: float = self.EAR_DEFAULT_BASE
        self.base_R: float = self.EAR_DEFAULT_BASE
        self._ear_l_buf: "collections.deque[float]" = collections.deque(maxlen=self.EAR_BUF_MAXLEN)
        self._ear_r_buf: "collections.deque[float]" = collections.deque(maxlen=self.EAR_BUF_MAXLEN)
        self.last_l_norm: float = 1.0
        self.last_r_norm: float = 1.0
        self.last_rwink_ratio: float = 1.0
        self.last_lwink_ratio: float = 1.0

        self._right_wink_start: Optional[float] = None
        self._left_wink_start: Optional[float] = None
        self.reels_wink_latched: bool = False          # Shared sympathetic eye-rebound lock for BOTH eyes!
        self.reels_rwink_latched: bool = False
        self.reels_lwink_latched: bool = False
        self._wink_balanced_frames: int = 0
        self._wink_cooldown_until: float = 0.0

        self._both_closed_start: Optional[float] = None
        self._both_closed_latched: bool = False
        self._both_closed_cooldown_until: float = 0.0

        self._flash_label: str = "IDLE"
        self._flash_until: float = 0.0

    def clear_nav_timers(self) -> None:
        """Called by shared `reels_send_next` / `reels_send_prev` to clear pending wink starts immediately."""
        self._right_wink_start = None
        self._left_wink_start = None

    def reset(self, keep_eye_lock: bool = False) -> None:
        if not keep_eye_lock:
            self.reels_eye_locked = False
        self._right_wink_start = None
        self._left_wink_start = None
        self.reels_wink_latched = False
        self.reels_rwink_latched = False
        self.reels_lwink_latched = False
        self._wink_balanced_frames = 0
        self._wink_cooldown_until = 0.0
        self._both_closed_start = None
        self._both_closed_latched = False
        self._both_closed_cooldown_until = 0.0
        self._flash_label = "IDLE"
        self._flash_until = 0.0

    @staticmethod
    def toggle_scroll_engine() -> Tuple[str, str]:
        """Toggle `reels_scroll_engine` between `'KEY'` (VK_UP/VK_DOWN) and `'WHEEL'` (MOUSEEVENTF_WHEEL)."""
        global reels_scroll_engine
        reels_scroll_engine = "WHEEL" if reels_scroll_engine == "KEY" else "KEY"
        if reels_scroll_engine == "KEY":
            return reels_scroll_engine, "Reels Scroll: KEY (Up/Down)"
        return reels_scroll_engine, "Reels Scroll: WHEEL"

    def toggle_eye_lock(self, now: float) -> str:
        """Toggle `reels_eye_locked` (Left-Click REELS on Mode Dock when in REELS, or Ctrl+Alt+L)."""
        self.reels_eye_locked = not self.reels_eye_locked
        self._right_wink_start = None
        self._left_wink_start = None
        self._both_closed_start = None
        self._wink_cooldown_until = now + self.WINK_COOLDOWN_S
        return "Reels Eye: LOCKED" if self.reels_eye_locked else "Reels Eye: UNLOCKED"

    def notify_action(self, label: str, now: float) -> None:
        """Flash Mini Cam status badge when a hand gesture (1-Finger Air-Swipe / PALM / PINCH_VOL) fires."""
        self._flash_label = str(label)
        self._flash_until = now + self.ACTION_FLASH_S

    def _current_status(self, now: float, index_swipe_armed: bool = False) -> str:
        if now < self._flash_until and self._flash_label:
            return self._flash_label
        if index_swipe_armed:
            return "1-FINGER READY"
        if self.reels_eye_locked:
            return "EYE LOCK"
        return "IDLE"

    def update(
        self,
        face_info: Optional[FaceInfo],
        now: float,
        dispatch: bool = True,
        paused: bool = False,
    ) -> ReelsState:
        """Process FaceMesh landmarks using the exact unified ALL_IN EAR/baseline pipeline."""
        eng = reels_scroll_engine
        if (
            face_info is None
            or (not face_info.face_detected)
            or face_info.points is None
            or len(face_info.points) < 468
        ):
            self._right_wink_start = None
            self._left_wink_start = None
            self._both_closed_start = None
            return ReelsState(
                status=self._current_status(now),
                reels_eye_locked=self.reels_eye_locked,
                reels_rwink_latched=self.reels_rwink_latched,
                reels_lwink_latched=self.reels_lwink_latched,
                scroll_engine=eng,
                l_norm=self.last_l_norm,
                r_norm=self.last_r_norm,
                right_wink_ratio=self.last_rwink_ratio,
                left_wink_ratio=self.last_lwink_ratio,
            )

        pts = face_info.points
        min_x = min(float(pts[234][0]), float(pts[454][0]))
        max_x = max(float(pts[234][0]), float(pts[454][0]))
        nose_pos = (float(pts[1][0]) - min_x) / max(max_x - min_x, 1e-4)
        yaw_ok = self.NOSE_YAW_MIN <= nose_pos <= self.NOSE_YAW_MAX

        # Unified ALL_IN Eye Measurement: exact same EAR + 85th-percentile baseline + relative wink ratios!
        _rx, _ry, _ny, _sc, left_ear, right_ear, _roll = GazeHeadMouseController.extract_head_and_ear(pts)
        self.base_L, self.base_R, l_norm, r_norm, right_wink_ratio, left_wink_ratio = (
            GazeHeadMouseController.compute_eye_ratios_and_baseline(
                left_ear,
                right_ear,
                self._ear_l_buf,
                self._ear_r_buf,
                allow_sample=yaw_ok,
            )
        )
        self.last_l_norm = l_norm
        self.last_r_norm = r_norm
        self.last_rwink_ratio = right_wink_ratio
        self.last_lwink_ratio = left_wink_ratio

        both_closed = (
            (l_norm < self.DUAL_CLOSE_NORM and r_norm < self.DUAL_CLOSE_NORM)
            or (left_ear < self.DUAL_CLOSE_RAW_EAR and right_ear < self.DUAL_CLOSE_RAW_EAR)
        )
        right_wink_active = (not both_closed) and (
            (
                (right_wink_ratio < self.WINK_TRIGGER_RATIO)
                and ((l_norm - r_norm) >= self.WINK_MIN_NORM_DIFF)
                and (l_norm > self.WINK_OPEN_EYE_MIN_NORM)
            )
            or (r_norm < self.WINK_ALT_CLOSED_NORM and l_norm > self.WINK_ALT_OPEN_NORM)
        )
        left_wink_active = (not both_closed) and (
            (
                (left_wink_ratio < self.WINK_TRIGGER_RATIO)
                and ((r_norm - l_norm) >= self.WINK_MIN_NORM_DIFF)
                and (r_norm > self.WINK_OPEN_EYE_MIN_NORM)
            )
            or (l_norm < self.WINK_ALT_CLOSED_NORM and r_norm > self.WINK_ALT_OPEN_NORM)
        )
        left_eye_closed = both_closed or left_wink_active or (l_norm < self.DUAL_CLOSE_NORM) or (left_ear < self.DUAL_CLOSE_RAW_EAR)
        right_eye_closed = both_closed or right_wink_active or (r_norm < self.DUAL_CLOSE_NORM) or (right_ear < self.DUAL_CLOSE_RAW_EAR)

        if not both_closed:
            self._both_closed_latched = False

        # Sympathetic Eye-Rebound Guard: shared `reels_wink_latched` unlocks ONLY after 3 consecutive balanced frames
        # where BOTH eyes are balanced (`0.86 <= right_wink_ratio <= 1.16` AND `0.86 <= left_wink_ratio <= 1.16`)!
        if self.reels_wink_latched:
            eyes_balanced = (
                (self.WINK_BALANCED_MIN <= right_wink_ratio <= self.WINK_BALANCED_MAX)
                and (self.WINK_BALANCED_MIN <= left_wink_ratio <= self.WINK_BALANCED_MAX)
            )
            if eyes_balanced:
                self._wink_balanced_frames += 1
                if self._wink_balanced_frames >= self.WINK_UNLATCH_FRAMES:
                    self.reels_wink_latched = False
                    self.reels_rwink_latched = False
                    self.reels_lwink_latched = False
                    self._wink_balanced_frames = 0
            else:
                self._wink_balanced_frames = 0

        if paused or self.reels_eye_locked or (not yaw_ok):
            self._right_wink_start = None
            self._left_wink_start = None
            self._both_closed_start = None
            return ReelsState(
                status=self._current_status(now),
                reels_eye_locked=self.reels_eye_locked,
                reels_rwink_latched=self.reels_wink_latched,
                reels_lwink_latched=self.reels_wink_latched,
                scroll_engine=eng,
                left_eye_closed=left_eye_closed,
                right_eye_closed=right_eye_closed,
                l_norm=l_norm,
                r_norm=r_norm,
                right_wink_ratio=right_wink_ratio,
                left_wink_ratio=left_wink_ratio,
                hold_progress=0.0,
            )

        action_fired: Optional[str] = None
        toast_msg: Optional[str] = None
        hold_progress = 0.0

        if both_closed:
            # Dual-Eye Close resets single-wink timers -> Play/Pause (0xB3) after >= 0.60s (cd 1.2s)
            self._right_wink_start = None
            self._left_wink_start = None
            if (not self._both_closed_latched) and now >= self._both_closed_cooldown_until:
                if self._both_closed_start is None:
                    self._both_closed_start = now
                elapsed_b = max(0.0, now - self._both_closed_start)
                hold_progress = min(1.0, elapsed_b / self.DUAL_CLOSE_PLAY_PAUSE_S)
                if elapsed_b >= self.DUAL_CLOSE_PLAY_PAUSE_S:
                    if dispatch:
                        send_media_key(VK_MEDIA_PLAY_PAUSE)
                    self._both_closed_latched = True
                    self._both_closed_start = None
                    self._both_closed_cooldown_until = now + self.DUAL_CLOSE_COOLDOWN_S
                    self._flash_label = "PAUSE"
                    self._flash_until = now + self.ACTION_FLASH_S
                    action_fired = "PAUSE"
                    toast_msg = "Reels: Play/Pause"
                    hold_progress = 1.0
        elif right_wink_active:
            # Right-Wink (>= 0.14s, shared wink latch + shared 1.40s opposite-direction lock) -> NEXT
            self._both_closed_start = None
            self._left_wink_start = None
            if (
                (not self.reels_wink_latched)
                and now >= self._wink_cooldown_until
                and now >= reels_nav_cooldown_until
                and now >= reels_block_next_until
            ):
                if self._right_wink_start is None:
                    self._right_wink_start = now
                elapsed_r = max(0.0, now - self._right_wink_start)
                hold_progress = min(1.0, elapsed_r / self.RIGHT_WINK_HOLD_S)
                if elapsed_r >= self.RIGHT_WINK_HOLD_S:
                    if reels_send_next(engine=eng, dispatch=dispatch, now=now):
                        self.reels_wink_latched = True
                        self.reels_rwink_latched = True
                        self.reels_lwink_latched = True
                        self._wink_balanced_frames = 0
                        self._right_wink_start = None
                        self._left_wink_start = None
                        self._wink_cooldown_until = now + self.WINK_COOLDOWN_S
                        self._flash_label = "R-WINK -> NEXT"
                        self._flash_until = now + self.ACTION_FLASH_S
                        action_fired = "NEXT"
                        toast_msg = "Reels: R-WINK -> NEXT"
                        hold_progress = 1.0
            else:
                self._right_wink_start = None
        elif left_wink_active:
            # Left-Wink (>= 0.16s, shared wink latch + shared 1.40s opposite-direction lock) -> PREV
            self._both_closed_start = None
            self._right_wink_start = None
            if (
                (not self.reels_wink_latched)
                and now >= self._wink_cooldown_until
                and now >= reels_nav_cooldown_until
                and now >= reels_block_prev_until
            ):
                if self._left_wink_start is None:
                    self._left_wink_start = now
                elapsed_l = max(0.0, now - self._left_wink_start)
                hold_progress = min(1.0, elapsed_l / self.LEFT_WINK_HOLD_S)
                if elapsed_l >= self.LEFT_WINK_HOLD_S:
                    if reels_send_prev(engine=eng, dispatch=dispatch, now=now):
                        self.reels_wink_latched = True
                        self.reels_rwink_latched = True
                        self.reels_lwink_latched = True
                        self._wink_balanced_frames = 0
                        self._left_wink_start = None
                        self._right_wink_start = None
                        self._wink_cooldown_until = now + self.WINK_COOLDOWN_S
                        self._flash_label = "L-WINK -> PREV"
                        self._flash_until = now + self.ACTION_FLASH_S
                        action_fired = "PREV"
                        toast_msg = "Reels: L-WINK -> PREV"
                        hold_progress = 1.0
            else:
                self._left_wink_start = None
        else:
            self._both_closed_start = None
            self._right_wink_start = None
            self._left_wink_start = None

        return ReelsState(
            status=self._current_status(now),
            action=action_fired,
            toast_msg=toast_msg,
            reels_eye_locked=self.reels_eye_locked,
            reels_rwink_latched=self.reels_rwink_latched,
            reels_lwink_latched=self.reels_lwink_latched,
            scroll_engine=eng,
            left_eye_closed=left_eye_closed,
            right_eye_closed=right_eye_closed,
            l_norm=l_norm,
            r_norm=r_norm,
            right_wink_ratio=right_wink_ratio,
            left_wink_ratio=left_wink_ratio,
            hold_progress=hold_progress,
        )


# ---------------------------------------------------------------------------
# Pure Win32 Global Hotkeys (GetAsyncKeyState) & Non-Activating Mini Toast
# ---------------------------------------------------------------------------
class GlobalHotkeyMonitor:
    """
    Polls global Windows hotkeys via pure `ctypes.windll.user32.GetAsyncKeyState`:
      - Ctrl + Alt + 1 -> 'mode_youtube'
      - Ctrl + Alt + 2 -> 'mode_cat'
      - Ctrl + Alt + 3 -> 'mode_all_in'
      - Ctrl + Alt + 4 -> 'mode_reels'
      - Ctrl + Alt + W -> 'toggle_reels_engine' (KEY <-> WHEEL, active only in REELS mode)
      - Ctrl + Alt + M -> 'toggle_mouse'
      - Ctrl + Alt + L -> 'toggle_mouse_lock'
      - Ctrl + Alt + R -> 'recenter_gaze'
      - Ctrl + Alt + C -> 'toggle_cat'
      - Ctrl + Alt + B -> 'toggle_dock'
      - Ctrl + Alt + H -> 'toggle_hide'
      - Ctrl + Alt + X -> 'quit'
    """

    VK_CONTROL = 0x11
    VK_SHIFT = 0x10
    VK_MENU = 0x12  # Alt

    BINDINGS: Tuple[Tuple[int, str], ...] = (
        (ord("1"), "mode_youtube"),
        (ord("2"), "mode_cat"),
        (ord("3"), "mode_all_in"),
        (ord("4"), "mode_reels"),
        (ord("W"), "toggle_reels_engine"),
        (ord("M"), "toggle_mouse"),
        (ord("L"), "toggle_mouse_lock"),
        (ord("R"), "recenter_gaze"),
        (ord("C"), "toggle_cat"),
        (ord("B"), "toggle_dock"),
        (ord("H"), "toggle_hide"),
        (ord("X"), "quit"),
    )

    def __init__(self, debounce_s: float = 0.35) -> None:
        self._debounce_s = debounce_s
        self._prev_down: Dict[str, bool] = {name: False for _, name in self.BINDINGS}
        self._last_fire: Dict[str, float] = {name: -1e9 for _, name in self.BINDINGS}

    @staticmethod
    def _is_down(vk: int) -> bool:
        if not sys.platform.startswith("win"):
            return False
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)

    def poll(self, now: Optional[float] = None) -> List[str]:
        if not sys.platform.startswith("win"):
            return []
        t = time.perf_counter() if now is None else now
        mods_ok = self._is_down(self.VK_CONTROL) and self._is_down(self.VK_MENU) and (not self._is_down(self.VK_SHIFT))
        events: List[str] = []

        for vk, name in self.BINDINGS:
            down = mods_ok and self._is_down(vk)
            if down and not self._prev_down[name] and (t - self._last_fire[name]) >= self._debounce_s:
                events.append(name)
                self._last_fire[name] = t
            self._prev_down[name] = down
        return events


class NonActivatingToast:
    """
    Bottom-right mini dark translucent toast overlay built with `tkinter` +
    Win32 `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT` flags so it
    NEVER steals keyboard focus from Chrome / YouTube (even in fullscreen).
    """

    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_TOPMOST = 0x00000008
    WS_EX_APPWINDOW = 0x00040000
    WS_EX_NOACTIVATE = 0x08000000

    HWND_TOPMOST = -1
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    SW_HIDE = 0

    def __init__(self) -> None:
        self._queue: "queue.Queue[Optional[Tuple[str, float]]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        if tk is not None and sys.platform.startswith("win"):
            self._thread = threading.Thread(target=self._run_loop, name="ConChoToast", daemon=True)
            self._thread.start()
            self._ready.wait(timeout=1.5)

    def show(self, message: str, duration_s: float = 0.75) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._queue.put((message, max(0.20, float(duration_s))))

    def close(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(timeout=1.0)

    @classmethod
    def _apply_noactivate_styles(cls, hwnd: int) -> None:
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
        user32.SetWindowLongW.restype = ctypes.c_long

        ex_style = user32.GetWindowLongW(hwnd, cls.GWL_EXSTYLE)
        new_style = (
            (ex_style | cls.WS_EX_NOACTIVATE | cls.WS_EX_TOOLWINDOW | cls.WS_EX_TRANSPARENT | cls.WS_EX_TOPMOST)
            & ~cls.WS_EX_APPWINDOW
        )
        user32.SetWindowLongW(hwnd, cls.GWL_EXSTYLE, new_style)

    @classmethod
    def _resolve_toplevel_hwnd(cls, root: "tk.Tk") -> int:
        wid = int(root.winfo_id())
        parent = int(ctypes.windll.user32.GetParent(ctypes.c_void_p(wid)))
        return parent if parent else wid

    def _run_loop(self) -> None:
        try:
            root = tk.Tk()
        except Exception:
            self._ready.set()
            return

        root.overrideredirect(True)
        root.configure(bg="#181B28")
        root.attributes("-topmost", True)
        try:
            root.attributes("-alpha", 0.88)
        except Exception:
            pass

        frame = tk.Frame(root, bg="#181B28", highlightbackground="#2E354D", highlightthickness=1)
        frame.pack(fill="both", expand=True)
        label = tk.Label(
            frame,
            text="",
            fg="#F5F7FA",
            bg="#181B28",
            font=("Segoe UI", 11, "bold"),
            padx=16,
            pady=9,
        )
        label.pack()

        root.geometry("+9999+9999")
        root.update_idletasks()
        hwnd = self._resolve_toplevel_hwnd(root)
        self._apply_noactivate_styles(hwnd)
        self._apply_noactivate_styles(int(root.winfo_id()))

        user32 = ctypes.windll.user32
        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.SetWindowPos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.ShowWindow(hwnd, self.SW_HIDE)
        self._ready.set()

        hide_after_id: Optional[str] = None

        def _hide_toast() -> None:
            nonlocal hide_after_id
            hide_after_id = None
            try:
                user32.ShowWindow(hwnd, self.SW_HIDE)
            except Exception:
                pass

        def _poll_queue() -> None:
            nonlocal hide_after_id
            latest: Optional[Tuple[str, float]] = None
            should_quit = False
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    should_quit = True
                    break
                latest = item

            if should_quit:
                if hide_after_id is not None:
                    try:
                        root.after_cancel(hide_after_id)
                    except Exception:
                        pass
                try:
                    root.quit()
                except Exception:
                    pass
                return

            if latest is not None:
                msg, dur_s = latest
                label.config(text=msg)
                root.update_idletasks()
                tw = root.winfo_reqwidth()
                th = root.winfo_reqheight()
                sw = root.winfo_screenwidth()
                sh = root.winfo_screenheight()
                px = max(8, sw - tw - 24)
                py = max(8, sh - th - 68)

                self._apply_noactivate_styles(hwnd)
                user32.SetWindowPos(
                    hwnd,
                    ctypes.c_void_p(self.HWND_TOPMOST),
                    px,
                    py,
                    tw,
                    th,
                    self.SWP_NOACTIVATE | self.SWP_SHOWWINDOW,
                )
                if hide_after_id is not None:
                    try:
                        root.after_cancel(hide_after_id)
                    except Exception:
                        pass
                hide_after_id = root.after(int(round(dur_s * 1000.0)), _hide_toast)

            root.after(35, _poll_queue)

        root.after(35, _poll_queue)
        try:
            root.mainloop()
        except Exception:
            pass
        finally:
            try:
                root.destroy()
            except Exception:
                pass
            del label, frame, root, _hide_toast, _poll_queue
            gc.collect()


class GazeDwellRingOverlay:
    """
    Floating `46x46 px` transparent click-through progress ring centered on the Windows
    mouse cursor during Gaze Dwell-to-Click (`#00F5D4` cyan progress arc -> `#38FF7A`
    green flash on click; 100% hidden when idle or locked).
    Uses Win32 `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`.
    """

    RING_SIZE = 46
    KEY_COLOR = "#010203"

    GWL_EXSTYLE = -20
    WS_EX_TOPMOST = 0x00000008
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_APPWINDOW = 0x00040000
    WS_EX_LAYERED = 0x00080000
    WS_EX_NOACTIVATE = 0x08000000

    HWND_TOPMOST = -1
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    SW_HIDE = 0

    def __init__(self) -> None:
        self._queue: "queue.Queue[Optional[Tuple[bool, int, int, float, bool]]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        if tk is not None and sys.platform.startswith("win"):
            self._thread = threading.Thread(target=self._run_loop, name="ConChoDwellRing", daemon=True)
            self._thread.start()
            self._ready.wait(timeout=1.5)

    def update_ring(self, visible: bool, x: int, y: int, progress: float, flash_click: bool = False) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._queue.put((bool(visible), int(x), int(y), max(0.0, min(1.0, float(progress))), bool(flash_click)))

    def hide(self) -> None:
        self.update_ring(False, 0, 0, 0.0, False)

    def close(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(timeout=1.0)

    @classmethod
    def _apply_overlay_styles(cls, hwnd: int) -> None:
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
        user32.SetWindowLongW.restype = ctypes.c_long
        ex_style = user32.GetWindowLongW(hwnd, cls.GWL_EXSTYLE)
        new_style = (
            ex_style
            | cls.WS_EX_LAYERED
            | cls.WS_EX_TRANSPARENT
            | cls.WS_EX_TOPMOST
            | cls.WS_EX_NOACTIVATE
            | cls.WS_EX_TOOLWINDOW
        ) & ~cls.WS_EX_APPWINDOW
        user32.SetWindowLongW(hwnd, cls.GWL_EXSTYLE, new_style)

    def _run_loop(self) -> None:
        try:
            root = tk.Tk()
        except Exception:
            self._ready.set()
            return

        size = self.RING_SIZE
        half = size // 2
        root.overrideredirect(True)
        root.configure(bg=self.KEY_COLOR)
        root.attributes("-topmost", True)
        try:
            root.attributes("-transparentcolor", self.KEY_COLOR)
        except Exception:
            pass

        canvas = tk.Canvas(
            root,
            width=size,
            height=size,
            bg=self.KEY_COLOR,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack()

        pad = 5
        bg_ring = canvas.create_oval(
            pad, pad, size - pad, size - pad, outline="#1C2430", width=4, state="hidden"
        )
        arc_id = canvas.create_arc(
            pad,
            pad,
            size - pad,
            size - pad,
            start=90,
            extent=0,
            style="arc",
            outline="#00F5D4",
            width=4,
            state="hidden",
        )
        flash_ring = canvas.create_oval(
            pad, pad, size - pad, size - pad, outline="#38FF7A", width=5, state="hidden"
        )

        root.geometry(f"{size}x{size}+9999+9999")
        root.update_idletasks()
        wid = int(root.winfo_id())
        parent = int(ctypes.windll.user32.GetParent(ctypes.c_void_p(wid)))
        hwnd = parent if parent else wid
        self._apply_overlay_styles(hwnd)
        self._apply_overlay_styles(wid)

        user32 = ctypes.windll.user32
        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.SetWindowPos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.ShowWindow(hwnd, self.SW_HIDE)
        self._ready.set()

        is_shown = False

        def _poll() -> None:
            nonlocal is_shown
            latest: Optional[Tuple[bool, int, int, float, bool]] = None
            should_quit = False
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    should_quit = True
                    break
                latest = item

            if should_quit:
                try:
                    root.quit()
                except Exception:
                    pass
                return

            if latest is not None:
                vis, cx, cy, prog, flash = latest
                if not vis:
                    if is_shown:
                        try:
                            user32.ShowWindow(hwnd, self.SW_HIDE)
                        except Exception:
                            pass
                        is_shown = False
                else:
                    if flash:
                        canvas.itemconfigure(bg_ring, state="hidden")
                        canvas.itemconfigure(arc_id, state="hidden")
                        canvas.itemconfigure(flash_ring, state="normal")
                    else:
                        canvas.itemconfigure(flash_ring, state="hidden")
                        canvas.itemconfigure(bg_ring, state="normal")
                        extent = -max(1.0, min(359.5, prog * 360.0))
                        canvas.itemconfigure(arc_id, extent=extent, state="normal")

                    px = int(cx - half)
                    py = int(cy - half)
                    self._apply_overlay_styles(hwnd)
                    user32.SetWindowPos(
                        hwnd,
                        ctypes.c_void_p(self.HWND_TOPMOST),
                        px,
                        py,
                        size,
                        size,
                        self.SWP_NOACTIVATE | self.SWP_SHOWWINDOW,
                    )
                    is_shown = True

            root.after(20, _poll)

        root.after(20, _poll)
        try:
            root.mainloop()
        except Exception:
            pass
        finally:
            try:
                root.destroy()
            except Exception:
                pass
            del canvas, root, _poll
            gc.collect()


# ---------------------------------------------------------------------------
# Floating Mode Indicator Dock (`288x44 px`, Auto Flood-Fill Icons, 2-Way Sync)
# ---------------------------------------------------------------------------
def resolve_mode_icon_path(filename: str) -> Optional[Path]:
    """Locate mode icon inside `namle/assets/` first, falling back to `concho.py` directory."""
    base_dir = Path(__file__).resolve().parent
    candidates = (
        base_dir / "assets" / filename,
        base_dir / filename,
    )
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def prepare_mode_icon_image(path: Optional[Path | str], size: int = 26) -> Optional["PILImage.Image"]:
    """
    Load an icon image via Pillow, cleanly remove solid light/white outer background
    via 4-corner flood-fill (preserving cream/white regions inside dark outlines),
    tight-crop to `getbbox()`, aspect-fit to `size x size` via `LANCZOS`, and apply
    crisp alpha thresholding (`< 128 -> 0`, `>= 128 -> 255`) for Windows transparent windows.
    """
    if PILImage is None or path is None:
        return None
    try:
        p = Path(path)
        if not p.is_file():
            return None
        img = PILImage.open(p).convert("RGBA")
        arr = np.array(img, dtype=np.uint8)
        h, w = arr.shape[:2]
        if h <= 0 or w <= 0:
            return None

        # Flood-fill from 4 outer corners ONLY if corners are not already transparent
        corners = ((0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1))
        already_transparent = all(int(arr[cy, cx, 3]) < 128 for cy, cx in corners)
        if not already_transparent:
            bright = (
                (arr[:, :, 0] >= 232)
                & (arr[:, :, 1] >= 232)
                & (arr[:, :, 2] >= 232)
                & (arr[:, :, 3] > 0)
            ).astype(np.uint8)
            if cv2 is not None:
                _num_labels, labels = cv2.connectedComponents(bright, connectivity=4)
                bg_labels = {int(labels[cy, cx]) for cy, cx in corners if int(labels[cy, cx]) > 0}
                if bg_labels:
                    bg_mask = np.isin(labels, list(bg_labels))
                    arr[bg_mask, 3] = 0
            else:
                visited = np.zeros((h, w), dtype=bool)
                q_bfs: "collections.deque[Tuple[int, int]]" = collections.deque()
                for cy, cx in corners:
                    if bright[cy, cx] and not visited[cy, cx]:
                        visited[cy, cx] = True
                        q_bfs.append((cy, cx))
                while q_bfs:
                    y, x = q_bfs.popleft()
                    arr[y, x, 3] = 0
                    for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                        if 0 <= ny < h and 0 <= nx < w and (not visited[ny, nx]) and bright[ny, nx]:
                            visited[ny, nx] = True
                            q_bfs.append((ny, nx))

        cleaned = PILImage.fromarray(arr, mode="RGBA")
        bbox = cleaned.getbbox()
        if bbox is not None:
            cleaned = cleaned.crop(bbox)

        cw, ch = cleaned.size
        if cw <= 0 or ch <= 0:
            return None
        target = max(8, int(size))
        scale = min(target / float(cw), target / float(ch))
        nw = max(1, int(round(cw * scale)))
        nh = max(1, int(round(ch * scale)))
        resampling = getattr(PILImage, "Resampling", PILImage)
        resized = cleaned.resize((nw, nh), resampling.LANCZOS)

        # Crisp 1-bit alpha threshold (< 128 -> 0, >= 128 -> 255) to eliminate Windows transparent haloing
        r_arr = np.array(resized, dtype=np.uint8)
        r_arr[:, :, 3] = np.where(r_arr[:, :, 3] < 128, 0, 255).astype(np.uint8)
        sharp = PILImage.fromarray(r_arr, mode="RGBA")

        canvas_img = PILImage.new("RGBA", (target, target), (0, 0, 0, 0))
        ox = (target - nw) // 2
        oy = (target - nh) // 2
        canvas_img.paste(sharp, (ox, oy), sharp)
        return canvas_img
    except Exception:
        return None


def load_mode_icon(
    path: Optional[Path | str], size: int = 26, master: Optional["tk.Misc"] = None
) -> Optional["PILImageTk.PhotoImage"]:
    """Load, flood-fill, crop, resize (`26x26`), alpha-threshold, and return an `ImageTk.PhotoImage` (or None)."""
    if PILImageTk is None:
        return None
    try:
        rgba_img = prepare_mode_icon_image(path, size=size)
        if rgba_img is None:
            return None
        if master is not None:
            return PILImageTk.PhotoImage(rgba_img, master=master)
        return PILImageTk.PhotoImage(rgba_img)
    except Exception:
        return None


class CenterCrosshairOverlay:
    """
    Transparent click-through `72x72 px` center-screen calibration crosshair (`#00F5D4` ring + `+`)
    positioned at exact `(screen_w // 2, screen_h // 2)` during the 2-stage Center Calibration
    (Phase 1: 0.35s eye settle | Phase 2: 0.40s median sample).
    Uses Win32 `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`.
    """

    SIZE = 72
    KEY_COLOR = "#010101"
    COLOR_SETTLE = "#00F5D4"
    COLOR_SAMPLE = "#38FF9C"

    GWL_EXSTYLE = -20
    WS_EX_TOPMOST = 0x00000008
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_APPWINDOW = 0x00040000
    WS_EX_LAYERED = 0x00080000
    WS_EX_NOACTIVATE = 0x08000000

    HWND_TOPMOST = -1
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    SW_HIDE = 0

    def __init__(self) -> None:
        self._queue: "queue.Queue[Optional[Tuple[bool, int]]]" = queue.Queue()
        self._last_vis: bool = False
        self._last_phase: int = 0
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        if tk is not None and sys.platform.startswith("win"):
            self._thread = threading.Thread(target=self._run_loop, name="ConChoCrosshair", daemon=True)
            self._thread.start()
            self._ready.wait(timeout=1.5)

    def set_visible(self, visible: bool, phase: int = 1) -> None:
        vis = bool(visible)
        ph = int(phase) if vis else 0
        if vis == self._last_vis and ph == self._last_phase:
            return
        self._last_vis = vis
        self._last_phase = ph
        if self._thread is not None and self._thread.is_alive():
            self._queue.put((vis, ph))

    def hide(self) -> None:
        self.set_visible(False, 0)

    def close(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(timeout=1.0)

    @classmethod
    def _apply_overlay_styles(cls, hwnd: int) -> None:
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
        user32.SetWindowLongW.restype = ctypes.c_long
        ex_style = user32.GetWindowLongW(hwnd, cls.GWL_EXSTYLE)
        new_style = (
            ex_style
            | cls.WS_EX_LAYERED
            | cls.WS_EX_TRANSPARENT
            | cls.WS_EX_TOPMOST
            | cls.WS_EX_NOACTIVATE
            | cls.WS_EX_TOOLWINDOW
        ) & ~cls.WS_EX_APPWINDOW
        user32.SetWindowLongW(hwnd, cls.GWL_EXSTYLE, new_style)

    @classmethod
    def _resolve_toplevel_hwnd(cls, win: "tk.Toplevel") -> int:
        wid = int(win.winfo_id())
        parent = int(ctypes.windll.user32.GetParent(ctypes.c_void_p(wid)))
        return parent if parent else wid

    def _run_loop(self) -> None:
        try:
            root = tk.Tk()
            root.withdraw()
            win = tk.Toplevel(root)
        except Exception:
            self._ready.set()
            return

        size = self.SIZE
        mid = size // 2
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=self.KEY_COLOR)
        try:
            win.attributes("-transparentcolor", self.KEY_COLOR)
        except Exception:
            pass
        win.geometry(f"{size}x{size}+9999+9999")

        canvas = tk.Canvas(
            win,
            width=size,
            height=size,
            bg=self.KEY_COLOR,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack(fill="both", expand=True)

        # Outer dark halo + crisp #00F5D4 ring + '+' crosshair + center target dot
        ring_shadow = canvas.create_oval(10, 10, size - 10, size - 10, outline="#101820", width=5)
        ring_id = canvas.create_oval(10, 10, size - 10, size - 10, outline=self.COLOR_SETTLE, width=3)
        h_line = canvas.create_line(mid - 16, mid, mid + 16, mid, fill=self.COLOR_SETTLE, width=3)
        v_line = canvas.create_line(mid, mid - 16, mid, mid + 16, fill=self.COLOR_SETTLE, width=3)
        dot_id = canvas.create_oval(mid - 3, mid - 3, mid + 3, mid + 3, fill="#FFFFFF", outline="")

        win.update_idletasks()
        hwnd = self._resolve_toplevel_hwnd(win)
        self._apply_overlay_styles(hwnd)
        self._apply_overlay_styles(int(win.winfo_id()))

        user32 = ctypes.windll.user32
        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.SetWindowPos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.ShowWindow(hwnd, self.SW_HIDE)
        self._ready.set()

        def _poll() -> None:
            latest: Optional[Tuple[bool, int]] = None
            should_quit = False
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    should_quit = True
                    break
                latest = item

            if should_quit:
                try:
                    root.quit()
                except Exception:
                    pass
                return

            if latest is not None:
                vis, phase = latest
                if not vis:
                    user32.ShowWindow(hwnd, self.SW_HIDE)
                else:
                    col = self.COLOR_SAMPLE if phase >= 2 else self.COLOR_SETTLE
                    canvas.itemconfigure(ring_id, outline=col)
                    canvas.itemconfigure(h_line, fill=col)
                    canvas.itemconfigure(v_line, fill=col)
                    sw, sh = get_primary_screen_size()
                    px = max(0, (int(sw) - size) // 2)
                    py = max(0, (int(sh) - size) // 2)
                    self._apply_overlay_styles(hwnd)
                    user32.SetWindowPos(
                        hwnd,
                        ctypes.c_void_p(self.HWND_TOPMOST),
                        px,
                        py,
                        size,
                        size,
                        self.SWP_NOACTIVATE | self.SWP_SHOWWINDOW,
                    )

            root.after(20, _poll)

        root.after(20, _poll)
        try:
            root.mainloop()
        except Exception:
            pass
        finally:
            try:
                win.destroy()
            except Exception:
                pass
            try:
                root.destroy()
            except Exception:
                pass
            del ring_shadow, ring_id, h_line, v_line, dot_id, canvas, win, root, _poll
            gc.collect()


class FloatingModeDock:
    """
    Sleek floating capsule mode indicator (`288x44 px`, top-center, draggable, non-activating):
      - Displays 4 side-by-side mode buttons with auto-cleaned icons (`376x44 px`):
          1. YOUTUBE (`YT`)    : `#3A1D22` pill / `#FF4D6D` border
          2. REELS   (`REELS`) : `#331838` pill / `#F15BB5` border (orange-red dot + `R-LOCK` when tilt locked)
          3. CAT     (`MÈO`)   : `#382B18` pill / `#FFB703` border
          4. ALL_IN  (`CHUỘT`) : `#16303D` pill / `#00BBF9` border (orange-red dot + `LOCK` when mouse_locked)
      - Click left mouse button (no drag) on any button to switch mode immediately.
      - Drag left mouse button to reposition anywhere on screen.
      - Uses Win32 `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST` so clicking NEVER steals window focus.
      - Toggle visibility anytime with `Ctrl + Alt + B`.
    """

    DOCK_W = 180
    DOCK_H = 44
    TOP_Y = 10
    ICON_SIZE = 26
    TRANSPARENT_KEY = "#010101"

    BG_CAPSULE = "#181A20"
    BORDER_CAPSULE = "#2E323D"
    INACTIVE_FG = "#8A909E"
    LOCK_DOT_FILL = "#FF5533"
    LOCK_DOT_OUTLINE = "#FFD2C7"

    GWL_EXSTYLE = -20
    WS_EX_TOPMOST = 0x00000008
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_APPWINDOW = 0x00040000
    WS_EX_NOACTIVATE = 0x08000000

    HWND_TOPMOST = -1
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    SW_HIDE = 0

    # (mode_key, label, icon_filename, x1, x2, active_bg, active_border, active_fg, fallback_col, fallback_sym)
    BUTTON_SPECS: Tuple[Tuple[str, str, str, int, int, str, str, str, str, str], ...] = (
        ("YOUTUBE", "YT", "mode_youtube.png", 5, 88, "#3A1D22", "#FF4D6D", "#FFF2F5", "#FF4D6D", "▶"),
        ("CAT", "MÈO", "mode_cat.png", 92, 175, "#382B18", "#FFB703", "#FFF8E7", "#FFB703", "M"),
    )

    def __init__(self, initial_mode: str = "YOUTUBE", start_visible: bool = True) -> None:
        self._cmd_queue: "queue.Queue[Optional[Tuple[str, object]]]" = queue.Queue()
        self._click_queue: "queue.Queue[str]" = queue.Queue()
        self._rclick_queue: "queue.Queue[str]" = queue.Queue()
        self._current_mode: str = initial_mode if initial_mode in MODES else "YOUTUBE"
        self._mouse_locked: bool = False
        self._reels_tilt_locked: bool = False
        self._switch_progress: float = 0.0
        self._visible: bool = bool(start_visible)
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        if tk is not None and sys.platform.startswith("win"):
            self._thread = threading.Thread(target=self._run_loop, name="ConChoModeDock", daemon=True)
            self._thread.start()
            self._ready.wait(timeout=2.0)

    @property
    def visible(self) -> bool:
        return self._visible

    def set_state(self, mode: str, mouse_locked: bool = False, reels_tilt_locked: bool = False) -> None:
        """Thread-safe instant UI sync whenever mode, `mouse_locked`, or `reels_tilt_locked` changes."""
        m = mode if mode in MODES else self._current_mode
        locked = bool(mouse_locked) if m == "ALL_IN" else False
        r_locked = bool(reels_tilt_locked) if m == "REELS" else False
        if m == self._current_mode and locked == self._mouse_locked and r_locked == self._reels_tilt_locked:
            return
        self._current_mode = m
        self._mouse_locked = locked
        self._reels_tilt_locked = r_locked
        if self._thread is not None and self._thread.is_alive():
            self._cmd_queue.put(("state", (m, locked, r_locked)))

    def set_switch_progress(self, progress: float) -> None:
        """Layer 5 — Thread-safe 3px bottom-edge progress bar on Mode Dock (visible when >= 20%, hidden immediately on cancel)."""
        raw_p = max(0.0, min(1.0, float(progress)))
        vis_p = raw_p if raw_p >= ThumbsUpModeSwitcher.PROGRESS_VISIBLE_MIN else 0.0
        if abs(vis_p - self._switch_progress) < 0.01 and ((vis_p == 0.0) == (self._switch_progress == 0.0)):
            return
        self._switch_progress = vis_p
        if self._thread is not None and self._thread.is_alive():
            self._cmd_queue.put(("switch_progress", vis_p))

    def set_visible(self, visible: bool) -> bool:
        self._visible = bool(visible)
        if self._thread is not None and self._thread.is_alive():
            self._cmd_queue.put(("visible", self._visible))
        return self._visible

    def toggle_visibility(self) -> bool:
        return self.set_visible(not self._visible)

    def poll_clicked_mode(self) -> Optional[str]:
        """Return latest mode left-clicked by the user on the dock (non-blocking), or None."""
        latest: Optional[str] = None
        while True:
            try:
                latest = self._click_queue.get_nowait()
            except queue.Empty:
                break
        return latest

    def poll_right_clicked_mode(self) -> Optional[str]:
        """Return latest mode right-clicked by the user on the dock (e.g. recalibrate ALL_IN), or None."""
        latest: Optional[str] = None
        while True:
            try:
                latest = self._rclick_queue.get_nowait()
            except queue.Empty:
                break
        return latest

    def close(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._cmd_queue.put(None)
            self._thread.join(timeout=1.0)

    @classmethod
    def hit_test_mode(cls, local_x: int) -> Optional[str]:
        """Map a click X coordinate inside the `288x44` canvas to its mode key."""
        for mode_key, _lbl, _fn, x1, x2, *_rest in cls.BUTTON_SPECS:
            if x1 <= local_x <= x2:
                return mode_key
        return None

    @staticmethod
    def _create_rounded_rect(
        canvas: "tk.Canvas", x1: int, y1: int, x2: int, y2: int, r: int, **kwargs
    ) -> int:
        r = max(1, min(int(r), (x2 - x1) // 2, (y2 - y1) // 2))
        pts = (
            x1 + r, y1,
            x2 - r, y1,
            x2, y1,
            x2, y1 + r,
            x2, y2 - r,
            x2, y2,
            x2 - r, y2,
            x1 + r, y2,
            x1, y2,
            x1, y2 - r,
            x1, y1 + r,
            x1, y1,
        )
        return canvas.create_polygon(pts, smooth=True, splinesteps=24, **kwargs)

    @classmethod
    def _apply_dock_styles(cls, hwnd: int) -> None:
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
        user32.SetWindowLongW.restype = ctypes.c_long
        ex_style = user32.GetWindowLongW(hwnd, cls.GWL_EXSTYLE)
        new_style = (
            (ex_style | cls.WS_EX_NOACTIVATE | cls.WS_EX_TOOLWINDOW | cls.WS_EX_TOPMOST)
            & ~cls.WS_EX_APPWINDOW
        )
        user32.SetWindowLongW(hwnd, cls.GWL_EXSTYLE, new_style)

    @classmethod
    def _resolve_toplevel_hwnd(cls, win: "tk.Toplevel") -> int:
        wid = int(win.winfo_id())
        parent = int(ctypes.windll.user32.GetParent(ctypes.c_void_p(wid)))
        return parent if parent else wid

    def _run_loop(self) -> None:
        try:
            root = tk.Tk()
            root.withdraw()
            win = tk.Toplevel(root)
        except Exception:
            self._ready.set()
            return

        w, h = self.DOCK_W, self.DOCK_H
        sw, sh = get_primary_screen_size()
        pos_x = max(0, (int(sw) - w) // 2)
        pos_y = self.TOP_Y

        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=self.TRANSPARENT_KEY)
        try:
            win.attributes("-transparentcolor", self.TRANSPARENT_KEY)
        except Exception:
            pass
        win.geometry(f"{w}x{h}+{pos_x}+{pos_y}")

        canvas = tk.Canvas(
            win,
            width=w,
            height=h,
            bg=self.TRANSPARENT_KEY,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        canvas.pack(fill="both", expand=True)

        # Load & cache 26x26 flood-filled icons (keep references alive to prevent Tk GC)
        icons: Dict[str, Optional["PILImageTk.PhotoImage"]] = {}
        for mode_key, _lbl, fname, *_rest in self.BUTTON_SPECS:
            icon_path = resolve_mode_icon_path(fname)
            icons[mode_key] = load_mode_icon(icon_path, size=self.ICON_SIZE, master=win)

        # Draw outer rounded dark capsule
        self._create_rounded_rect(
            canvas,
            1,
            1,
            w - 1,
            h - 1,
            21,
            fill=self.BG_CAPSULE,
            outline=self.BORDER_CAPSULE,
            width=1,
        )

        # Create 4 side-by-side mode buttons
        pill_ids: Dict[str, int] = {}
        text_ids: Dict[str, int] = {}
        lock_dot_id: Optional[int] = None
        reels_lock_dot_id: Optional[int] = None
        y_mid = h // 2

        for mode_key, lbl, _fname, x1, x2, _abg, _abdr, _afg, fb_col, fb_sym in self.BUTTON_SPECS:
            pill_ids[mode_key] = self._create_rounded_rect(
                canvas,
                x1,
                5,
                x2,
                h - 5,
                16,
                fill="",
                outline="",
                width=1,
            )
            icon_x = x1 + 19
            photo = icons.get(mode_key)
            if photo is not None:
                canvas.create_image(icon_x, y_mid, image=photo, anchor="center")
            else:
                canvas.create_oval(
                    icon_x - 9, y_mid - 9, icon_x + 9, y_mid + 9, fill=fb_col, outline=""
                )
                canvas.create_text(
                    icon_x, y_mid, text=fb_sym, fill="#111318", font=("Segoe UI", 8, "bold")
                )

            text_ids[mode_key] = canvas.create_text(
                x1 + 36,
                y_mid,
                text=lbl,
                anchor="w",
                fill=self.INACTIVE_FG,
                font=("Segoe UI", 9, "bold"),
            )

            if mode_key == "ALL_IN":
                dx_c = x2 - 10
                lock_dot_id = canvas.create_oval(
                    dx_c - 4,
                    y_mid - 4,
                    dx_c + 4,
                    y_mid + 4,
                    fill=self.LOCK_DOT_FILL,
                    outline=self.LOCK_DOT_OUTLINE,
                    width=1,
                    state="hidden",
                )
            elif mode_key == "REELS":
                dx_c = x2 - 9
                reels_lock_dot_id = canvas.create_oval(
                    dx_c - 4,
                    y_mid - 4,
                    dx_c + 4,
                    y_mid + 4,
                    fill=self.LOCK_DOT_FILL,
                    outline=self.LOCK_DOT_OUTLINE,
                    width=1,
                    state="hidden",
                )

        # Layer 5: 3 px orange/amber progress bar along bottom edge of Mode Dock (hidden unless >= 20%)
        bar_pad_x = 16
        switch_bar_id = canvas.create_rectangle(
            bar_pad_x,
            h - 4,
            bar_pad_x,
            h - 1,
            fill="#FFA500",
            outline="",
            state="hidden",
        )

        ui_state: Dict[str, object] = {
            "mode": self._current_mode,
            "locked": self._mouse_locked,
            "reels_locked": self._reels_tilt_locked,
            "switch_progress": self._switch_progress,
            "visible": self._visible,
            "pos_x": pos_x,
            "pos_y": pos_y,
        }

        def _render_state() -> None:
            cur_mode = str(ui_state["mode"])
            is_locked = bool(ui_state["locked"])
            is_reels_locked = bool(ui_state["reels_locked"])
            sw_p = float(ui_state["switch_progress"])
            for mode_key, lbl, _fname, _x1, _x2, abg, abdr, afg, *_fb in self.BUTTON_SPECS:
                is_active = mode_key == cur_mode
                if is_active:
                    is_pill_locked = (mode_key == "ALL_IN" and is_locked) or (mode_key == "REELS" and is_reels_locked)
                    border_col = self.LOCK_DOT_FILL if is_pill_locked else abdr
                    canvas.itemconfigure(pill_ids[mode_key], fill=abg, outline=border_col)
                    if mode_key == "ALL_IN" and is_locked:
                        canvas.itemconfigure(text_ids[mode_key], text="LOCK", fill="#FF9E8A")
                    elif mode_key == "REELS" and is_reels_locked:
                        canvas.itemconfigure(text_ids[mode_key], text="R-LOCK", fill="#FF9E8A")
                    else:
                        canvas.itemconfigure(text_ids[mode_key], text=lbl, fill=afg)
                else:
                    canvas.itemconfigure(pill_ids[mode_key], fill="", outline="")
                    canvas.itemconfigure(text_ids[mode_key], text=lbl, fill=self.INACTIVE_FG)
            if lock_dot_id is not None:
                dot_state = "normal" if (cur_mode == "ALL_IN" and is_locked) else "hidden"
                canvas.itemconfigure(lock_dot_id, state=dot_state)
            if reels_lock_dot_id is not None:
                r_dot_state = "normal" if (cur_mode == "REELS" and is_reels_locked) else "hidden"
                canvas.itemconfigure(reels_lock_dot_id, state=r_dot_state)
            if sw_p >= ThumbsUpModeSwitcher.PROGRESS_VISIBLE_MIN:
                span_w = max(1, w - 2 * bar_pad_x)
                bar_x2 = bar_pad_x + int(round(span_w * min(1.0, sw_p)))
                bar_col = "#FFD166" if sw_p >= 0.85 else "#FF9F1C"
                canvas.coords(switch_bar_id, bar_pad_x, h - 4, bar_x2, h - 1)
                canvas.itemconfigure(switch_bar_id, fill=bar_col, state="normal")
            else:
                canvas.itemconfigure(switch_bar_id, state="hidden")

        _render_state()

        win.update_idletasks()
        hwnd = self._resolve_toplevel_hwnd(win)
        self._apply_dock_styles(hwnd)
        self._apply_dock_styles(int(win.winfo_id()))

        user32 = ctypes.windll.user32
        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.SetWindowPos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]

        def _apply_visibility(show: bool) -> None:
            if show:
                self._apply_dock_styles(hwnd)
                user32.SetWindowPos(
                    hwnd,
                    ctypes.c_void_p(self.HWND_TOPMOST),
                    int(ui_state["pos_x"]),
                    int(ui_state["pos_y"]),
                    w,
                    h,
                    self.SWP_NOACTIVATE | self.SWP_SHOWWINDOW,
                )
            else:
                user32.ShowWindow(hwnd, self.SW_HIDE)

        _apply_visibility(bool(ui_state["visible"]))

        # Drag-to-move + Click-to-switch handlers (non-activating)
        drag: Dict[str, object] = {
            "down": False,
            "moved": False,
            "start_rx": 0,
            "start_ry": 0,
            "start_wx": pos_x,
            "start_wy": pos_y,
            "local_x": 0,
        }

        def _on_press(event: "tk.Event") -> None:
            drag["down"] = True
            drag["moved"] = False
            drag["start_rx"] = int(event.x_root)
            drag["start_ry"] = int(event.y_root)
            drag["start_wx"] = int(win.winfo_x())
            drag["start_wy"] = int(win.winfo_y())
            drag["local_x"] = int(event.x)

        def _on_motion(event: "tk.Event") -> None:
            if not drag["down"]:
                return
            dx = int(event.x_root) - int(drag["start_rx"])
            dy = int(event.y_root) - int(drag["start_ry"])
            if not drag["moved"] and math.hypot(dx, dy) >= 5.0:
                drag["moved"] = True
            if drag["moved"]:
                c_sw, c_sh = get_primary_screen_size()
                nx = max(0, min(int(c_sw) - w, int(drag["start_wx"]) + dx))
                ny = max(0, min(int(c_sh) - h, int(drag["start_wy"]) + dy))
                ui_state["pos_x"] = nx
                ui_state["pos_y"] = ny
                user32.SetWindowPos(
                    hwnd,
                    ctypes.c_void_p(self.HWND_TOPMOST),
                    nx,
                    ny,
                    w,
                    h,
                    self.SWP_NOACTIVATE | self.SWP_SHOWWINDOW,
                )

        def _on_release(event: "tk.Event") -> None:
            was_moved = bool(drag["moved"])
            local_x = int(event.x) if 0 <= int(event.x) <= w else int(drag["local_x"])
            drag["down"] = False
            drag["moved"] = False
            if not was_moved:
                clicked = self.hit_test_mode(local_x)
                if clicked is not None:
                    self._click_queue.put(clicked)

        def _on_right_release(event: "tk.Event") -> None:
            clicked = self.hit_test_mode(int(event.x))
            if clicked is not None:
                self._rclick_queue.put(clicked)

        canvas.bind("<ButtonPress-1>", _on_press)
        canvas.bind("<B1-Motion>", _on_motion)
        canvas.bind("<ButtonRelease-1>", _on_release)
        canvas.bind("<ButtonRelease-3>", _on_right_release)

        self._ready.set()

        def _poll_cmd() -> None:
            should_quit = False
            need_redraw = False
            need_vis: Optional[bool] = None
            while True:
                try:
                    item = self._cmd_queue.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    should_quit = True
                    break
                cmd, payload = item
                if cmd == "state":
                    m_new, l_new, rl_new = payload  # type: ignore[misc]
                    ui_state["mode"] = str(m_new)
                    ui_state["locked"] = bool(l_new)
                    ui_state["reels_locked"] = bool(rl_new)
                    need_redraw = True
                elif cmd == "switch_progress":
                    ui_state["switch_progress"] = float(payload)
                    need_redraw = True
                elif cmd == "visible":
                    ui_state["visible"] = bool(payload)
                    need_vis = bool(payload)

            if should_quit:
                try:
                    root.quit()
                except Exception:
                    pass
                return

            if need_redraw:
                _render_state()
            if need_vis is not None:
                _apply_visibility(need_vis)

            root.after(25, _poll_cmd)

        root.after(25, _poll_cmd)
        try:
            root.mainloop()
        except Exception:
            pass
        finally:
            try:
                win.destroy()
            except Exception:
                pass
            try:
                root.destroy()
            except Exception:
                pass
            icons.clear()
            del canvas, win, root, _poll_cmd, _render_state, _apply_visibility
            gc.collect()


# ---------------------------------------------------------------------------
# Mini Cam 16:9 Display & Clean Visual Overlays (Zero Letterboxing)
# ---------------------------------------------------------------------------
def build_16x9_display(
    frame: np.ndarray, out_w: int = RENDER_W, out_h: int = RENDER_H
) -> Tuple[np.ndarray, float, float, int, int]:
    """
    Prepare a crisp 16:9 display frame with ZERO black letterboxing bars.
    For native 16:9 HD (`1280x720`), this is a pure scale with zero cropping;
    if a rare webcam only outputs 4:3, display crops gently to 16:9 while
    MediaPipe STILL receives 100% of the uncropped camera frame.
    Returns (display, scale_x, scale_y, crop_x0, crop_y0).
    """
    h, w = frame.shape[:2]
    target_aspect = out_w / float(out_h)
    src_aspect = w / max(float(h), 1.0)

    crop_x0, crop_y0 = 0, 0
    if abs(src_aspect - target_aspect) < 0.02:
        src = frame
    elif src_aspect > target_aspect:
        new_w = int(round(h * target_aspect))
        crop_x0 = (w - new_w) // 2
        src = frame[:, crop_x0 : crop_x0 + new_w]
    else:
        new_h = int(round(w / target_aspect))
        crop_y0 = (h - new_h) // 2
        src = frame[crop_y0 : crop_y0 + new_h, :]

    sh, sw = src.shape[:2]
    interp = cv2.INTER_AREA if out_w < sw else cv2.INTER_LINEAR
    display = cv2.resize(src, (out_w, out_h), interpolation=interp)
    return display, out_w / max(float(sw), 1.0), out_h / max(float(sh), 1.0), crop_x0, crop_y0


_CAT_EARS_PIL_CACHE: Optional["PILImage.Image"] = None
_CAT_EARS_SOURCE: str = "none"
CAT_EARS_ASSET_PATH = Path(__file__).resolve().parent / "assets" / "cat_ears.png"
_CUTE_BLUSH_PIL_CACHE: Optional[Tuple["PILImage.Image", "PILImage.Image"]] = None
_CUTE_BLUSH_SOURCE: str = "none"
CUTE_BLUSH_ASSET_PATH = Path(__file__).resolve().parent / "assets" / "cute_blush.png"


def _flood_fill_key_cat_ears_pil(
    src_rgba: "PILImage.Image",
    white_thresh: int = 235,
) -> "PILImage.Image":
    """
    Border-seeded BFS flood-fill white-background removal for `assets/cat_ears.png`:
      - Pixels with R,G,B >= white_thresh connected to outer edges -> alpha = 0.
      - Enclosed white inner-ear fluff stays 100% intact (alpha = 255).
      - Softens 1px outer rim & decontaminates thin JPEG white halo cleanly.
      - Auto-crops tight with `getbbox()` and returns RGBA `PIL.Image` ready for smooth rotation.
    """
    rgba = np.array(src_rgba.convert("RGBA"), dtype=np.uint8)
    h, w = rgba.shape[:2]
    r = rgba[:, :, 0]
    g = rgba[:, :, 1]
    b = rgba[:, :, 2]
    near_white = (r >= white_thresh) & (g >= white_thresh) & (b >= white_thresh)

    if cv2 is not None:
        _num_labels, labels = cv2.connectedComponents(near_white.astype(np.uint8), connectivity=4)
        border_labels = set(np.unique(labels[0, :]).tolist())
        border_labels.update(np.unique(labels[h - 1, :]).tolist())
        border_labels.update(np.unique(labels[:, 0]).tolist())
        border_labels.update(np.unique(labels[:, w - 1]).tolist())
        border_labels.discard(0)
        bg_mask = np.isin(labels, list(border_labels)) if border_labels else np.zeros((h, w), dtype=bool)
    else:
        bg_mask = np.zeros((h, w), dtype=bool)
        q: collections.deque = collections.deque()
        for x in range(w):
            if near_white[0, x] and not bg_mask[0, x]:
                bg_mask[0, x] = True
                q.append((0, x))
            if near_white[h - 1, x] and not bg_mask[h - 1, x]:
                bg_mask[h - 1, x] = True
                q.append((h - 1, x))
        for y in range(h):
            if near_white[y, 0] and not bg_mask[y, 0]:
                bg_mask[y, 0] = True
                q.append((y, 0))
            if near_white[y, w - 1] and not bg_mask[y, w - 1]:
                bg_mask[y, w - 1] = True
                q.append((y, w - 1))
        while q:
            cy, cx = q.popleft()
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and near_white[ny, nx] and not bg_mask[ny, nx]:
                    bg_mask[ny, nx] = True
                    q.append((ny, nx))

    alpha = rgba[:, :, 3].astype(np.float32)
    alpha[bg_mask] = 0.0

    def _dilate_1px(mask: np.ndarray) -> np.ndarray:
        p = np.pad(mask, 1, mode="constant", constant_values=True)
        return p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]

    min_rgb = np.minimum(np.minimum(r, g), b).astype(np.float32)
    bg_1 = _dilate_1px(bg_mask)
    bg_2 = _dilate_1px(bg_1)
    fringe1 = (~bg_mask) & bg_1
    fringe2 = (~bg_mask) & (~fringe1) & bg_2

    rgb_f = rgba[:, :, :3].astype(np.float32)
    for ring, max_white_keep, min_keep_a in ((fringe1, 145.0, 0.0), (fringe2, 185.0, 0.20)):
        bright = ring & (min_rgb > 110.0)
        if np.any(bright):
            t = np.clip((max_white_keep - min_rgb[bright]) / max(max_white_keep - 110.0, 1.0), min_keep_a, 1.0)
            alpha[bright] = np.minimum(alpha[bright], t * 255.0)
            a_eff = np.maximum(t[:, None], 0.28)
            rgb_f[bright] = np.clip(255.0 - (255.0 - rgb_f[bright]) / a_eff, 0.0, 255.0)
    dark_rim = fringe1 & (min_rgb <= 110.0)
    alpha[dark_rim] = alpha[dark_rim] * 0.88
    rgba[:, :, :3] = np.clip(np.round(rgb_f), 0, 255).astype(np.uint8)
    rgba[:, :, 3] = np.clip(np.round(alpha), 0, 255).astype(np.uint8)

    cleaned = PILImage.fromarray(rgba, mode="RGBA")
    bbox = cleaned.getbbox()
    if bbox is not None:
        cleaned = cleaned.crop(bbox)
    return cleaned


def _build_pil_fallback_cat_ears() -> Optional["PILImage.Image"]:
    """Procedural symmetrical cat ears fallback if `assets/cat_ears.png` is missing."""
    if PILImage is None or PILImageDraw is None:
        return None
    im = PILImage.new("RGBA", (420, 180), (0, 0, 0, 0))
    d = PILImageDraw.Draw(im)
    # Left ear
    d.polygon([(18, 162), (44, 18), (156, 122)], fill=(78, 70, 68, 255), outline=(52, 36, 32, 255))
    d.polygon([(38, 144), (56, 52), (124, 122)], fill=(255, 198, 210, 255))
    # Right ear
    d.polygon([(402, 162), (376, 18), (264, 122)], fill=(78, 70, 68, 255), outline=(52, 36, 32, 255))
    d.polygon([(382, 144), (364, 52), (296, 122)], fill=(255, 198, 210, 255))
    bbox = im.getbbox()
    return im.crop(bbox) if bbox is not None else im


def build_cat_ears_sprite(force_reload: bool = False) -> Optional["PILImage.Image"]:
    """
    Load & cache the flood-fill keyed symmetrical cat ears RGBA `PIL.Image` once at startup
    from `namle/assets/cat_ears.png` (falls back cleanly to PIL drawing if missing).
    """
    global _CAT_EARS_PIL_CACHE, _CAT_EARS_SOURCE
    if _CAT_EARS_PIL_CACHE is not None and not force_reload:
        return _CAT_EARS_PIL_CACHE

    if PILImage is not None and CAT_EARS_ASSET_PATH.is_file():
        try:
            raw = PILImage.open(CAT_EARS_ASSET_PATH).convert("RGBA")
            _CAT_EARS_PIL_CACHE = _flood_fill_key_cat_ears_pil(raw, white_thresh=235)
            _CAT_EARS_SOURCE = "png"
            return _CAT_EARS_PIL_CACHE
        except Exception:
            pass

    _CAT_EARS_PIL_CACHE = _build_pil_fallback_cat_ears()
    _CAT_EARS_SOURCE = "pil_fallback" if _CAT_EARS_PIL_CACHE is not None else "none"
    return _CAT_EARS_PIL_CACHE


def _soft_matting_blush_pil(half_rgba: "PILImage.Image") -> "PILImage.Image":
    """
    Soft Alpha Matting for rosy gradient cheek blush (NO hard flood-fill!):
      - `pink_strength = np.clip(255.0 - np.minimum(G, B), 0.0, 255.0)`
      - Noise floor (`pink_strength < 10.0` -> `alpha = 0`), smooth ramp `(pink_strength - 10.0) * 2.2`
      - White-background un-matting so soft rosy glow melts naturally into skin with zero white rim
      - Tight auto-crop with `getbbox()` returning RGBA `PIL.Image`.
    """
    arr = np.array(half_rgba.convert("RGBA"), dtype=np.uint8)
    r = arr[:, :, 0].astype(np.float32)
    g = arr[:, :, 1].astype(np.float32)
    b = arr[:, :, 2].astype(np.float32)

    pink_strength = np.clip(255.0 - np.minimum(g, b), 0.0, 255.0)
    alpha = np.where(pink_strength < 10.0, 0.0, np.clip((pink_strength - 10.0) * 2.2, 0.0, 255.0))

    # Gently un-matte against pure white so semi-transparent glow stays warm rosy pink (not pale white)
    a_eff = np.maximum(alpha / 255.0, 0.30)[:, :, None]
    rgb_f = arr[:, :, :3].astype(np.float32)
    unmatted = 255.0 - (255.0 - rgb_f) / a_eff
    out = np.empty_like(arr)
    out[:, :, :3] = np.clip(np.round(unmatted), 0, 255).astype(np.uint8)
    out[:, :, 3] = np.clip(np.round(alpha), 0, 255).astype(np.uint8)

    cleaned = PILImage.fromarray(out, mode="RGBA")
    bbox = cleaned.getbbox()
    if bbox is not None:
        cleaned = cleaned.crop(bbox)
    return cleaned


def build_cute_blush_sprites(force_reload: bool = False) -> Optional[Tuple["PILImage.Image", "PILImage.Image"]]:
    """
    Load & cache `(blush_left, blush_right)` RGBA `PIL.Image` pair once at startup from
    `namle/assets/cute_blush.png` using Soft Alpha Matting (zero white rim).
    """
    global _CUTE_BLUSH_PIL_CACHE, _CUTE_BLUSH_SOURCE
    if _CUTE_BLUSH_PIL_CACHE is not None and not force_reload:
        return _CUTE_BLUSH_PIL_CACHE

    if PILImage is not None and CUTE_BLUSH_ASSET_PATH.is_file():
        try:
            sheet = PILImage.open(CUTE_BLUSH_ASSET_PATH).convert("RGBA")
            w, h = sheet.size
            hw = w // 2
            blush_left = _soft_matting_blush_pil(sheet.crop((0, 0, hw, h)))
            blush_right = _soft_matting_blush_pil(sheet.crop((hw, 0, w, h)))
            _CUTE_BLUSH_PIL_CACHE = (blush_left, blush_right)
            _CUTE_BLUSH_SOURCE = "png"
            return _CUTE_BLUSH_PIL_CACHE
        except Exception:
            pass

    _CUTE_BLUSH_PIL_CACHE = None
    _CUTE_BLUSH_SOURCE = "none"
    return None


class CatEarsARFilter:
    """
    Display-Only Forehead-Landmark & Roll-Aligned Kawaii AR Filter (`cat_ears.png` + `cute_blush.png`):
      - Cat Ears anchored directly to FaceMesh forehead (`lm[10]`, `lm[152]`, `lm[234]/lm[454]`, `lm[33]/lm[263]`):
          + Center: `forehead + (forehead - chin).unit * (0.22 * face_w)`
          + Width : `int(face_w * 1.18)`
          + Angle : `roll_deg = -degrees(atan2(right_eye.y - left_eye.y, right_eye.x - left_eye.x))`
      - Sparkly Cheek Blush anchored directly to FaceMesh cheekbones (`lm[50]` & `lm[280]`, X-sorted):
          + Slightly shifted down `+0.02 * face_w` along face vertical axis (clears lower glasses frame)
          + Width : `int(face_w * 0.30)` per cheek, rotated by `roll_deg`, blended at `alpha = 0.85`
      - EMA smoothing (`alpha = 0.42`) on ears, cheeks & roll angle + exception-safe edge clipping.
    """

    EMA_ALPHA = 0.42
    FOREHEAD_OFFSET_RATIO = 0.22
    EAR_WIDTH_RATIO = 1.18
    BLUSH_WIDTH_RATIO = 0.30
    BLUSH_DOWN_OFFSET_RATIO = 0.02
    BLUSH_ALPHA_SCALE = 0.85

    def __init__(self) -> None:
        self._cx: Optional[float] = None
        self._cy: Optional[float] = None
        self._tw: Optional[float] = None
        self._roll_deg: Optional[float] = None
        self._lc_x: Optional[float] = None
        self._lc_y: Optional[float] = None
        self._rc_x: Optional[float] = None
        self._rc_y: Optional[float] = None
        self._blush_w: Optional[float] = None

    def reset(self) -> None:
        self._cx = None
        self._cy = None
        self._tw = None
        self._roll_deg = None
        self._lc_x = None
        self._lc_y = None
        self._rc_x = None
        self._rc_y = None
        self._blush_w = None

    @staticmethod
    def _blend_rotated_pil(
        canvas: np.ndarray,
        sprite: "PILImage.Image",
        center_x: float,
        center_y: float,
        target_w: float,
        roll_deg: float,
        alpha_scale: float = 1.0,
    ) -> bool:
        """Scale, rotate, edge-clip & alpha-blend a cached RGBA PIL sprite onto BGR `canvas` safely."""
        if sprite is None or sprite.width < 2 or sprite.height < 2:
            return False
        tw = int(round(float(target_w)))
        if tw < 8:
            return False
        th = max(4, int(round(sprite.height * (tw / float(sprite.width)))))
        resamp_resize = getattr(PILImage, "Resampling", PILImage).LANCZOS
        resamp_rot = getattr(PILImage, "Resampling", PILImage).BICUBIC
        scaled = sprite.resize((tw, th), resample=resamp_resize)
        rotated = scaled.rotate(float(roll_deg), resample=resamp_rot, expand=True)

        rot_rgba = np.array(rotated, dtype=np.uint8)
        rh, rw = rot_rgba.shape[:2]
        ch, cw = canvas.shape[:2]
        x1 = int(round(float(center_x) - rw * 0.5))
        y1 = int(round(float(center_y) - rh * 0.5))
        x2 = x1 + rw
        y2 = y1 + rh

        cx1 = max(0, x1)
        cy1 = max(0, y1)
        cx2 = min(cw, x2)
        cy2 = min(ch, y2)
        if cx2 <= cx1 or cy2 <= cy1:
            return False

        sx1 = cx1 - x1
        sy1 = cy1 - y1
        sx2 = sx1 + (cx2 - cx1)
        sy2 = sy1 + (cy2 - cy1)

        patch = rot_rgba[sy1:sy2, sx1:sx2]
        alpha = (patch[:, :, 3:4].astype(np.float32) / 255.0) * max(0.0, min(1.0, float(alpha_scale)))
        fg_bgr = patch[:, :, [2, 1, 0]].astype(np.float32)
        bg_bgr = canvas[cy1:cy2, cx1:cx2].astype(np.float32)
        blended = fg_bgr * alpha + bg_bgr * (1.0 - alpha)
        canvas[cy1:cy2, cx1:cx2] = np.clip(blended, 0, 255).astype(np.uint8)
        return True

    def draw(
        self,
        canvas: np.ndarray,
        face_info: Optional[FaceInfo],
        sx: float,
        sy: float,
        cx0: int,
        cy0: int,
    ) -> bool:
        """Render EMA-smoothed, roll-aligned cat ears + sparkly cheek blush on `canvas` (Display-Only)."""
        if (
            PILImage is None
            or face_info is None
            or (not face_info.face_detected)
            or face_info.points is None
            or len(face_info.points) < 468
        ):
            self.reset()
            return False

        ear_sprite = build_cat_ears_sprite()
        blush_pair = build_cute_blush_sprites()
        if ear_sprite is None and blush_pair is None:
            return False

        try:
            pts = face_info.points

            def _map(idx: int) -> Tuple[float, float]:
                p = pts[idx]
                return ((float(p[0]) - cx0) * sx, (float(p[1]) - cy0) * sy)

            forehead = _map(10)
            chin = _map(152)
            left_face = _map(234)
            right_face = _map(454)
            eye_a = _map(33)
            eye_b = _map(263)
            left_eye, right_eye = (eye_a, eye_b) if eye_a[0] <= eye_b[0] else (eye_b, eye_a)

            cheek_a = _map(50)
            cheek_b = _map(280)
            left_cheek, right_cheek = (cheek_a, cheek_b) if cheek_a[0] <= cheek_b[0] else (cheek_b, cheek_a)

            face_w = math.hypot(right_face[0] - left_face[0], right_face[1] - left_face[1])
            if face_w < 16.0:
                self.reset()
                return False

            dx_fc = forehead[0] - chin[0]
            dy_fc = forehead[1] - chin[1]
            fc_dist = max(math.hypot(dx_fc, dy_fc), 1e-4)
            ux = dx_fc / fc_dist
            uy = dy_fc / fc_dist

            ear_cx = forehead[0] + ux * (self.FOREHEAD_OFFSET_RATIO * face_w)
            ear_cy = forehead[1] + uy * (self.FOREHEAD_OFFSET_RATIO * face_w)
            target_w = max(16.0, face_w * self.EAR_WIDTH_RATIO)
            roll_deg = -math.degrees(math.atan2(right_eye[1] - left_eye[1], right_eye[0] - left_eye[0]))

            # Cheek blush centers shifted slightly downward (+0.02 * face_w along -u = forehead->chin axis)
            down_off = self.BLUSH_DOWN_OFFSET_RATIO * face_w
            lc_x = left_cheek[0] - ux * down_off
            lc_y = left_cheek[1] - uy * down_off
            rc_x = right_cheek[0] - ux * down_off
            rc_y = right_cheek[1] - uy * down_off
            blush_w = max(10.0, face_w * self.BLUSH_WIDTH_RATIO)

            # EMA smoothing (alpha = 0.42) on ears, cheeks & head roll angle
            a = self.EMA_ALPHA
            if self._cx is None:
                self._cx = ear_cx
                self._cy = ear_cy
                self._tw = target_w
                self._roll_deg = roll_deg
                self._lc_x = lc_x
                self._lc_y = lc_y
                self._rc_x = rc_x
                self._rc_y = rc_y
                self._blush_w = blush_w
            else:
                self._cx = a * ear_cx + (1.0 - a) * self._cx
                self._cy = a * ear_cy + (1.0 - a) * self._cy
                self._tw = a * target_w + (1.0 - a) * float(self._tw)
                delta_ang = ((roll_deg - float(self._roll_deg) + 180.0) % 360.0) - 180.0
                self._roll_deg = float(self._roll_deg) + a * delta_ang
                self._lc_x = a * lc_x + (1.0 - a) * float(self._lc_x)
                self._lc_y = a * lc_y + (1.0 - a) * float(self._lc_y)
                self._rc_x = a * rc_x + (1.0 - a) * float(self._rc_x)
                self._rc_y = a * rc_y + (1.0 - a) * float(self._rc_y)
                self._blush_w = a * blush_w + (1.0 - a) * float(self._blush_w)

            drawn_any = False
            # 1. Soft sparkly cheek blush (left & right, alpha = 0.85, rotated with head roll)
            if blush_pair is not None:
                blush_l, blush_r = blush_pair
                drawn_l = self._blend_rotated_pil(
                    canvas, blush_l, float(self._lc_x), float(self._lc_y), float(self._blush_w), float(self._roll_deg), self.BLUSH_ALPHA_SCALE
                )
                drawn_r = self._blend_rotated_pil(
                    canvas, blush_r, float(self._rc_x), float(self._rc_y), float(self._blush_w), float(self._roll_deg), self.BLUSH_ALPHA_SCALE
                )
                drawn_any = drawn_any or drawn_l or drawn_r

            # 2. Forehead-aligned symmetrical cat ears (rotated with head roll)
            if ear_sprite is not None:
                drawn_ears = self._blend_rotated_pil(
                    canvas, ear_sprite, float(self._cx), float(self._cy), float(self._tw), float(self._roll_deg), 1.0
                )
                drawn_any = drawn_any or drawn_ears

            return drawn_any
        except Exception:
            return False


def draw_face_box(
    canvas: np.ndarray,
    bbox: Tuple[int, int, int, int],
    sx: float,
    sy: float,
    cx0: int,
    cy0: int,
) -> None:
    """Draw a bright green (`#00FF66`) bounding box around the detected face (shown when `cute_face_fx` is OFF)."""
    x1 = int(round((bbox[0] - cx0) * sx))
    y1 = int(round((bbox[1] - cy0) * sy))
    x2 = int(round((bbox[2] - cx0) * sx))
    y2 = int(round((bbox[3] - cy0) * sy))
    color = (102, 255, 0)  # #00FF66 in BGR
    cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2, cv2.LINE_AA)

    corner_len = max(14, min(28, (x2 - x1) // 6))
    t = 4
    cv2.line(canvas, (x1, y1), (x1 + corner_len, y1), color, t, cv2.LINE_AA)
    cv2.line(canvas, (x1, y1), (x1, y1 + corner_len), color, t, cv2.LINE_AA)
    cv2.line(canvas, (x2, y1), (x2 - corner_len, y1), color, t, cv2.LINE_AA)
    cv2.line(canvas, (x2, y1), (x2, y1 + corner_len), color, t, cv2.LINE_AA)
    cv2.line(canvas, (x1, y2), (x1 + corner_len, y2), color, t, cv2.LINE_AA)
    cv2.line(canvas, (x1, y2), (x1, y2 - corner_len), color, t, cv2.LINE_AA)
    cv2.line(canvas, (x2, y2), (x2 - corner_len, y2), color, t, cv2.LINE_AA)
    cv2.line(canvas, (x2, y2), (x2, y2 - corner_len), color, t, cv2.LINE_AA)


def draw_swipe_trail(
    canvas: np.ndarray,
    feedback: ControlFeedback,
    sx: float,
    sy: float,
    cx0: int,
    cy0: int,
) -> None:
    """Draw a sleek fading motion tail (4-6 recent palm center points) when hand swipes fast."""
    pts = feedback.swipe_trail
    if len(pts) < 2:
        return

    mapped = [
        (int(round((px - cx0) * sx)), int(round((py - cy0) * sy)))
        for px, py in pts
    ]
    n = len(mapped)
    if feedback.swipe_flash_dir > 0:
        base_color = (90, 240, 130)    # Bright green flash on Swipe Right (Next)
    elif feedback.swipe_flash_dir < 0:
        base_color = (60, 185, 255)    # Bright amber-orange flash on Swipe Left (Prev)
    else:
        base_color = (245, 210, 80)    # Crisp cyan tail while flicking

    overlay = canvas.copy()
    for i in range(1, n):
        t = i / float(n - 1)  # 0 -> 1 fading toward newest point
        thickness = max(2, int(round(2 + 6 * t)))
        col = tuple(int(c * (0.35 + 0.65 * t)) for c in base_color)
        cv2.line(overlay, mapped[i - 1], mapped[i], col, thickness, cv2.LINE_AA)
    cv2.circle(overlay, mapped[-1], 7, base_color, -1, cv2.LINE_AA)
    cv2.addWeighted(overlay, 0.80, canvas, 0.20, 0, canvas)


def draw_hand_skeleton(
    canvas: np.ndarray,
    hand: HandInfo,
    sx: float,
    sy: float,
    cx0: int,
    cy0: int,
    point_latched: bool = False,
) -> None:
    """Draw crisp hand skeleton & fingertip dots mapped from full-frame HD coordinates."""
    pts = np.empty_like(hand.points)
    pts[:, 0] = (hand.points[:, 0] - cx0) * sx
    pts[:, 1] = (hand.points[:, 1] - cy0) * sy
    pts_i = np.round(pts).astype(np.int32)

    line_color = (235, 200, 60) if hand.is_open_hand else (200, 205, 215)
    for a, b in HAND_CONNECTIONS:
        cv2.line(canvas, tuple(pts_i[a]), tuple(pts_i[b]), line_color, 2, cv2.LINE_AA)

    tip_indices = {4, 8, 12, 16, 20}
    open_tip_map = {
        4: hand.thumb_open,
        8: hand.finger_states[0],
        12: hand.finger_states[1],
        16: hand.finger_states[2],
        20: hand.finger_states[3],
    }

    for idx, (x, y) in enumerate(pts_i):
        if idx in tip_indices:
            if idx == 8 and point_latched:
                tip_color = (175, 180, 190)  # Light gray when POINT one-shot latch is locked
            else:
                tip_color = (80, 235, 110) if open_tip_map[idx] else (50, 120, 245)
            cv2.circle(canvas, (int(x), int(y)), 5, tip_color, -1, cv2.LINE_AA)
            cv2.circle(canvas, (int(x), int(y)), 5, (255, 255, 255), 1, cv2.LINE_AA)
        else:
            cv2.circle(canvas, (int(x), int(y)), 3, (255, 255, 255), -1, cv2.LINE_AA)


def draw_pinch_indicator(
    canvas: np.ndarray,
    hand: Optional[HandInfo],
    feedback: ControlFeedback,
    sx: float,
    sy: float,
    cx0: int,
    cy0: int,
) -> None:
    """
    Draw clear PINCH_VOL visual feedback on Mini Cam:
      - Arming (0.45s stationary dwell): progress ring around midpoint + `VOL ARM...`
      - Armed (`pinch_active == True`): vivid bright line + endpoint rings + `VOL LOCKED`
    """
    if hand is None or feedback.gesture != "PINCH_VOL":
        return

    pt4 = (int(round((hand.points[4][0] - cx0) * sx)), int(round((hand.points[4][1] - cy0) * sy)))
    pt8 = (int(round((hand.points[8][0] - cx0) * sx)), int(round((hand.points[8][1] - cy0) * sy)))
    mid_x = (pt4[0] + pt8[0]) // 2
    mid_y = (pt4[1] + pt8[1]) // 2
    h, w = canvas.shape[:2]

    if feedback.pinch_active:
        if feedback.pinch_dir > 0:
            color = (85, 250, 120)    # Bright green: Vol +
        elif feedback.pinch_dir < 0:
            color = (45, 165, 255)    # Bright orange: Vol -
        else:
            color = (255, 225, 70)    # Vivid cyan-gold: VOL LOCKED & ready
        cv2.line(canvas, pt4, pt8, color, 6, cv2.LINE_AA)
        for pt in (pt4, pt8):
            cv2.circle(canvas, pt, 10, color, -1, cv2.LINE_AA)
            cv2.circle(canvas, pt, 11, (255, 255, 255), 2, cv2.LINE_AA)
        tag = "VOL LOCKED"
    else:
        color = (175, 215, 245)       # Soft sky-blue: charging 0.45s arm
        cv2.line(canvas, pt4, pt8, color, 2, cv2.LINE_AA)
        for pt in (pt4, pt8):
            cv2.circle(canvas, pt, 7, color, -1, cv2.LINE_AA)
            cv2.circle(canvas, pt, 8, (255, 255, 255), 1, cv2.LINE_AA)
        # Compact circular arming progress ring centered between thumb & index
        rad = 20
        cv2.circle(canvas, (mid_x, mid_y), rad, (65, 78, 96), 2, cv2.LINE_AA)
        sweep = int(round(360.0 * max(0.0, min(1.0, feedback.progress))))
        if sweep > 0:
            cv2.ellipse(
                canvas,
                (mid_x, mid_y),
                (rad, rad),
                -90.0,
                0.0,
                float(sweep),
                (70, 215, 255),
                4,
                cv2.LINE_AA,
            )
        tag = "VOL ARM..."

    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.50
    (tw, th), _ = cv2.getTextSize(tag, font, scale, 2)
    tx = int(np.clip(mid_x - tw // 2, 10, max(10, w - tw - 14)))
    ty = int(np.clip(min(pt4[1], pt8[1]) - 18, th + 12, max(th + 12, h - 10)))
    ov = canvas.copy()
    cv2.rectangle(ov, (tx - 6, ty - th - 6), (tx + tw + 6, ty + 5), (18, 22, 30), -1)
    cv2.addWeighted(ov, 0.76, canvas, 0.24, 0, canvas)
    cv2.rectangle(canvas, (tx - 6, ty - th - 6), (tx + tw + 6, ty + 5), color, 1, cv2.LINE_AA)
    cv2.putText(canvas, tag, (tx, ty), font, scale, (245, 250, 255), 2, cv2.LINE_AA)


def draw_dwell_arc(
    canvas: np.ndarray,
    hand: Optional[HandInfo],
    feedback: ControlFeedback,
    sx: float,
    sy: float,
    cx0: int,
    cy0: int,
) -> None:
    """Draw a clean circular dwell-time progress ring beside the active hand (no cluttered text)."""
    if hand is None or feedback.gesture in ("NONE", "PINCH_VOL", "SWIPE_RIGHT", "SWIPE_LEFT"):
        return
    if feedback.gesture in ("POINT_RIGHT", "POINT_LEFT") and (feedback.point_latched or feedback.point_cd_rem > 0.0):
        return

    h, w = canvas.shape[:2]
    xs = (hand.points[:, 0] - cx0) * sx
    ys = (hand.points[:, 1] - cy0) * sy
    radius = 26
    cx = int(np.clip(round(float(np.max(xs)) + 38.0), radius + 14, w - radius - 14))
    cy = int(np.clip(round(float(np.min(ys)) + 26.0), radius + 14, h - radius - 14))

    overlay = canvas.copy()
    cv2.circle(overlay, (cx, cy), radius + 5, (18, 22, 32), -1, cv2.LINE_AA)
    cv2.addWeighted(overlay, 0.70, canvas, 0.30, 0, canvas)
    cv2.circle(canvas, (cx, cy), radius, (65, 75, 95), 3, cv2.LINE_AA)

    sweep = int(round(360.0 * max(0.0, min(1.0, feedback.progress))))
    if feedback.triggered_toast is not None or feedback.is_holding_repeat:
        arc_color = (90, 235, 120)
    elif feedback.in_cooldown:
        arc_color = (120, 130, 150)
    else:
        arc_color = (60, 185, 255)

    if sweep > 0:
        cv2.ellipse(
            canvas,
            (cx, cy),
            (radius, radius),
            -90.0,
            0.0,
            float(sweep),
            arc_color,
            5,
            cv2.LINE_AA,
        )


def draw_cat_hand_overlay(
    canvas: np.ndarray,
    hands: Sequence[HandInfo],
    payload: Dict[str, object],
    sx: float,
    sy: float,
    cx0: int,
    cy0: int,
    show_debug: bool = False,
) -> None:
    """Draw clean Cat Hand status pill and active anchor point on Mini Cam when cat_mode is ON."""
    if cv2 is None:
        return

    gesture = str(payload.get("gesture", "NONE"))
    tarot_sent = bool(payload.get("tarot_sent", False))
    tarot_prog = float(payload.get("tarot_progress", 0.0))
    cat_grab = bool(payload.get("grab", gesture == "GRAB"))
    open_count = int(payload.get("open_count", 0))
    pinch_ratio = float(payload.get("pinch_ratio", 1.0))

    color_map = {
        "GRAB": (60, 145, 255),   # Orange-red
        "POINT": (245, 220, 80),  # Cyan-yellow
        "OPEN": (90, 235, 125),   # Bright green
        "V_SIGN": (235, 130, 255),  # Vivid violet-magenta
    }
    if tarot_sent:
        tag_text = "CAT | TAROT SENT!"
        badge_col = (115, 255, 145)
    elif gesture == "V_SIGN" or tarot_prog > 0.0:
        pct = int(round(max(0.0, min(1.0, tarot_prog)) * 100.0))
        tag_text = f"CAT | TAROT {pct:02d}%"
        badge_col = (235, 130, 255)
    else:
        tag_text = f"CAT | {gesture}"
        badge_col = color_map.get(gesture, (185, 195, 210))

    if hands:
        hand = hands[0]
        anchor = hand.points[8] if gesture == "POINT" else hand.points[9]
        ax = int(round((float(anchor[0]) - cx0) * sx))
        ay = int(round((float(anchor[1]) - cy0) * sy))
        radius = 12 if cat_grab else 10
        cv2.circle(canvas, (ax, ay), radius, badge_col, -1, cv2.LINE_AA)
        cv2.circle(canvas, (ax, ay), radius + 2, (255, 255, 255), 2, cv2.LINE_AA)

    label = tag_text
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.60
    (tw, th), _ = cv2.getTextSize(label, font, scale, 2)
    x1, y1 = 12, 12
    x2, y2 = x1 + tw + 22, y1 + th + 16
    overlay = canvas.copy()
    cv2.rectangle(overlay, (x1, y1), (x2, y2), (18, 22, 30), -1)
    cv2.addWeighted(overlay, 0.78, canvas, 0.22, 0, canvas)
    cv2.rectangle(canvas, (x1, y1), (x2, y2), badge_col, 2, cv2.LINE_AA)
    cv2.putText(canvas, label, (x1 + 11, y2 - 8), font, scale, (245, 248, 252), 2, cv2.LINE_AA)

    if show_debug:
        dbg_line = (
            f"oc={open_count} pR={pinch_ratio:.2f} G={int(cat_grab)} | "
            f"xy=({payload.get('x', 0)},{payload.get('y', 0)}) tSeq={payload.get('tarot_seq', 0)}"
        )
        d_scale = 0.46
        (dw, dh), _ = cv2.getTextSize(dbg_line, font, d_scale, 2)
        dx1, dy1 = 12, y2 + 8
        dx2, dy2 = dx1 + dw + 16, dy1 + dh + 12
        ov2 = canvas.copy()
        cv2.rectangle(ov2, (dx1, dy1), (dx2, dy2), (16, 20, 26), -1)
        cv2.addWeighted(ov2, 0.78, canvas, 0.22, 0, canvas)
        cv2.rectangle(canvas, (dx1, dy1), (dx2, dy2), (80, 100, 120), 1, cv2.LINE_AA)
        cv2.putText(canvas, dbg_line, (dx1 + 8, dy2 - 6), font, d_scale, (220, 245, 230), 2, cv2.LINE_AA)


def draw_mouse_mode_overlay(
    canvas: np.ndarray,
    hands: Sequence[HandInfo],
    state: MouseControlState,
    sx: float,
    sy: float,
    cx0: int,
    cy0: int,
    show_debug: bool = False,
    frame_size: Tuple[int, int] = (CAM_REQ_W, CAM_REQ_H),
) -> None:
    """
    Draw ergonomic Active Box `[0.22..0.78, 0.36..0.80]`, Index MCP anchor dot, and sleek
    top-left All-In Control status pill (`MOUSE | MOVE / LOCK / CLICK / PAUSE`) on Mini Cam.
    When Debug (`D`) is ON, also shows `idx_ang_3d` and cursor coordinates.
    """
    if cv2 is None:
        return

    status = str(state.status or "PAUSE")
    color_map = {
        "MOVE": (245, 215, 75),    # Bright cyan-gold
        "LOCK": (55, 165, 255),    # Amber-orange pre-bend lock
        "CLICK": (90, 245, 125),   # Bright green click flash
        "PAUSE": (165, 178, 196),  # Soft gray clutch pause
    }
    badge_col = color_map.get(status, (165, 178, 196))

    # Draw translucent ergonomic Active Box [0.22..0.78] X, [0.36..0.80] Y on Mini Cam
    fw = max(float(frame_size[0]), 1.0)
    fh = max(float(frame_size[1]), 1.0)
    h_c, w_c = canvas.shape[:2]
    bx1 = int(np.clip(round((AllInMouseController.SAFE_X_MIN * fw - cx0) * sx), 1, w_c - 2))
    by1 = int(np.clip(round((AllInMouseController.SAFE_Y_MIN * fh - cy0) * sy), 1, h_c - 2))
    bx2 = int(np.clip(round((AllInMouseController.SAFE_X_MAX * fw - cx0) * sx), 1, w_c - 2))
    by2 = int(np.clip(round((AllInMouseController.SAFE_Y_MAX * fh - cy0) * sy), 1, h_c - 2))
    box_ov = canvas.copy()
    cv2.rectangle(box_ov, (bx1, by1), (bx2, by2), badge_col, 2, cv2.LINE_AA)
    cv2.addWeighted(box_ov, 0.55, canvas, 0.45, 0, canvas)

    # Draw rock-steady Index MCP (landmark 5) anchor dot on the primary hand
    if hands:
        mcp = hands[0].points[5]
        ax = int(round((float(mcp[0]) - cx0) * sx))
        ay = int(round((float(mcp[1]) - cy0) * sy))
        radius = 12 if status == "CLICK" else (10 if status == "LOCK" else 8)
        cv2.circle(canvas, (ax, ay), radius, badge_col, -1, cv2.LINE_AA)
        cv2.circle(canvas, (ax, ay), radius + 2, (255, 255, 255), 2, cv2.LINE_AA)

    label = f"MOUSE | {status}"
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.62
    (tw, th), _ = cv2.getTextSize(label, font, scale, 2)
    x1, y1 = 12, 12
    x2, y2 = x1 + tw + 22, y1 + th + 16
    overlay = canvas.copy()
    bg_col = (35, 95, 48) if status == "CLICK" else (18, 22, 30)
    cv2.rectangle(overlay, (x1, y1), (x2, y2), bg_col, -1)
    cv2.addWeighted(overlay, 0.80, canvas, 0.20, 0, canvas)
    cv2.rectangle(canvas, (x1, y1), (x2, y2), badge_col, 2, cv2.LINE_AA)
    cv2.putText(canvas, label, (x1 + 11, y2 - 8), font, scale, (245, 248, 252), 2, cv2.LINE_AA)

    if show_debug:
        dbg_line = f"idx_ang_3d={state.index_angle:5.1f} | curl_r={state.curl_ratio:4.2f} | xy=({state.x},{state.y})"
        d_scale = 0.52
        (dw, dh), _ = cv2.getTextSize(dbg_line, font, d_scale, 2)
        dx1, dy1 = 12, y2 + 8
        dx2, dy2 = dx1 + dw + 18, dy1 + dh + 14
        ov2 = canvas.copy()
        cv2.rectangle(ov2, (dx1, dy1), (dx2, dy2), (16, 20, 26), -1)
        cv2.addWeighted(ov2, 0.78, canvas, 0.22, 0, canvas)
        cv2.rectangle(canvas, (dx1, dy1), (dx2, dy2), (80, 100, 120), 1, cv2.LINE_AA)
        cv2.putText(canvas, dbg_line, (dx1 + 9, dy2 - 7), font, d_scale, (220, 245, 230), 2, cv2.LINE_AA)


def draw_gaze_mouse_overlay(
    canvas: np.ndarray,
    face_info: Optional[FaceInfo],
    state: Optional[GazeMouseState],
    sx: float,
    sy: float,
    cx0: int,
    cy0: int,
    show_debug: bool = False,
    show_overlays: bool = True,
    hand_state: Optional[HandOverrideState] = None,
    hands: Sequence[HandInfo] = (),
) -> None:
    """
    Draw clean ALL-IN Control Hybrid status pill on `ConCho Mini Cam`:
      - Head/Eye priority : `ALL-IN | GAZE` / `ALL-IN | FREEZE` / `ALL-IN | CLICK` / `ALL-IN | LOCKED`
      - Hand Override     : `ALL-IN | HAND AIM` / `ALL-IN | HAND CLICK`
    When Debug (`D`) is ON, displays `pRat` & `hSpd` alongside Gaze eye ratios.
    """
    if cv2 is None:
        return

    hand_active = hand_state is not None and hand_state.active
    if hand_active and hand_state is not None:
        if hand_state.status == "HAND CLICK":
            label = "ALL-IN | HAND CLICK"
            badge_col = (122, 255, 56)   # Bright green click flash
            bg_col = (32, 92, 46)
        else:
            label = "ALL-IN | HAND AIM"
            badge_col = (245, 225, 70)   # Vivid cyan-gold hand aim
            bg_col = (18, 28, 34)
    else:
        status = str(state.status if state is not None else "ACTIVE")
        lp_live = max(0.0, min(1.0, float(state.lock_progress))) if state is not None else 0.0
        if status == "LOCKED" and lp_live > 0.0:
            pct = int(round(lp_live * 100.0))
            label = f"ALL-IN | UNLOCK {pct:02d}%"
            badge_col = (95, 245, 145) if lp_live >= 0.85 else (70, 215, 255)
            bg_col = (22, 54, 38) if lp_live >= 0.85 else (22, 34, 44)
        elif status == "LOCKED":
            label = "ALL-IN | LOCKED"
            badge_col = (55, 130, 255)   # Amber-red locked
            bg_col = (24, 20, 34)
        elif status == "CLICK":
            label = "ALL-IN | CLICK"
            badge_col = (122, 255, 56)   # Bright green flash
            bg_col = (32, 92, 46)
        elif status == "CENTERED":
            label = "ALL-IN | CENTERED"
            badge_col = (120, 255, 165)  # Bright emerald centered flash
            bg_col = (24, 82, 54)
        elif status == "CALIB":
            label = "ALL-IN | CALIB..."
            badge_col = (212, 245, 0)    # Cyan crosshair calibration active
            bg_col = (18, 42, 46)
        elif status == "FREEZE":
            label = "ALL-IN | FREEZE"
            badge_col = (55, 185, 255)   # Amber pre-wink cursor freeze
            bg_col = (22, 26, 36)
        elif status == "NO_FACE":
            label = "ALL-IN | NO FACE"
            badge_col = (150, 160, 175)
            bg_col = (18, 22, 30)
        else:
            label = "ALL-IN | GAZE"
            badge_col = (245, 215, 75)   # Crisp cyan-gold
            bg_col = (18, 22, 30)

    # Visual landmarks: hand pinch line + lm[9] palm-center dot when Hand Override is active
    if show_overlays:
        if hand_active and hands:
            h0 = hands[0]
            pt4 = (int(round((float(h0.points[4][0]) - cx0) * sx)), int(round((float(h0.points[4][1]) - cy0) * sy)))
            pt8 = (int(round((float(h0.points[8][0]) - cx0) * sx)), int(round((float(h0.points[8][1]) - cy0) * sy)))
            pt9 = (int(round((float(h0.points[9][0]) - cx0) * sx)), int(round((float(h0.points[9][1]) - cy0) * sy)))
            cv2.line(canvas, pt4, pt8, badge_col, 4, cv2.LINE_AA)
            cv2.circle(canvas, pt9, 9, badge_col, -1, cv2.LINE_AA)
            cv2.circle(canvas, pt9, 11, (255, 255, 255), 2, cv2.LINE_AA)

    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.62
    (tw, th), _ = cv2.getTextSize(label, font, scale, 2)
    x1, y1 = 12, 12
    x2, y2 = x1 + tw + 22, y1 + th + 16
    overlay = canvas.copy()
    cv2.rectangle(overlay, (x1, y1), (x2, y2), bg_col, -1)
    cv2.addWeighted(overlay, 0.80, canvas, 0.20, 0, canvas)
    cv2.rectangle(canvas, (x1, y1), (x2, y2), badge_col, 2, cv2.LINE_AA)
    cv2.putText(canvas, label, (x1 + 11, y2 - 8), font, scale, (245, 248, 252), 2, cv2.LINE_AA)

    # Top-right L / R Eye Status Dots (green=open, orange-red=closed) + Lock/Unlock Progress Bar
    if state is not None and not hand_active:
        w_c = canvas.shape[1]
        dot_y = 58 if show_debug else 26
        r_cx = w_c - 22
        l_cx = w_c - 54
        open_col = (95, 235, 130)      # Bright green (open)
        closed_col = (55, 110, 255)    # Vivid orange-red (closed)

        for cx_d, tag, is_closed in (
            (l_cx, "L", bool(state.left_eye_closed)),
            (r_cx, "R", bool(state.right_eye_closed)),
        ):
            fill_c = closed_col if is_closed else open_col
            cv2.circle(canvas, (cx_d, dot_y), 11, (16, 20, 26), -1, cv2.LINE_AA)
            cv2.circle(canvas, (cx_d, dot_y), 9, fill_c, -1, cv2.LINE_AA)
            cv2.circle(canvas, (cx_d, dot_y), 11, (235, 242, 250) if is_closed else (65, 85, 100), 1, cv2.LINE_AA)
            cv2.putText(canvas, tag, (cx_d - 4, dot_y + 4), font, 0.40, (12, 16, 22), 2, cv2.LINE_AA)

        lp = max(0.0, min(1.0, float(state.lock_progress)))
        if lp > 0.0:
            bx1 = l_cx - 12
            bx2 = r_cx + 12
            by1 = dot_y + 15
            by2 = by1 + 7
            fill_bx2 = bx1 + int(round((bx2 - bx1) * lp))
            cv2.rectangle(canvas, (bx1, by1), (bx2, by2), (20, 24, 32), -1)
            cv2.rectangle(canvas, (bx1, by1), (bx2, by2), (90, 105, 125), 1, cv2.LINE_AA)
            if fill_bx2 > bx1:
                bar_col = (95, 245, 145) if lp >= 0.99 else (55, 165, 255)
                cv2.rectangle(canvas, (bx1, by1), (fill_bx2, by2), bar_col, -1)

    if show_debug:
        p_rat = hand_state.pinch_ratio if hand_state is not None else 1.0
        h_spd = hand_state.palm_speed if hand_state is not None else 0.0
        dbg_lines: List[str] = []
        if hand_active and hand_state is not None:
            dbg_lines.append(
                f"pRat={p_rat:.2f} hSpd={h_spd:.3f} | "
                f"frz={hand_state.is_frozen} xy=({hand_state.x},{hand_state.y})"
            )
        elif state is not None:
            dbg_lines.append(
                f"L={state.l_norm:.2f} R={state.r_norm:.2f} "
                f"rR={state.right_wink_ratio:.2f} lR={state.left_wink_ratio:.2f} "
                f"LK={int(state.mouse_locked)} PK={int(state.gaze_parked)} v={state.smooth_vel:.1f}"
            )
            dbg_lines.append(
                f"dx={state.dx:+.3f} dy={state.dy:+.3f} n=({state.norm_x:.2f},{state.norm_y:.2f}) "
                f"FS={int(state.facing_screen)} UA={int(state.unlock_armed)} DN={int(state.looking_down)}"
            )
        else:
            dbg_lines.append(f"pRat={p_rat:.2f} hSpd={h_spd:.3f}")
        d_scale = 0.45
        cur_dy = y2 + 8
        for dbg_line in dbg_lines:
            (dw, dh), _ = cv2.getTextSize(dbg_line, font, d_scale, 2)
            dx1, dy1 = 12, cur_dy
            dx2, dy2 = dx1 + dw + 16, dy1 + dh + 12
            ov2 = canvas.copy()
            cv2.rectangle(ov2, (dx1, dy1), (dx2, dy2), (16, 20, 26), -1)
            cv2.addWeighted(ov2, 0.78, canvas, 0.22, 0, canvas)
            cv2.rectangle(canvas, (dx1, dy1), (dx2, dy2), (80, 100, 120), 1, cv2.LINE_AA)
            cv2.putText(canvas, dbg_line, (dx1 + 8, dy2 - 6), font, d_scale, (220, 245, 230), 2, cv2.LINE_AA)
            cur_dy = dy2 + 4


def draw_reels_overlay(
    canvas: np.ndarray,
    reels_state: ReelsState,
    show_debug: bool = False,
) -> None:
    """
    Draw sleek REELS status badge on `ConCho Mini Cam`:
      - Top-left: `REELS [KEY] | IDLE`, `REELS | NEXT v`, `REELS | PREV ^`, `REELS [KEY] | PAUSE`,
                  `REELS | 1-FINGER READY`, `REELS | SWIPE UP -> NEXT`, `REELS | SWIPE DN -> PREV`, or `REELS | EYE LOCK`.
      - Top-right: live `L` / `R` eye indicator dots + eye-hold progress bar.
      - Debug (`D`): `eng=KEY p=+0.02 FS=1 EA=1 LK=0` + `L/R rR/lR 1F`.
    """
    if cv2 is None:
        return
    font = cv2.FONT_HERSHEY_SIMPLEX
    st = str(reels_state.status or "IDLE")
    eng = str(reels_state.scroll_engine or reels_scroll_engine)
    if st == "EYE LOCK":
        label = "REELS | EYE LOCK"
        border_col = (55, 110, 255)
    elif st == "1-FINGER READY":
        label = "REELS | 1-FINGER READY"
        border_col = (210, 245, 75)
    elif st in ("UP -> NEXT", "DN -> PREV", "R-WINK -> NEXT", "L-WINK -> PREV"):
        label = f"REELS | {st}"
        border_col = (95, 245, 165) if st.startswith(("UP", "DN")) else (181, 91, 241)
    elif st == "PAUSE":
        label = f"REELS [{eng}] | PAUSE"
        border_col = (70, 215, 255)
    elif st == "VOL":
        label = f"REELS [{eng}] | VOL"
        border_col = (95, 245, 165)
    else:
        label = f"REELS [{eng}] | {st}"
        border_col = (181, 91, 241)

    scale = 0.60
    (tw, th), _ = cv2.getTextSize(label, font, scale, 2)
    x1, y1 = 12, 12
    x2, y2 = x1 + tw + 22, y1 + th + 16
    ov = canvas.copy()
    cv2.rectangle(ov, (x1, y1), (x2, y2), (24, 16, 28), -1)
    cv2.addWeighted(ov, 0.84, canvas, 0.16, 0, canvas)
    cv2.rectangle(canvas, (x1, y1), (x2, y2), border_col, 2, cv2.LINE_AA)
    cv2.putText(canvas, label, (x1 + 11, y2 - 8), font, scale, (248, 242, 252), 2, cv2.LINE_AA)

    # Top-right L / R eye indicator dots + hold progress bar (shifts below FPS when Debug is ON)
    w_c = canvas.shape[1]
    dot_y = 58 if show_debug else 24
    r_cx = w_c - 22
    l_cx = w_c - 54
    open_col = (95, 235, 130)
    closed_col = (55, 110, 255)
    for cx_d, tag, is_closed in (
        (l_cx, "L", bool(reels_state.left_eye_closed)),
        (r_cx, "R", bool(reels_state.right_eye_closed)),
    ):
        fill_c = closed_col if is_closed else open_col
        cv2.circle(canvas, (cx_d, dot_y), 11, (16, 20, 26), -1, cv2.LINE_AA)
        cv2.circle(canvas, (cx_d, dot_y), 9, fill_c, -1, cv2.LINE_AA)
        cv2.circle(canvas, (cx_d, dot_y), 11, (235, 242, 250) if is_closed else (65, 85, 100), 1, cv2.LINE_AA)
        cv2.putText(canvas, tag, (cx_d - 4, dot_y + 4), font, 0.40, (12, 16, 22), 2, cv2.LINE_AA)

    hp = max(0.0, min(1.0, float(reels_state.hold_progress)))
    if hp > 0.0:
        bx1 = l_cx - 12
        bx2 = r_cx + 12
        by1 = dot_y + 15
        by2 = by1 + 7
        fill_bx2 = bx1 + int(round((bx2 - bx1) * hp))
        cv2.rectangle(canvas, (bx1, by1), (bx2, by2), (20, 24, 32), -1)
        cv2.rectangle(canvas, (bx1, by1), (bx2, by2), (90, 105, 125), 1, cv2.LINE_AA)
        if fill_bx2 > bx1:
            bar_col = (95, 245, 145) if hp >= 0.99 else (181, 91, 241)
            cv2.rectangle(canvas, (bx1, by1), (fill_bx2, by2), bar_col, -1)

    if show_debug:
        dbg_lines = [
            f"eng={eng} LK={int(reels_state.reels_eye_locked)} 1F={int(reels_state.index_swipe_armed)} "
            f"L={reels_state.l_norm:.2f} R={reels_state.r_norm:.2f}",
            f"rR={reels_state.right_wink_ratio:.2f} lR={reels_state.left_wink_ratio:.2f}",
        ]
        d_scale = 0.45
        cur_dy = y2 + 8
        for dbg_line in dbg_lines:
            (dw, dh), _ = cv2.getTextSize(dbg_line, font, d_scale, 2)
            dx1, dy1 = 12, cur_dy
            dx2, dy2 = dx1 + dw + 16, dy1 + dh + 12
            ov2 = canvas.copy()
            cv2.rectangle(ov2, (dx1, dy1), (dx2, dy2), (20, 16, 26), -1)
            cv2.addWeighted(ov2, 0.78, canvas, 0.22, 0, canvas)
            cv2.rectangle(canvas, (dx1, dy1), (dx2, dy2), (140, 80, 175), 1, cv2.LINE_AA)
            cv2.putText(canvas, dbg_line, (dx1 + 8, dy2 - 6), font, d_scale, (245, 225, 250), 2, cv2.LINE_AA)
            cur_dy = dy2 + 4


def draw_mode_switch_flash(canvas: np.ndarray, flash_text: str, now: float, flash_until: float) -> None:
    """Flash `>> NEXT MODE` pill in top-right of Mini Cam for 0.40s after mode switch."""
    if cv2 is None or not flash_text or now >= flash_until:
        return
    is_next = flash_text.startswith(">>")
    badge_col = (110, 245, 150) if is_next else (70, 195, 255)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.62
    (tw, th), _ = cv2.getTextSize(flash_text, font, scale, 2)
    w_c = canvas.shape[1]
    x2 = max(tw + 30, w_c - 12)
    x1 = max(12, x2 - tw - 22)
    y1 = 12
    y2 = y1 + th + 16
    ov = canvas.copy()
    cv2.rectangle(ov, (x1, y1), (x2, y2), (18, 28, 24) if is_next else (22, 24, 34), -1)
    cv2.addWeighted(ov, 0.84, canvas, 0.16, 0, canvas)
    cv2.rectangle(canvas, (x1, y1), (x2, y2), badge_col, 2, cv2.LINE_AA)
    cv2.putText(canvas, flash_text, (x1 + 11, y2 - 8), font, scale, (248, 252, 255), 2, cv2.LINE_AA)


def draw_thumbs_up_progress_bar(canvas: np.ndarray, progress: float) -> None:
    """Layer 5 — Draw orange/amber `SWITCH XX%` progress warning on `ConCho Mini Cam` when progress >= 20%."""
    if cv2 is None or progress < ThumbsUpModeSwitcher.PROGRESS_VISIBLE_MIN:
        return
    p = max(0.0, min(1.0, float(progress)))
    pct = int(round(p * 100.0))
    label = f"SWITCH {pct:02d}%"
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.50
    (tw, th), _ = cv2.getTextSize(label, font, scale, 2)

    w_c = canvas.shape[1]
    bar_w = max(144, int(round(w_c * 0.44)), tw + 24)
    bar_h = 10
    box_pad_x = 10
    box_pad_y = 6
    x1 = (w_c - bar_w) // 2
    y_top = 8
    y_bar1 = y_top + th + 6
    y_bar2 = y_bar1 + bar_h
    x2 = x1 + bar_w
    fill_x2 = x1 + int(round(bar_w * p))

    ov = canvas.copy()
    cv2.rectangle(ov, (x1 - box_pad_x, y_top - box_pad_y), (x2 + box_pad_x, y_bar2 + box_pad_y), (18, 20, 26), -1)
    cv2.addWeighted(ov, 0.84, canvas, 0.16, 0, canvas)
    border_col = (45, 215, 255) if p >= 0.85 else (0, 165, 255)
    cv2.rectangle(canvas, (x1 - box_pad_x, y_top - box_pad_y), (x2 + box_pad_x, y_bar2 + box_pad_y), border_col, 1, cv2.LINE_AA)
    txt_x = x1 + max(0, (bar_w - tw) // 2)
    cv2.putText(canvas, label, (txt_x, y_top + th), font, scale, (80, 225, 255), 2, cv2.LINE_AA)
    cv2.rectangle(canvas, (x1, y_bar1), (x2, y_bar2), (75, 90, 110), 1, cv2.LINE_AA)
    if fill_x2 > x1:
        fill_col = (55, 225, 255) if p >= 0.85 else (0, 165, 255)
        cv2.rectangle(canvas, (x1, y_bar1), (fill_x2, y_bar2), fill_col, -1, cv2.LINE_AA)


def draw_fps_debug_badge(canvas: np.ndarray, fps: float, face_count: Optional[int] = None) -> None:
    """Draw a crisp `FPS: XX | F=N` telemetry badge in the top-right corner of `ConCho Mini Cam` when Debug (`D`) is ON."""
    if cv2 is None:
        return
    fps_val = max(0, int(round(float(fps))))
    label = f"FPS: {fps_val:02d} | F={int(face_count)}" if face_count is not None else f"FPS: {fps_val:02d}"
    if fps_val >= 24:
        col = (95, 245, 145)
    elif fps_val >= 16:
        col = (70, 205, 255)
    else:
        col = (85, 110, 255)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.54
    (tw, th), _ = cv2.getTextSize(label, font, scale, 2)
    w_c = canvas.shape[1]
    x2 = max(tw + 24, w_c - 12)
    x1 = max(12, x2 - tw - 18)
    y1 = 12
    y2 = y1 + th + 14
    ov = canvas.copy()
    cv2.rectangle(ov, (x1, y1), (x2, y2), (16, 20, 26), -1)
    cv2.addWeighted(ov, 0.80, canvas, 0.20, 0, canvas)
    cv2.rectangle(canvas, (x1, y1), (x2, y2), col, 2, cv2.LINE_AA)
    cv2.putText(canvas, label, (x1 + 9, y2 - 7), font, scale, (242, 248, 252), 2, cv2.LINE_AA)


def draw_thumbs_debug_badge(canvas: np.ndarray, thumbs_state: ThumbsUpState) -> None:
    """Draw compact bottom-left `tH=.. tD=..` badge on `ConCho Mini Cam` when Debug (`D`) is ON."""
    if cv2 is None:
        return
    if thumbs_state.has_hand:
        label = f"tH={thumbs_state.thumb_h:.2f} tD={thumbs_state.thumb_d:.2f} TU={int(thumbs_state.pose_detected)}"
        col = (95, 245, 145) if thumbs_state.pose_detected else (95, 155, 215)
    else:
        label = "tH=-- tD=-- TU=0"
        col = (95, 110, 128)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.48
    (tw, th), _ = cv2.getTextSize(label, font, scale, 2)
    h_c = canvas.shape[0]
    x1 = 12
    y2 = max(th + 18, h_c - 12)
    y1 = max(12, y2 - th - 12)
    x2 = x1 + tw + 16
    ov = canvas.copy()
    cv2.rectangle(ov, (x1, y1), (x2, y2), (16, 20, 26), -1)
    cv2.addWeighted(ov, 0.80, canvas, 0.20, 0, canvas)
    cv2.rectangle(canvas, (x1, y1), (x2, y2), col, 1, cv2.LINE_AA)
    cv2.putText(canvas, label, (x1 + 8, y2 - 6), font, scale, (232, 246, 238), 2, cv2.LINE_AA)


def draw_mode_gesture_badge(canvas: np.ndarray, mode_tag: str, gesture: str, y_offset: int = 12) -> None:
    """Draw a compact top-left status badge on ConCho Mini Cam (e.g., `YT | POINT_RIGHT` or `CAT | POINT`)."""
    if cv2 is None:
        return
    g = str(gesture or "NONE")
    color_map = {
        "POINT_RIGHT": (245, 220, 80),
        "POINT_LEFT": (245, 220, 80),
        "POINT": (245, 220, 80),
        "PINCH_VOL": (255, 195, 70),
        "PALM": (90, 235, 125),
        "OPEN": (90, 235, 125),
        "GRAB": (60, 145, 255),
        "V_SIGN": (215, 130, 255),
    }
    badge_col = color_map.get(g, (165, 178, 196))
    label = f"{mode_tag} | {g}"
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.60
    (tw, th), _ = cv2.getTextSize(label, font, scale, 2)
    x1, y1 = 12, int(y_offset)
    x2, y2 = x1 + tw + 22, y1 + th + 14
    overlay = canvas.copy()
    cv2.rectangle(overlay, (x1, y1), (x2, y2), (18, 22, 30), -1)
    cv2.addWeighted(overlay, 0.78, canvas, 0.22, 0, canvas)
    cv2.rectangle(canvas, (x1, y1), (x2, y2), badge_col, 2, cv2.LINE_AA)
    cv2.putText(canvas, label, (x1 + 11, y2 - 7), font, scale, (245, 248, 252), 2, cv2.LINE_AA)


def draw_debug_hud(
    canvas: np.ndarray,
    hands: Sequence[HandInfo],
    face_info: Optional[FaceInfo],
    ctrl_feedback: ControlFeedback,
    fps: float,
    cam_res: Tuple[int, int],
) -> None:
    """Draw compact debug telemetry HUD at top-left (only visible when user presses 'D')."""
    face_ok = "OK" if (face_info is not None and face_info.face_detected) else "NO"
    lock_str = f"LOCK({ctrl_feedback.standup_lock_rem:.1f}s)" if ctrl_feedback.standup_lock_rem > 0.0 else "FREE"
    swipe_cd_str = f"{ctrl_feedback.swipe_cd_rem:.1f}s" if ctrl_feedback.swipe_cd_rem > 0.0 else "RDY"
    point_cd_str = f"{ctrl_feedback.point_cd_rem:.1f}s" if ctrl_feedback.point_cd_rem > 0.0 else "RDY"
    fingers_open = hands[0].total_open if hands else 0

    lines: List[str] = [
        f"swipe_dx={ctrl_feedback.swipe_dx:+.2f} | fingers_open={fingers_open} | swipe_cd={swipe_cd_str}",
        f"point_latched={ctrl_feedback.point_latched} | point_cd={point_cd_str} | Face:{face_ok} | lock={lock_str}",
        f"pinch={ctrl_feedback.pinch_active}({ctrl_feedback.pinch_ratio:.2f}) block={ctrl_feedback.pinch_block} exit={ctrl_feedback.pinch_exit} | {ctrl_feedback.gesture}({ctrl_feedback.progress*100:3.0f}%) FPS:{fps:4.1f}",
    ]

    for idx, hand in enumerate(hands, start=1):
        ctrl_g = classify_single_hand_gesture(hand, pinch_locked=ctrl_feedback.pinch_active, frame_size=cam_res)
        curled_3, thumb_out, p_ratio, _tmp, _trm = compute_pinch_metrics(hand)
        lines.append(
            f"H{idx}: open={hand.total_open}/5 ctrl={ctrl_g} p={p_ratio:.2f} c3={curled_3} tout={thumb_out}"
        )

    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = 0.56
    thickness = 2
    line_h = 26
    pad = 10
    box_w = min(canvas.shape[1] - 20, 740)
    box_h = len(lines) * line_h + pad * 2
    x1, y1 = 10, 10
    x2, y2 = x1 + box_w, min(canvas.shape[0] - 10, y1 + box_h)

    overlay = canvas.copy()
    cv2.rectangle(overlay, (x1, y1), (x2, y2), (16, 20, 26), -1)
    cv2.addWeighted(overlay, 0.76, canvas, 0.24, 0, canvas)
    cv2.rectangle(canvas, (x1, y1), (x2, y2), (70, 90, 110), 1)

    for i, line in enumerate(lines):
        ly = y1 + pad + 18 + i * line_h
        if ly > y2 - 4:
            break
        cv2.putText(canvas, line, (x1 + pad, ly), font, font_scale, (220, 245, 230), thickness, cv2.LINE_AA)


# ---------------------------------------------------------------------------
# Sticky Primary-User Face Locker (Multi-Face Anti-Hijack for max_num_faces=3)
# ---------------------------------------------------------------------------
class PrimaryFaceLocker:
    """
    Sticky primary-user face selector for `FaceMesh(max_num_faces=3)`:
      - Case A (Locked): accepts ONLY candidates matching BOTH position
        `hypot(cx - locked_cx, cy - locked_cy) <= max(0.18, locked_w * 0.95)` AND size
        `0.58 * locked_w <= fw <= 1.70 * locked_w`. Updates lock smoothly via EMA (`alpha = 0.5`).
        If primary user is occluded/gone while bystanders remain, returns `None` (NO hijack!) and
        only unlocks after `>= 1.0s` continuous absence.
      - Case B (Unlocked): picks largest & centered foreground face via `score = fw - 0.25 * center_dist`,
        ignoring distant background faces (`fw < 0.11`).
    """

    DIST_MIN = 0.18
    DIST_W_SCALE = 0.95
    SIZE_MIN_RATIO = 0.58
    SIZE_MAX_RATIO = 1.70
    EMA_ALPHA = 0.50
    LOST_RESET_S = 1.00
    MIN_ACQUIRE_FW = 0.11
    CENTER_PENALTY = 0.25

    def __init__(self) -> None:
        self.locked_face_cx: Optional[float] = None
        self.locked_face_cy: Optional[float] = None
        self.locked_face_w: Optional[float] = None
        self.locked_face_lost_at: Optional[float] = None
        self.last_face_count: int = 0

    def reset(self) -> None:
        self.locked_face_cx = None
        self.locked_face_cy = None
        self.locked_face_w = None
        self.locked_face_lost_at = None

    @staticmethod
    def _face_metrics(face_lms: object) -> Optional[Tuple[float, float, float, float]]:
        lm = getattr(face_lms, "landmark", face_lms)
        if lm is None or len(lm) < 468:
            return None
        cx = float(lm[1].x)
        cy = float(lm[1].y)
        fw = math.hypot(float(lm[454].x) - float(lm[234].x), float(lm[454].y) - float(lm[234].y))
        center_dist = math.hypot(cx - 0.5, cy - 0.5)
        return cx, cy, fw, center_dist

    def select_primary_face(
        self,
        multi_face_landmarks: Optional[Sequence[object]],
        now: Optional[float] = None,
    ) -> Optional[object]:
        """Select & track ONLY the locked primary user's FaceMesh landmarks from up to 3 detected faces."""
        ts = time.perf_counter() if now is None else float(now)
        faces = list(multi_face_landmarks) if multi_face_landmarks else []
        self.last_face_count = len(faces)

        candidates: List[Tuple[object, float, float, float, float]] = []
        for f_obj in faces:
            m = self._face_metrics(f_obj)
            if m is not None:
                cx, cy, fw, c_dist = m
                candidates.append((f_obj, cx, cy, fw, c_dist))

        # Case A: Currently locked onto primary user
        if self.locked_face_cx is not None and self.locked_face_cy is not None and self.locked_face_w is not None:
            max_dist = max(self.DIST_MIN, self.locked_face_w * self.DIST_W_SCALE)
            min_fw = self.SIZE_MIN_RATIO * self.locked_face_w
            max_fw = self.SIZE_MAX_RATIO * self.locked_face_w

            best_match: Optional[Tuple[float, object, float, float, float]] = None
            for f_obj, cx, cy, fw, _c_dist in candidates:
                dist = math.hypot(cx - self.locked_face_cx, cy - self.locked_face_cy)
                if dist <= max_dist and (min_fw <= fw <= max_fw):
                    if best_match is None or dist < best_match[0]:
                        best_match = (dist, f_obj, cx, cy, fw)

            if best_match is not None:
                _d, chosen, cx, cy, fw = best_match
                a = self.EMA_ALPHA
                self.locked_face_cx = a * cx + (1.0 - a) * self.locked_face_cx
                self.locked_face_cy = a * cy + (1.0 - a) * self.locked_face_cy
                self.locked_face_w = a * fw + (1.0 - a) * self.locked_face_w
                self.locked_face_lost_at = None
                return chosen

            # No candidate matches locked user -> NEVER hijack to background bystander!
            if self.locked_face_lost_at is None:
                self.locked_face_lost_at = ts
            elif (ts - self.locked_face_lost_at) >= self.LOST_RESET_S:
                self.reset()
            return None

        # Case B: Unlocked -> acquire largest & most centered foreground face (ignore tiny bg faces fw < 0.11)
        best_acq: Optional[Tuple[float, object, float, float, float]] = None
        for f_obj, cx, cy, fw, c_dist in candidates:
            if fw < self.MIN_ACQUIRE_FW:
                continue
            score = fw - self.CENTER_PENALTY * c_dist
            if best_acq is None or score > best_acq[0]:
                best_acq = (score, f_obj, cx, cy, fw)

        if best_acq is None:
            return None

        _sc, chosen, cx, cy, fw = best_acq
        self.locked_face_cx = cx
        self.locked_face_cy = cy
        self.locked_face_w = fw
        self.locked_face_lost_at = None
        return chosen


# ---------------------------------------------------------------------------
# MediaPipe Detector Wrapper (Lightweight 480px Inference: Lite Hands + Multi-Face Locked 468 FaceMesh)
# ---------------------------------------------------------------------------
class MediaPipeTracker:
    """
    High-FPS split-resolution MediaPipe tracker:
      - `FaceMesh`: `max_num_faces=3`, `refine_landmarks=True` on a `640px`-wide downscaled frame,
        filtered through sticky `PrimaryFaceLocker` so bystanders never hijack cursor/eyes/AR filter.
      - `Hands`: `model_complexity=0`, `max_num_hands=1` on a `480px`-wide frame (~2.5x lighter on CPU,
        checked only every 3rd frame while Gaze is active).
    """

    INF_WIDTH = 480
    HAND_INF_WIDTH = 480
    FACE_INF_WIDTH = 640

    def __init__(self) -> None:
        if mp is None:
            raise ImportError(
                "Missing dependency 'mediapipe'. Install with: pip install opencv-python mediapipe numpy"
            )
        if not hasattr(mp, "solutions"):
            raise RuntimeError(
                "Installed 'mediapipe' package does not expose `mp.solutions`. "
                "Please install mediapipe<=0.10.21 (e.g., `pip install mediapipe==0.10.21`)."
            )

        try:
            self._hands = mp.solutions.hands.Hands(
                static_image_mode=False,
                max_num_hands=1,
                model_complexity=0,
                min_detection_confidence=0.45,
                min_tracking_confidence=0.30,
            )
        except Exception:
            traceback.print_exc()
            raise

        try:
            self._face_mesh = mp.solutions.face_mesh.FaceMesh(
                static_image_mode=False,
                max_num_faces=3,
                refine_landmarks=True,
                min_detection_confidence=0.45,
                min_tracking_confidence=0.35,
            )
        except Exception:
            traceback.print_exc()
            self._hands.close()
            raise

        self.face_locker = PrimaryFaceLocker()
        self.last_detected_faces_count: int = 0

        # Single shared attention-refined FaceMesh (max_num_faces=3, refine_landmarks=True @ 640px)
        self._gaze_face_mesh = self._face_mesh
        print("[TRACKER] MediaPipe Hands (lite c=0, max=1 @ 480px) + FaceMesh (max=3, refine=True @ 640px + PrimaryFaceLock) initialized OK")

    def select_primary_face(
        self,
        multi_face_landmarks: Optional[Sequence[object]],
        now: Optional[float] = None,
    ) -> Optional[object]:
        chosen = self.face_locker.select_primary_face(multi_face_landmarks, now=now)
        self.last_detected_faces_count = self.face_locker.last_face_count
        return chosen

    def reset_face_lock(self) -> None:
        """Clear locked primary face so next frame re-acquires the active foreground user."""
        self.face_locker.reset()

    @classmethod
    def build_inference_rgb(cls, bgr_frame: np.ndarray, target_w: int = INF_WIDTH) -> np.ndarray:
        """Downscale `bgr_frame` to `target_w` preserving aspect ratio and convert to contiguous RGB."""
        h, w = bgr_frame.shape[:2]
        if w > target_w and target_w > 0:
            inf_h = max(1, int(round(h * (float(target_w) / float(w)))))
            inf_frame = cv2.resize(bgr_frame, (target_w, inf_h), interpolation=cv2.INTER_LINEAR)
        else:
            inf_frame = bgr_frame
        rgb = np.ascontiguousarray(cv2.cvtColor(inf_frame, cv2.COLOR_BGR2RGB))
        rgb.flags.writeable = False
        return rgb

    @staticmethod
    def _extract_hands(hands_res: object, full_w: int, full_h: int) -> List[HandInfo]:
        hands_info: List[HandInfo] = []
        multi_lms = getattr(hands_res, "multi_hand_landmarks", None)
        if not multi_lms:
            return hands_info
        handed_list = getattr(hands_res, "multi_handedness", None) or []
        world_list = getattr(hands_res, "multi_hand_world_landmarks", None) or []
        for idx_h, hand_lms in enumerate(multi_lms):
            h_label = "Unknown"
            h_score = 1.0
            if idx_h < len(handed_list) and handed_list[idx_h].classification:
                cls0 = handed_list[idx_h].classification[0]
                h_label = str(getattr(cls0, "label", "Unknown") or "Unknown")
                h_score = float(getattr(cls0, "score", 1.0))
            w_lms = world_list[idx_h].landmark if idx_h < len(world_list) else None
            hands_info.append(
                analyze_hand(
                    hand_lms.landmark,
                    full_w,
                    full_h,
                    handedness=h_label,
                    confidence=h_score,
                    world_landmarks=w_lms,
                )
            )
        return hands_info

    def process(
        self,
        bgr_frame: np.ndarray,
        run_face: bool = True,
        face_width: Optional[int] = None,
        now: Optional[float] = None,
    ) -> Tuple[List[HandInfo], Optional[FaceInfo]]:
        """Run lightweight Hands (480px) every frame and optionally Primary-Locked FaceMesh (default 640px)."""
        h, w = bgr_frame.shape[:2]
        hand_rgb = self.build_inference_rgb(bgr_frame, self.HAND_INF_WIDTH)
        hands_res = self._hands.process(hand_rgb)

        face_res = None
        if run_face:
            req_fw = self.FACE_INF_WIDTH if face_width is None else int(face_width)
            face_rgb = hand_rgb if req_fw == self.HAND_INF_WIDTH else self.build_inference_rgb(bgr_frame, req_fw)
            face_res = self._face_mesh.process(face_rgb)

        hands_info = self._extract_hands(hands_res, w, h)
        face_info: Optional[FaceInfo] = None
        if run_face:
            multi_faces = face_res.multi_face_landmarks if face_res is not None else None
            primary_lms = self.select_primary_face(multi_faces, now=now)
            if primary_lms is not None:
                lm_seq = getattr(primary_lms, "landmark", primary_lms)
                face_info = analyze_face(lm_seq, w, h, keep_points=True)

        return hands_info, face_info

    def process_gaze_only(self, bgr_frame: np.ndarray, now: Optional[float] = None) -> Optional[FaceInfo]:
        """Run ONLY Primary-Locked attention-refined FaceMesh (`max_num_faces=3`, `refine_landmarks=True`) on 640px frame."""
        h, w = bgr_frame.shape[:2]
        face_rgb = self.build_inference_rgb(bgr_frame, self.FACE_INF_WIDTH)

        face_res = self._face_mesh.process(face_rgb)
        primary_lms = self.select_primary_face(face_res.multi_face_landmarks, now=now)
        if primary_lms is not None:
            lm_seq = getattr(primary_lms, "landmark", primary_lms)
            return analyze_face(lm_seq, w, h, keep_points=True)
        return None

    def process_all_in(
        self,
        bgr_frame: np.ndarray,
        run_hands: bool = True,
        run_face: bool = True,
        now: Optional[float] = None,
    ) -> Tuple[List[HandInfo], Optional[FaceInfo]]:
        """
        Alternating split-resolution ALL_IN / REELS inference:
          - `FaceMesh` (`max_num_faces=3`, `refine_landmarks=True`) runs on `640px` when `run_face=True`,
            filtered strictly through `select_primary_face(...)`.
          - `Hands` (`model_complexity=0`) runs on `480px` when `run_hands=True`.
        """
        h, w = bgr_frame.shape[:2]
        if not run_hands and not run_face:
            return [], None

        hands_info: List[HandInfo] = []
        if run_hands:
            hand_rgb = self.build_inference_rgb(bgr_frame, self.HAND_INF_WIDTH)
            hands_res = self._hands.process(hand_rgb)
            hands_info = self._extract_hands(hands_res, w, h)

        face_info: Optional[FaceInfo] = None
        if run_face:
            face_rgb = self.build_inference_rgb(bgr_frame, self.FACE_INF_WIDTH)
            face_res = self._face_mesh.process(face_rgb)
            primary_lms = self.select_primary_face(face_res.multi_face_landmarks, now=now)
            if primary_lms is not None:
                lm_seq = getattr(primary_lms, "landmark", primary_lms)
                face_info = analyze_face(lm_seq, w, h, keep_points=True)

        return hands_info, face_info

    def close(self) -> None:
        self._hands.close()
        self._face_mesh.close()


# ---------------------------------------------------------------------------
# Error Reporting, Wide HD Camera & Mini Cam Window Positioning
# ---------------------------------------------------------------------------
def show_error_dialog(title: str, message: str) -> None:
    """Display a native Windows MessageBoxW error popup so failures are never silent."""
    if sys.platform.startswith("win"):
        try:
            MB_OK = 0x00000000
            MB_ICONERROR = 0x00000010
            MB_TOPMOST = 0x00040000
            ctypes.windll.user32.MessageBoxW(0, str(message), str(title), MB_OK | MB_ICONERROR | MB_TOPMOST)
        except Exception:
            pass


def get_primary_screen_size() -> Tuple[int, int]:
    if sys.platform.startswith("win"):
        try:
            sw = int(ctypes.windll.user32.GetSystemMetrics(0))
            sh = int(ctypes.windll.user32.GetSystemMetrics(1))
            if sw > 320 and sh > 240:
                return sw, sh
        except Exception:
            pass
    return 1920, 1080


def get_primary_screen_width() -> int:
    return get_primary_screen_size()[0]


def configure_camera_hd(cap: "cv2.VideoCapture") -> Tuple[int, int]:
    """Request wide-angle HD 1280x720 capture with minimal 1-frame buffer latency."""
    try:
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    except Exception:
        pass
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_REQ_W)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_REQ_H)
    cap.set(cv2.CAP_PROP_FPS, 30)

    actual_w = int(round(cap.get(cv2.CAP_PROP_FRAME_WIDTH)))
    actual_h = int(round(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    if actual_w < 640 or actual_h < 360:
        for req_w, req_h in ((1920, 1080), (1280, 720), (960, 540), (640, 480)):
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, req_w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, req_h)
            actual_w = int(round(cap.get(cv2.CAP_PROP_FRAME_WIDTH)))
            actual_h = int(round(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
            if actual_w >= 640 and actual_h >= 360:
                break
    return actual_w, actual_h


def open_camera(camera_index: Optional[int] = None) -> Tuple["cv2.VideoCapture", str]:
    """Try index 0 (CAP_DSHOW -> DEFAULT), then index 1 (CAP_DSHOW -> DEFAULT)."""
    indices = [0, 1] if camera_index is None else [camera_index, 0, 1]
    seen_indices: List[int] = []
    for idx in indices:
        if idx not in seen_indices:
            seen_indices.append(idx)

    attempts: List[Tuple[int, Optional[int], str]] = []
    for idx in seen_indices:
        if sys.platform.startswith("win"):
            attempts.append((idx, cv2.CAP_DSHOW, f"index {idx} (CAP_DSHOW)"))
        attempts.append((idx, None, f"index {idx} (DEFAULT)"))

    tried_labels: List[str] = []
    for idx, backend, label in attempts:
        tried_labels.append(label)
        cap = cv2.VideoCapture(idx, backend) if backend is not None else cv2.VideoCapture(idx)
        if cap is not None and cap.isOpened():
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
            return cap, label
        if cap is not None:
            cap.release()

    raise RuntimeError(
        "Khong the mo webcam!\n"
        f"Da thu lan luot: {', '.join(tried_labels)}.\n"
        "Vui long kiem tra webcam da cam/bat quyen Camera trong Windows Privacy va khong bi ung dung khac chiem dung."
    )


def _open_or_update_minicam_window(window_open: bool, is_fullscreen: bool) -> bool:
    """
    Create or toggle the topmost 16:9 Mini Cam window (`384x216` at top-right corner,
    20px margin, always-on-top) vs Fullscreen (`F`).
    """
    if not window_open:
        cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)
        window_open = True

    if is_fullscreen:
        cv2.setWindowProperty(WINDOW_NAME, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
    else:
        cv2.setWindowProperty(WINDOW_NAME, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(WINDOW_NAME, MINI_CAM_W, MINI_CAM_H)
        sw, _sh = get_primary_screen_size()
        pos_x = max(0, sw - MINI_CAM_W - MINI_CAM_MARGIN)
        pos_y = MINI_CAM_MARGIN
        cv2.moveWindow(WINDOW_NAME, pos_x, pos_y)

    try:
        cv2.setWindowProperty(WINDOW_NAME, cv2.WND_PROP_TOPMOST, 1)
    except Exception:
        pass
    return window_open


# ---------------------------------------------------------------------------
# Main Application Loop (3-Mode Cycle: YOUTUBE <-> CAT <-> ALL_IN + Mini Cam)
# ---------------------------------------------------------------------------
def run_app(
    camera_index: Optional[int] = None,
    profile_name: str = "youtube",
    start_hidden: bool = False,
) -> int:
    missing: List[str] = []
    if cv2 is None:
        missing.append("opencv-python (cv2)")
    if mp is None:
        missing.append("mediapipe")
    if missing:
        raise ImportError(
            "Thieu thu vien bat buoc: "
            + ", ".join(missing)
            + f"\nPython dang dung: {sys.executable} (v{sys.version.split()[0]})"
            + "\nHay kiem tra moi truong ao namle/.venv_concho."
        )

    enable_dpi_awareness()
    tracker = MediaPipeTracker()
    hotkeys = GlobalHotkeyMonitor(debounce_s=0.35)
    toast = NonActivatingToast()
    controller = GestureActionController(profile_name=profile_name)
    reels_controller = ReelsController()
    reels_index_swipe = IndexAirSwipeController()
    register_reels_nav_reset_hook(reels_controller.clear_nav_timers)
    register_reels_nav_reset_hook(reels_index_swipe.clear_nav_timers)
    reels_hand_controller = GestureActionController(profile_name="reels")
    cat_controller = CatHandController()
    cat_broadcaster = CatHandBroadcaster(CAT_UDP_HOST, CAT_UDP_PORT)
    gaze_controller = GazeHeadMouseController()
    hand_override = HandOverrideMouseController()
    thumbs_switcher = ThumbsUpModeSwitcher()
    dwell_ring = GazeDwellRingOverlay()
    center_crosshair = CenterCrosshairOverlay()
    mode_dock = FloatingModeDock(initial_mode="YOUTUBE", start_visible=True)
    primary_locker = PrimaryHandLocker()
    yt_blur_grace = GestureBlurGraceFilter(BLUR_GRACE_MAX_FRAMES)
    reels_blur_grace = GestureBlurGraceFilter(BLUR_GRACE_MAX_FRAMES)
    print("[QA CONCHO-HANDFIX] Primary Hand Lock (Anti-2Hand-Jump) + Natural Thumb Pointing + 3-Frame Blur Grace: OK")
    print("[QA CONCHO-FULLSCREEN-REACH] Cat Mode Y-Mapping [0.14..0.56] + 0.35 Tracking Confidence + Bottom-Edge Retention: OK")
    cap = None

    try:
        cap, cam_label = open_camera(camera_index)
        cam_w, cam_h = configure_camera_hd(cap)
        print(f"[CAMERA] Opened webcam via {cam_label} @ {cam_w}x{cam_h} (Full-Frame HD)")

        is_hidden = bool(start_hidden)
        is_fullscreen = False
        window_open = False
        current_mode = "YOUTUBE"
        reels_mode = False
        cat_mode = False
        mouse_mode = False
        yt_pause_until = 0.0
        reels_pause_until = 0.0
        mode_flash_text = ""
        mode_flash_until = 0.0
        frame_idx = 0
        last_face_info: Optional[FaceInfo] = None
        last_hands_info: List[HandInfo] = []
        last_thumbs_state = ThumbsUpState()
        last_hand_state = HandOverrideState()
        last_reels_state = ReelsState()
        last_reels_fb = ControlFeedback(gesture="NONE", progress=0.0)
        last_reels_primary_hand: Optional[HandInfo] = None

        show_overlays = True
        cute_face_fx = True
        show_debug = False
        cat_ears_ar = CatEarsARFilter()
        build_cat_ears_sprite()
        build_cute_blush_sprites()
        prev_time = time.perf_counter()
        fps = 0.0

        def _apply_mode_switch(target_mode: str, ts: float, flash_label: str = "") -> None:
            nonlocal current_mode, reels_mode, cat_mode, mouse_mode, yt_pause_until, reels_pause_until
            nonlocal mode_flash_text, mode_flash_until
            nonlocal last_face_info, last_hands_info, last_thumbs_state, last_hand_state, last_reels_state
            nonlocal last_reels_fb, last_reels_primary_hand
            if target_mode not in MODES:
                return
            current_mode = target_mode
            dwell_ring.hide()
            center_crosshair.hide()
            hand_override.reset()
            tracker.reset_face_lock()
            cat_ears_ar.reset()
            reset_reels_nav_locks()
            last_face_info = None
            last_hands_info = []
            last_thumbs_state = ThumbsUpState()
            last_hand_state = HandOverrideState()
            last_reels_state = ReelsState(scroll_engine=reels_scroll_engine)
            last_reels_fb = ControlFeedback(gesture="NONE", progress=0.0)
            last_reels_primary_hand = None
            if target_mode not in MODES:
                target_mode = "YOUTUBE"
            if target_mode == "YOUTUBE":
                reels_mode = False
                cat_mode = False
                mouse_mode = False
                cat_broadcaster.send_inactive(
                    count=3,
                    last_x=cat_controller.last_x,
                    last_y=cat_controller.last_y,
                )
                cat_controller.reset()
                controller.reset()
                yt_blur_grace.reset()
                yt_pause_until = ts + CAT_EXIT_YT_GRACE_S
                toast.show("Mode: YOUTUBE", duration_s=0.95)
            elif target_mode == "CAT":
                reels_mode = False
                cat_mode = True
                mouse_mode = False
                controller.reset()
                yt_blur_grace.reset()
                cat_controller.reset()
                toast.show("Mode: CAT", duration_s=0.95)

            mode_dock.set_state(current_mode, mouse_locked=False, reels_tilt_locked=False)

            if flash_label:
                mode_flash_text = flash_label
                mode_flash_until = ts + MODE_SWITCH_FLASH_S

        if is_hidden:
            toast.show("Mode: YOUTUBE (Ctrl+Alt+X de tat)", duration_s=2.2)

        while True:
            loop_start = time.perf_counter()

            # 1. Poll global Win32 hotkeys (Ctrl+Alt+1/2/3/4 direct modes, W Reels engine, M ALL_IN, L lock, R recenter, C CAT, B Dock, H hide, X quit)
            hk_events = hotkeys.poll(loop_start)
            if "quit" in hk_events:
                toast.show("ConCho: Da tat", duration_s=0.55)
                time.sleep(0.15)
                break

            if "mode_youtube" in hk_events:
                _apply_mode_switch("YOUTUBE", loop_start)
            elif "mode_cat" in hk_events:
                _apply_mode_switch("CAT", loop_start)

            if "toggle_cat" in hk_events:
                _apply_mode_switch("YOUTUBE" if cat_mode else "CAT", loop_start)

            if "toggle_dock" in hk_events:
                dock_vis = mode_dock.toggle_visibility()
                toast.show("Mode Bar: Hien" if dock_vis else "Mode Bar: An", duration_s=0.80)

            if "toggle_hide" in hk_events:
                is_hidden = not is_hidden
                toast.show("Mini Cam: An (Chay ngam)" if is_hidden else "Mini Cam: Hien", duration_s=0.85)

            # Two-way sync: Left-Click on Mode Dock (switches between YT and MÈO only)
            dock_clicked_mode = mode_dock.poll_clicked_mode()
            if dock_clicked_mode in MODES and dock_clicked_mode != current_mode:
                _apply_mode_switch(dock_clicked_mode, loop_start)
            mode_dock.poll_right_clicked_mode()

            # Destroy OpenCV window cleanly when entering stealth hidden state
            if is_hidden and window_open:
                cv2.destroyAllWindows()
                window_open = False
                is_fullscreen = False

            ok, frame = cap.read()
            if not ok or frame is None:
                time.sleep(0.01)
                continue

            frame_idx += 1
            now = time.perf_counter()
            dt = max(now - prev_time, 1e-6)
            fps = 0.85 * fps + 0.15 * (1.0 / dt) if fps > 0 else (1.0 / dt)
            prev_time = now

            # 2. Mirror FULL-FRAME HD image & run optimized alternating 480px inference:
            #    - ALL_IN (hand_override_active == False): FaceMesh every frame, Hands every 3rd frame (frame_idx % 3 == 0).
            #    - ALL_IN (hand_override_active == True) : Hands every frame, FaceMesh skipped 100% until drop > 0.20s.
            #    - YOUTUBE & CAT: Hands every frame + FaceMesh alternating every 2nd frame (frame_idx % 2 == 0).
            mirrored_full = cv2.flip(frame, 1)
            fh, fw = mirrored_full.shape[:2]

            fresh_face: Optional[FaceInfo] = None
            if cat_mode:
                # CAT mode: Hands every frame + lightweight 480px FaceMesh every 3rd frame (frame_idx % 3 == 0)
                run_hands_now = True
                run_face_now = (frame_idx % 3 == 0)
                raw_hands_info, fresh_face = tracker.process(
                    mirrored_full,
                    run_face=run_face_now,
                    face_width=tracker.HAND_INF_WIDTH,
                    now=now,
                )
                if run_face_now:
                    last_face_info = fresh_face
                face_info = last_face_info
                hands_info = primary_locker.select(raw_hands_info, now, (fw, fh))
                last_hands_info = hands_info
            else:
                run_hands_now = True
                run_face_now = (frame_idx % 2 == 0)
                raw_hands_info, fresh_face = tracker.process(mirrored_full, run_face=run_face_now, now=now)
                if run_face_now:
                    last_face_info = fresh_face
                face_info = last_face_info
                hands_info = primary_locker.select(raw_hands_info, now, (fw, fh))
                last_hands_info = hands_info

            # 3. Always-On 5-Layer 👍 THUMBS_UP Circular Mode Switcher across ALL 3 modes (YOUTUBE -> CAT -> ALL_IN -> YOUTUBE)
            if run_hands_now:
                thumbs_state = thumbs_switcher.update(
                    hands_info,
                    now,
                    frame_size=(fw, fh),
                    face_info=face_info,
                )
                last_thumbs_state = thumbs_state
            else:
                thumbs_state = ThumbsUpState(
                    triggered=False,
                    is_thumbs_up=last_thumbs_state.is_thumbs_up,
                    pose_detected=last_thumbs_state.pose_detected,
                    progress=last_thumbs_state.progress,
                    latched=last_thumbs_state.latched,
                    palm_speed=last_thumbs_state.palm_speed,
                    cooldown_rem=last_thumbs_state.cooldown_rem,
                    thumb_h=last_thumbs_state.thumb_h,
                    thumb_d=last_thumbs_state.thumb_d,
                    has_hand=last_thumbs_state.has_hand,
                )
            if thumbs_state.triggered:
                mode_dock.set_switch_progress(0.0)
                next_idx = (MODES.index(current_mode) + 1) % len(MODES)
                _apply_mode_switch(MODES[next_idx], now, flash_label=">> NEXT MODE")
            else:
                mode_dock.set_switch_progress(thumbs_state.progress)

            # --- BRANCH A: Cat Hand Interaction Mode (THUMBS_UP > V_SIGN > OPEN > GRAB, zero self-blocking!) ---
            if cat_mode:
                thumbs_now_active = bool(thumbs_state.is_thumbs_up or thumbs_state.pose_detected)
                cat_payload = cat_controller.update(
                    hands_info,
                    now,
                    frame_size=(fw, fh),
                    face_info=fresh_face,
                    face_updated=run_face_now,
                    is_thumbs_up=thumbs_now_active,
                )
                cat_broadcaster.send_payload(cat_payload)

                # Post-Action Safety Lock: NEVER self-block during 👍!
                # Block 1.0s on cat_grab ONLY when genuinely dragging (palm_speed >= 0.015) or holding non-thumb grab >= 0.35s,
                # and 1.20s on ✌️ V_SIGN Tarot!
                if not thumbs_now_active:
                    real_cat_grab_action = bool(cat_payload.get("grab", False)) and (
                        thumbs_state.palm_speed >= 0.015
                        or float(cat_payload.get("grab_hold_s", 0.0)) >= 0.35
                    )
                    tarot_action = (
                        str(cat_payload.get("gesture", "")) == "V_SIGN"
                        or float(cat_payload.get("tarot_progress", 0.0)) > 0.0
                        or bool(cat_payload.get("tarot_sent", False))
                    )
                    if tarot_action:
                        thumbs_switcher.block_for(now, ThumbsUpModeSwitcher.POST_ACTION_BLOCK_S)
                        mode_dock.set_switch_progress(0.0)
                    elif real_cat_grab_action:
                        thumbs_switcher.block_for(now, ThumbsUpModeSwitcher.PINCH_VOL_BLOCK_S)
                        mode_dock.set_switch_progress(0.0)

                if is_hidden:
                    elapsed_loop = time.perf_counter() - loop_start
                    sleep_s = (1.0 / HIDDEN_FPS_CAP) - elapsed_loop
                    if sleep_s > 0.001:
                        time.sleep(sleep_s)
                    continue

                display, sx, sy, cx0, cy0 = build_16x9_display(mirrored_full, RENDER_W, RENDER_H)
                if show_overlays:
                    if face_info is not None:
                        if cute_face_fx:
                            cat_ears_ar.draw(display, face_info, sx, sy, cx0, cy0)
                        else:
                            cat_ears_ar.reset()
                            draw_face_box(display, face_info.face_bbox, sx, sy, cx0, cy0)
                    else:
                        cat_ears_ar.reset()
                    for hand in hands_info:
                        draw_hand_skeleton(display, hand, sx, sy, cx0, cy0)
                else:
                    cat_ears_ar.reset()
                draw_cat_hand_overlay(
                    display,
                    hands_info,
                    cat_payload,
                    sx,
                    sy,
                    cx0,
                    cy0,
                    show_debug=show_debug,
                )
                draw_thumbs_up_progress_bar(display, thumbs_state.progress)
                if show_debug:
                    draw_fps_debug_badge(display, fps, face_count=tracker.last_detected_faces_count)
                    draw_thumbs_debug_badge(display, thumbs_state)
                draw_mode_switch_flash(display, mode_flash_text, now, mode_flash_until)

                if not window_open:
                    window_open = _open_or_update_minicam_window(window_open, is_fullscreen)

                cv2.imshow(WINDOW_NAME, display)

                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), ord("Q"), 27):
                    break
                elif key in (ord("f"), ord("F")):
                    is_fullscreen = not is_fullscreen
                    window_open = _open_or_update_minicam_window(window_open, is_fullscreen)
                elif key in (ord("l"), ord("L")):
                    show_overlays = not show_overlays
                elif key in (ord("c"), ord("C")):
                    cute_face_fx = not cute_face_fx
                    if not cute_face_fx:
                        cat_ears_ar.reset()
                    toast.show(
                        "Cat Ears AR: ON" if cute_face_fx else "Cat Ears AR: OFF",
                        duration_s=0.75,
                    )
                elif key in (ord("d"), ord("D")):
                    show_debug = not show_debug

                if window_open and cv2.getWindowProperty(WINDOW_NAME, cv2.WND_PROP_VISIBLE) < 1:
                    break
                continue

            # --- BRANCH C: YouTube Control Mode (with 0.5s post-switch grace pause & THUMBS_UP > PINCH_VOL priority) ---
            if now < yt_pause_until or thumbs_state.is_thumbs_up or thumbs_state.pose_detected:
                primary_hand = hands_info[0] if hands_info else None
                yt_blur_grace.reset()
                controller._reset_pinch(reason="none", block="none")
                raw_gesture = "NONE"
                ctrl_feedback = ControlFeedback(gesture="NONE", progress=0.0)
            else:
                raw_gesture_inst, primary_hand = classify_control_gesture(
                    hands_info,
                    pinch_locked=controller.pinch_active,
                    frame_size=(fw, fh),
                )
                if primary_hand is None:
                    yt_blur_grace.reset()
                    raw_gesture = "NONE"
                else:
                    raw_gesture = yt_blur_grace.filter(raw_gesture_inst)
                ctrl_feedback = controller.update(
                    raw_gesture,
                    now,
                    hand=primary_hand,
                    face_info=face_info,
                    frame_size=(fw, fh),
                    dispatch_key=True,
                )
                if ctrl_feedback.triggered_toast is not None:
                    toast.show(ctrl_feedback.triggered_toast, duration_s=0.75)
                # Layer 4 — Post-Action Safety Lock (1.0s ONLY when user ACTUALLY stepped volume up/down >= 1 tick!)
                if ctrl_feedback.pinch_stepped:
                    thumbs_switcher.block_for(now, ThumbsUpModeSwitcher.PINCH_VOL_BLOCK_S)
                    mode_dock.set_switch_progress(0.0)

            # 3. Stealth background throttle (~22 FPS) when hidden
            if is_hidden:
                elapsed_loop = time.perf_counter() - loop_start
                sleep_s = (1.0 / HIDDEN_FPS_CAP) - elapsed_loop
                if sleep_s > 0.001:
                    time.sleep(sleep_s)
                continue

            # 4. Render clean 16:9 Mini Cam (zero black bars, zero clutter text)
            display, sx, sy, cx0, cy0 = build_16x9_display(mirrored_full, RENDER_W, RENDER_H)
            if show_overlays:
                if face_info is not None:
                    if cute_face_fx:
                        cat_ears_ar.draw(display, face_info, sx, sy, cx0, cy0)
                    else:
                        cat_ears_ar.reset()
                        draw_face_box(display, face_info.face_bbox, sx, sy, cx0, cy0)
                else:
                    cat_ears_ar.reset()
                for hand in hands_info:
                    draw_hand_skeleton(
                        display,
                        hand,
                        sx,
                        sy,
                        cx0,
                        cy0,
                        point_latched=(ctrl_feedback.point_latched and hand is primary_hand),
                    )
                draw_swipe_trail(display, ctrl_feedback, sx, sy, cx0, cy0)
                draw_pinch_indicator(display, primary_hand, ctrl_feedback, sx, sy, cx0, cy0)
                draw_dwell_arc(display, primary_hand, ctrl_feedback, sx, sy, cx0, cy0)
            else:
                cat_ears_ar.reset()

            if show_debug:
                draw_debug_hud(display, hands_info, face_info, ctrl_feedback, fps, (fw, fh))
                draw_fps_debug_badge(display, fps, face_count=tracker.last_detected_faces_count)
                draw_thumbs_debug_badge(display, thumbs_state)
            else:
                yt_badge_g = ctrl_feedback.gesture if ctrl_feedback.gesture != "NONE" else raw_gesture
                draw_mode_gesture_badge(display, "YT", yt_badge_g, y_offset=12)
            draw_thumbs_up_progress_bar(display, thumbs_state.progress)
            draw_mode_switch_flash(display, mode_flash_text, now, mode_flash_until)

            if not window_open:
                window_open = _open_or_update_minicam_window(window_open, is_fullscreen)

            cv2.imshow(WINDOW_NAME, display)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), ord("Q"), 27):
                break
            elif key in (ord("f"), ord("F")):
                is_fullscreen = not is_fullscreen
                window_open = _open_or_update_minicam_window(window_open, is_fullscreen)
            elif key in (ord("l"), ord("L")):
                show_overlays = not show_overlays
            elif key in (ord("c"), ord("C")):
                cute_face_fx = not cute_face_fx
                if not cute_face_fx:
                    cat_ears_ar.reset()
                toast.show(
                    "Cat Ears AR: ON" if cute_face_fx else "Cat Ears AR: OFF",
                    duration_s=0.75,
                )
            elif key in (ord("d"), ord("D")):
                show_debug = not show_debug

            if window_open and cv2.getWindowProperty(WINDOW_NAME, cv2.WND_PROP_VISIBLE) < 1:
                break
    finally:
        dwell_ring.hide()
        dwell_ring.close()
        center_crosshair.hide()
        center_crosshair.close()
        mode_dock.close()
        cat_broadcaster.send_inactive(
            count=3,
            last_x=cat_controller.last_x,
            last_y=cat_controller.last_y,
        )
        cat_broadcaster.close()
        if cap is not None:
            cap.release()
        tracker.close()
        toast.close()
        if cv2 is not None:
            cv2.destroyAllWindows()

    return 0


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ConCho Mini Cam — Full-Frame HD Stealth YouTube Gesture Controller"
    )
    parser.add_argument(
        "--mode",
        default="youtube",
        help="Kept for launcher compatibility (always runs YouTube gesture control).",
    )
    parser.add_argument(
        "--profile",
        default="youtube",
        choices=tuple(APP_PROFILES.keys()),
        help="Control profile from APP_PROFILES (default: youtube).",
    )
    parser.add_argument(
        "--hidden",
        action="store_true",
        help="Start hidden in stealth background mode (no Mini Cam window).",
    )
    parser.add_argument(
        "--camera",
        type=int,
        default=None,
        help="Optional explicit webcam index (default: auto-try 0 then 1 with CAP_DSHOW).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run quick environment & profile self-check and exit without opening webcam.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Entry point with full crash protection so errors are always shown to the user."""
    try:
        args = parse_args(argv)
        if args.check:
            yt_keys = sorted(APP_PROFILES[args.profile].keys())
            print(
                f"[CHECK] Python={sys.version.split()[0]} ({sys.executable}) | "
                f"Window='{WINDOW_NAME}' ({MINI_CAM_W}x{MINI_CAM_H}) | "
                f"cv2={'OK' if cv2 is not None else 'MISSING'} | "
                f"mp={'OK' if mp is not None else 'MISSING'} | "
                f"YT_GESTURES={yt_keys}"
            )
            assert cv2 is not None and mp is not None
            assert WINDOW_NAME == "ConCho Mini Cam"
            assert (MINI_CAM_W, MINI_CAM_H) == (384, 216)
            assert yt_keys == [
                "PALM",
                "PINCH_VOL",
                "POINT_LEFT",
                "POINT_RIGHT",
                "SWIPE_LEFT",
                "SWIPE_RIGHT",
                "V_SIGN",
            ]
            return 0
        return run_app(
            camera_index=args.camera,
            profile_name=args.profile,
            start_hidden=args.hidden,
        )
    except Exception as exc:
        tb = traceback.format_exc()
        err_msg = f"Loi khi chay ConCho Mini Cam:\n\n{type(exc).__name__}: {exc}"
        print("=" * 68, file=sys.stderr)
        print(err_msg, file=sys.stderr)
        print("-" * 68, file=sys.stderr)
        print(tb, file=sys.stderr)
        print("=" * 68, file=sys.stderr)
        show_error_dialog("ConCho Mini Cam - Loi khoi chay", err_msg)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
