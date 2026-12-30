import sys
# -*- coding: utf-8 -*-
"""
================================================================================
💿 CIRCULAR MULTI-LAYER 360° SPECTRUM V2 — Đúng Cấu Trúc 4 Lớp Như Ảnh Mẫu
  - Vùng vẽ rộng `408 x 408 px` (không bị cắt viền tia sóng & vòng hào quang ngoài).
  - Cấu trúc 4 lớp đồng tâm đồng bộ nhịp nhạc thực (WASAPI Loopback + AGC):
      1) Lớp lõi trong (`r = 72px`, đường kính `144px`): Ảnh tĩnh (`.png/.jpg/.webp`)
         hoặc GIF động nhiều frame (`.gif` qua `PIL.ImageSequence`), bo tròn 2x antialias,
         viền phát sáng mảnh sát mép ảnh, tự phình nhẹ (`1.00x -> 1.07x`) theo nhịp Bass.
         (Hỗ trợ đổi sang Đồng hồ tối giản hoặc Lõi trống).
      2) Lớp tia phổ 360° (`120` tia mảnh sắc nét): Bắn thẳng từ mép ảnh tròn (`r = 74px`)
         ra ngoài (`12px -> 75px`, tới `r = 149px`), nảy trực tiếp theo từng dải Bass/Mid/Treble,
         đổ 64 màu cầu vồng chuyển động mượt hoặc bảng màu Neon mặc định (Cyan–Xanh–Tím).
      3) Lớp vòng hào quang kép BÊN NGOÀI bao quanh dàn tia phổ (`r = 152px` liền xoay thuận
         chiều + `r = 166px` đứt nét xoay ngược chiều), sáng rực & nảy nhẹ theo nhịp Bass.
      4) Lớp hạt năng lượng & bloom glow (downscale 1/3 -> GaussianBlur -> phóng lại) bung tỏa
         quanh chu vi khi nhạc lên cao trào.
  - Render 32-bit premultiplied BGRA qua Win32 `UpdateLayeredWindow` (~30 FPS siêu mượt),
    kéo thả chuột trái, tự lưu tọa độ + đường dẫn ảnh/GIF vào `circular_visualizer_config.json`.
================================================================================
"""

import ctypes
from datetime import datetime
import json
import math
import os
import random
import sys
import time

if sys.platform == "win32":
    from ctypes import wintypes
else:
    wintypes = None
import tkinter as tk
from tkinter import filedialog as tkfiledialog
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageSequence


VI_DAYS_EN = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
MONTHS_SHORT = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

CIRCULAR_FRAME_CONFIG = {
    "enabled": True,
    "center_x": None,
    "center_y": None,
    "canvas_size": 408,            # Mở rộng 408x408px để tia sóng & double halo không bị cắt viền
    "core_radius": 72,             # Bán kính lõi ảnh/GIF bo tròn (72px -> đường kính 144px)
    "num_bars": 120,               # 120 tia phổ 360 độ sắc nét (trong khoảng 96-128 tia)
    "bar_len_min": 12.0,           # Độ dài tối thiểu khi có nhạc
    "bar_len_max": 75.0,           # Độ dài tối đa vọt theo nhạc/bass
    "radius_outer": 166,           # Vòng hào quang đứt nét ngoài cùng (bao quanh dàn tia phổ)
    "radius_inner": 152,           # Vòng hào quang liền bên trong (bao quanh dàn tia phổ)
    "thickness_outer": 4,
    "thickness_inner": 3,
    "color_outer_gradient": True,
    "color_inner_solid": "#00F5D4",
    "glow_effect": True,
    "rotation_speed": 0.045,       # Xoay mượt ~0.045 rad/frame (ngược chiều giữa 2 vòng)
    "color_64_cycle": True,
}


def _build_64_spectrum_lut():
    stops = (
        (0.00, (0, 245, 212)),    # Cyan neon
        (0.14, (56, 138, 255)),   # Electric Blue
        (0.28, (155, 81, 255)),   # Neon Violet
        (0.42, (255, 46, 178)),   # Hot Neon Pink
        (0.57, (255, 112, 42)),   # Neon Orange
        (0.71, (255, 224, 48)),   # Vivid Yellow-Gold
        (0.85, (34, 238, 138)),   # Neon Mint / Green
        (1.00, (0, 245, 212)),
    )
    pal = []
    for i in range(64):
        u = i / 64.0
        c = stops[0][1]
        for k in range(len(stops) - 1):
            u0, c0 = stops[k]
            u1, c1 = stops[k + 1]
            if u0 <= u <= u1:
                t = (u - u0) / max(1e-6, u1 - u0)
                c = (
                    int(round(c0[0] * (1.0 - t) + c1[0] * t)),
                    int(round(c0[1] * (1.0 - t) + c1[1] * t)),
                    int(round(c0[2] * (1.0 - t) + c1[2] * t)),
                )
                break
        pal.append(c)
    return tuple(pal)


PALETTE_64_COLORS = _build_64_spectrum_lut()
PALETTE_64_RGB_NP = np.asarray(PALETTE_64_COLORS, dtype=np.float32)

# Bảng màu Neon cố định duy nhất khi tắt chế độ 64 Màu Đa Sắc (không phụ thuộc hệ thống Theme)
DEFAULT_CIRCULAR_PALETTE = {
    "c_left": (0, 245, 212),      # #00F5D4 (Cyan neon)
    "c_mid": (58, 134, 255),      # #3A86FF (Electric Blue)
    "c_right": (217, 70, 239),    # #D946EF / #C77DFF (Neon Purple)
    "ring_l": (0, 245, 212),
    "ring_r": (199, 125, 255),
    "core_bg": (7, 17, 38, 195),
    "text_sub": (165, 243, 252, 235),
    "sparkle": ((0, 245, 212), (199, 125, 255), (255, 255, 255)),
}


def _atomic_write_json(path, payload):
    try:
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except Exception as exc:
        print(f"[CIRCULAR-VIS] Failed to save {path}: {exc}", flush=True)
        return False


def _lerp_rgb(c0, c1, t):
    t = max(0.0, min(1.0, float(t)))
    inv = 1.0 - t
    return (
        int(round(c0[0] * inv + c1[0] * t)),
        int(round(c0[1] * inv + c1[1] * t)),
        int(round(c0[2] * inv + c1[2] * t)),
    )


def _sample_64_rgb(pos):
    p = float(pos) % 64.0
    i0 = int(p)
    i1 = (i0 + 1) & 63
    return _lerp_rgb(PALETTE_64_COLORS[i0], PALETTE_64_COLORS[i1], p - i0)


def _make_circle_mask(diam):
    d2 = int(diam) * 2
    m2 = Image.new("L", (d2, d2), 0)
    ImageDraw.Draw(m2).ellipse((1, 1, d2 - 2, d2 - 2), fill=255)
    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
    return m2.resize((int(diam), int(diam)), resample)


def _cover_crop_square(im_rgba, size):
    iw, ih = im_rgba.size
    side = min(iw, ih)
    x0 = max(0, (iw - side) // 2)
    y0 = max(0, (ih - side) // 2)
    sq = im_rgba.crop((x0, y0, x0 + side, y0 + side))
    use_nearest = (side <= 80)
    resample = (
        getattr(getattr(Image, "Resampling", Image), "NEAREST", Image.NEAREST)
        if use_nearest
        else getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
    )
    return sq.resize((int(size), int(size)), resample)


def load_circular_media_frames(media_path, core_radius=72, max_gif_frames=180):
    """
    Nạp ảnh tĩnh (`.png`, `.jpg`, `.webp`) hoặc GIF động nhiều frame (`.gif`) cắt tròn mượt:
      - Ảnh tĩnh: pre-render 7 mức scale `1.00x -> 1.07x` theo nhịp Bass (0 resize mỗi frame!).
      - GIF động: tách toàn bộ frame bằng `PIL.ImageSequence` giữ disposal alpha chuẩn + đúng duration.
    """
    diam = int(core_radius * 2)
    circle_mask = _make_circle_mask(diam)
    ext = os.path.splitext(str(media_path))[1].lower()

    with Image.open(media_path) as im:
        is_anim = bool(getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1)
        if is_anim or ext == ".gif":
            gw, gh = im.size
            canvas = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
            raw_frames = []
            raw_durs = []
            for fr in ImageSequence.Iterator(im):
                disposal = int(fr.info.get("disposal", getattr(fr, "disposal_method", 0)) or 0)
                dur_ms = int(fr.info.get("duration", im.info.get("duration", 60)) or 60)
                dur_ms = max(33, min(250, dur_ms))
                prev_snap = canvas.copy() if disposal == 3 else None
                fr_rgba = fr.convert("RGBA")
                if disposal == 2:
                    tmp = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
                    tmp.paste(fr_rgba, (0, 0))
                    out_fr = tmp
                    canvas = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
                else:
                    canvas = Image.alpha_composite(canvas, fr_rgba)
                    out_fr = canvas.copy()
                    if disposal == 3 and prev_snap is not None:
                        canvas = prev_snap
                raw_frames.append(out_fr)
                raw_durs.append(dur_ms)

            if len(raw_frames) > 1:
                step = max(1, len(raw_frames) // max_gif_frames) if len(raw_frames) > max_gif_frames else 1
                out_list = []
                out_durs = []
                for idx in range(0, len(raw_frames), step):
                    sq = _cover_crop_square(raw_frames[idx], diam)
                    base = Image.new("RGBA", (diam, diam), (12, 16, 34, 225))
                    base.alpha_composite(sq)
                    masked = Image.new("RGBA", (diam, diam), (0, 0, 0, 0))
                    masked.paste(base, (0, 0), circle_mask)
                    out_list.append(masked)
                    out_durs.append(min(250, raw_durs[idx] * step))
                return {"kind": "gif", "frames": out_list, "durations_ms": out_durs, "scales": [1.0]}

        # Ảnh tĩnh: pre-render 7 mức scale 1.00x -> 1.07x cho nhịp Bass
        src_rgba = im.convert("RGBA")
        scales = (1.00, 1.012, 1.024, 1.036, 1.048, 1.060, 1.07)
        out_scaled = []
        for sc in scales:
            d_sc = int(round(diam * sc))
            sq = _cover_crop_square(src_rgba, d_sc)
            x0 = max(0, (d_sc - diam) // 2)
            y0 = max(0, (d_sc - diam) // 2)
            cropped = sq.crop((x0, y0, x0 + diam, y0 + diam))
            base = Image.new("RGBA", (diam, diam), (12, 16, 34, 228))
            base.alpha_composite(cropped)
            masked = Image.new("RGBA", (diam, diam), (0, 0, 0, 0))
            masked.paste(base, (0, 0), circle_mask)
            out_scaled.append(masked)
        return {"kind": "static", "frames": out_scaled, "durations_ms": [60], "scales": list(scales)}


def _load_font(size, bold=True):
    candidates = (
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\consolab.ttf" if bold else r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
    )
    for fp in candidates:
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, int(size))
            except Exception:
                pass
    return ImageFont.load_default()


class CircularMediaVisualizerOverlay:
    """
    Vòng Tròn Phổ Đa Lớp Trung Tâm (`408 x 408 px`) chuẩn 4 lớp như ảnh mẫu:
      1) Lõi trong bo tròn (`r = 72px`) chứa Ảnh/GIF (scale 1.00->1.07 theo Bass) + viền mảnh sát ảnh.
      2) 120 tia phổ tần số 360° (`r = 74 -> 149px`) đổ 64 màu cầu vồng hoặc màu Theme.
      3) Vòng hào quang kép BÊN NGOÀI bao quanh dàn tia (`r = 152px` liền xoay thuận + `r = 166px` đứt nét xoay ngược).
      4) Hạt năng lượng bùng nổ + bloom glow downscale 1/3.
    """

    CANVAS_SIZE = int(CIRCULAR_FRAME_CONFIG["canvas_size"])     # 408px
    CORE_RADIUS = int(CIRCULAR_FRAME_CONFIG["core_radius"])     # 72px (đường kính lõi 144px)
    BAR_START_R = int(CIRCULAR_FRAME_CONFIG["core_radius"]) + 2 # 74px
    BAR_LEN_MIN = float(CIRCULAR_FRAME_CONFIG["bar_len_min"])   # 12px
    BAR_LEN_MAX = float(CIRCULAR_FRAME_CONFIG["bar_len_max"])   # 75px -> vươn tối đa tới 149px
    RADIUS_INNER = int(CIRCULAR_FRAME_CONFIG["radius_inner"])   # 152px (vòng halo liền bao quanh tia)
    RADIUS_OUTER = int(CIRCULAR_FRAME_CONFIG["radius_outer"])   # 166px (vòng halo đứt nét ngoài cùng)
    NUM_BARS = int(CIRCULAR_FRAME_CONFIG["num_bars"])           # 120 tia 360 độ
    FPS_MS = 33                                                 # ~30 FPS mượt mà
    MAX_BURST_PARTICLES = 44

    CORE_MODES = ("media", "clock", "none")

    def __init__(self, pet_app, data_dir=None, config=None):
        self.pet = pet_app
        self.root = pet_app.root
        default_dir = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        self.data_dir = data_dir or default_dir
        self.config_path = os.path.join(self.data_dir, "circular_visualizer_config.json")
        self.frame_cfg = dict(CIRCULAR_FRAME_CONFIG)
        if isinstance(config, dict):
            self.frame_cfg.update(config)

        self.active = False
        self.core_mode = "media"
        self.media_path = None
        self.follow_cat = False

        self._win = None
        self._hwnd = 0
        self._dib = None
        self._tick_job = None
        self._ctx_menu = None

        self._x = self.frame_cfg.get("center_x")
        self._y = self.frame_cfg.get("center_y")
        self._dragging = False
        self._drag_off_x = 0
        self._drag_off_y = 0

        self._media_kind = "none"
        self._media_frames = []
        self._media_durs_ms = []
        self._gif_idx = 0
        self._gif_accum_ms = 0.0

        self._start_mono = 0.0
        self._last_frame_mono = 0.0
        self._rot_cw = 0.0
        self._rot_ccw = 0.0
        self._color_pos = 0.0
        self._prev_bass = 0.0
        self._smooth_bass = 0.0
        self._smooth_bars = np.full(self.NUM_BARS, 5.0, dtype=np.float32)
        self._burst_particles = []

        # Pre-compute bảng sin/cos 120 góc 360° bằng NumPy!
        angles = np.linspace(0.0, math.tau, self.NUM_BARS, endpoint=False, dtype=np.float32) - (math.pi * 0.5)
        self._angles_np = angles
        self._cos_np = np.cos(angles)
        self._sin_np = np.sin(angles)
        # Ánh xạ 120 tia đối xứng đẹp 2 nửa (Bass/Mid/Treble lan đều 360°)
        idx_arr = np.arange(self.NUM_BARS, dtype=np.float32)
        half_u = np.abs(((idx_arr % (self.NUM_BARS // 2)) / float(self.NUM_BARS // 2)) * 2.0 - 1.0)
        self._spec_u_np = np.power(half_u, 1.04)
        self._bar_color_u_np = idx_arr / float(self.NUM_BARS)

        rng = random.Random(2026)
        self._sparkles = [
            {
                "ang": rng.uniform(0.0, math.tau),
                "rad": rng.uniform(self.RADIUS_OUTER + 4.0, self.CANVAS_SIZE * 0.5 - 18.0),
                "r": rng.uniform(1.4, 2.6),
                "speed": rng.uniform(0.16, 0.52) * rng.choice((-1.0, 1.0)),
                "phase": rng.uniform(0.0, math.tau),
                "col_u": rng.uniform(0.0, 64.0),
            }
            for i in range(26)
        ]

        self._core_circle_mask = _make_circle_mask(self.CORE_RADIUS * 2)
        self._font_time = _load_font(26, bold=True)
        self._font_date = _load_font(10, bold=True)
        self._load_config()

    def _load_config(self):
        try:
            if os.path.isfile(self.config_path):
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    if "x" in data and "y" in data:
                        self._x = int(data["x"])
                        self._y = int(data["y"])
                    if "follow_cat" in data:
                        self.follow_cat = bool(data["follow_cat"])
                    cm = str(data.get("core_mode", "media"))
                    if cm in self.CORE_MODES:
                        self.core_mode = cm
                    mp = str(data.get("media_path", "") or "").strip()
                    if mp and os.path.isfile(mp):
                        self.media_path = mp
        except Exception as exc:
            print(f"[CIRCULAR-VIS] Could not load {self.config_path}: {exc}", flush=True)

    def _save_config(self):
        payload = {
            "x": int(self._x) if self._x is not None else 0,
            "y": int(self._y) if self._y is not None else 0,
            "follow_cat": bool(self.follow_cat),
            "core_mode": self.core_mode,
            "media_path": self.media_path or "",
        }
        _atomic_write_json(self.config_path, payload)

    def _clamp_pos(self, x, y):
        sw = max(640, int(self.root.winfo_screenwidth()))
        sh = max(480, int(self.root.winfo_screenheight()))
        cx = max(2, min(sw - self.CANVAS_SIZE - 2, int(x)))
        cy = max(2, min(sh - self.CANVAS_SIZE - 2, int(y)))
        return cx, cy

    def _default_pos(self):
        sw = max(640, int(self.root.winfo_screenwidth()))
        sh = max(480, int(self.root.winfo_screenheight()))
        return self._clamp_pos((sw - self.CANVAS_SIZE) // 2, max(64, (sh - self.CANVAS_SIZE) // 2 - 10))

    def _get_cat_centered_pos(self):
        pw = float(getattr(self.pet, "W", 120) or 120)
        ph = float(getattr(self.pet, "H", 120) or 120)
        cx = float(getattr(self.pet, "x", 260) or 260) + pw * 0.5
        cy = float(getattr(self.pet, "y", 500) or 500) + ph * 0.5
        half = self.CANVAS_SIZE * 0.5
        return self._clamp_pos(int(round(cx - half)), int(round(cy - half)))

    def set_follow_cat(self, enabled):
        self.follow_cat = bool(enabled)
        if self.follow_cat:
            self._x, self._y = self._get_cat_centered_pos()
        self._save_config()
        return self.follow_cat

    def _discover_default_media(self):
        if self.media_path and os.path.isfile(self.media_path):
            return self.media_path
        assets_dir = os.path.join(self.data_dir, "assets")
        candidates = (
            os.path.join(assets_dir, "circular_core.gif"),
            os.path.join(assets_dir, "circular_core.png"),
            os.path.join(assets_dir, "neko_avatar.png"),
        )
        for p in candidates:
            if os.path.isfile(p):
                return p
        return None

    def load_media(self, path=None, persist=False):
        target = path if path is not None else self._discover_default_media()
        if persist and target:
            self.media_path = target
            self._save_config()

        if not target or not os.path.isfile(target):
            self._media_kind = "none"
            self._media_frames = []
            self._media_durs_ms = []
            return False

        try:
            res = load_circular_media_frames(target, core_radius=self.CORE_RADIUS)
            self._media_kind = res["kind"]
            self._media_frames = res["frames"]
            self._media_durs_ms = res["durations_ms"]
            self._gif_idx = 0
            self._gif_accum_ms = 0.0
            self.media_path = target
            print(
                f"[CIRCULAR-VIS] Loaded core {res['kind'].upper()}: {os.path.basename(target)} ({len(res['frames'])} frames, r={self.CORE_RADIUS}px)",
                flush=True,
            )
            return True
        except Exception as exc:
            print(f"[CIRCULAR-VIS] Failed to load media '{target}': {exc}", flush=True)
            self._media_kind = "none"
            self._media_frames = []
            self._media_durs_ms = []
            return False

    def choose_media_file(self):
        init_dir = os.path.join(self.data_dir, "assets")
        if not os.path.isdir(init_dir):
            init_dir = self.data_dir
        try:
            picked = tkfiledialog.askopenfilename(
                parent=self._win or self.root,
                title="Chọn Ảnh hoặc GIF hiển thị trong Vòng Tròn Sóng Nhạc",
                initialdir=init_dir,
                filetypes=[
                    ("Ảnh & GIF", "*.gif *.png *.jpg *.jpeg *.webp *.bmp"),
                    ("GIF động", "*.gif"),
                    ("Ảnh tĩnh", "*.png *.jpg *.jpeg *.webp *.bmp"),
                    ("Tất cả tệp", "*.*"),
                ],
            )
        except Exception as exc:
            print(f"[CIRCULAR-VIS] File dialog error: {exc}", flush=True)
            return None

        if picked and os.path.isfile(picked):
            self.core_mode = "media"
            ok = self.load_media(path=picked, persist=True)
            self._save_config()
            if ok and not self.active:
                self.start()
            return picked
        return None

    def set_core_mode(self, mode):
        if mode not in self.CORE_MODES:
            return self.core_mode
        self.core_mode = mode
        if mode == "media" and not self._media_frames:
            self.load_media(persist=False)
        self._save_config()
        return self.core_mode

    def cycle_core_mode(self):
        idx = self.CORE_MODES.index(self.core_mode) if self.core_mode in self.CORE_MODES else 0
        return self.set_core_mode(self.CORE_MODES[(idx + 1) % len(self.CORE_MODES)])

    def _is_64_color_mode(self):
        e4 = getattr(self.pet, "edge_4_visualizer", None)
        if e4 is not None and hasattr(e4, "color_64_mode"):
            return bool(e4.color_64_mode)
        return bool(self.frame_cfg.get("color_64_cycle", True))

    def _get_default_palette(self):
        return DEFAULT_CIRCULAR_PALETTE

    def _read_audio_bus(self, now_m):
        bus = getattr(self.pet, "audio_bus", None)
        if bus is not None and hasattr(bus, "read_snapshot"):
            bands, bass, mid, treb, live = bus.read_snapshot()
            return bands, bass, mid, treb, live
        vis = getattr(self.pet, "music_visualizer", None)
        if vis is not None and getattr(vis, "active", False):
            try:
                with vis._lock:
                    bands = list(vis._bands)
                    bass = float(vis._bass_pulse)
                    silent = bool(getattr(vis, "_is_silent", False))
                if not silent and (max(bands) if bands else 0.0) >= 0.006:
                    n = len(bands)
                    mid = sum(bands[n // 4:(3 * n) // 4]) / float(max(1, n // 2))
                    treb = sum(bands[(3 * n) // 4:]) / float(max(1, n - (3 * n) // 4))
                    return bands, bass, mid, treb, True
            except Exception:
                pass
        return [0.0] * 64, 0.0, 0.0, 0.0, False

    def render_frame_rgba(self, dt, now_m, bands, bass_pulse, audio_live, mid=0.0, treb=0.0):
        """
        Render 1 khung hình RGBA (`408 x 408`) đúng 4 lớp đồng tâm như ảnh mẫu:
          1) Lõi ảnh/GIF bo tròn (`r=72`, phình 1.00->1.07 theo Bass) + viền sáng sát ảnh.
          2) 120 tia phổ tần số 360° (`r=74 -> 149px`) đổ 64 màu cầu vồng hoặc Theme.
          3) Vòng hào quang kép BÊN NGOÀI (`r=152` liền xoay thuận + `r=166` đứt nét xoay ngược).
          4) Lớp glow downscale 1/3 + hạt năng lượng bùng nổ quanh vòng.
        """
        sz = self.CANVAS_SIZE
        cx = sz * 0.5
        cy = sz * 0.5
        t_el = now_m - self._start_mono

        use_64 = self._is_64_color_mode()
        pal = self._get_default_palette()
        e4 = getattr(self.pet, "edge_4_visualizer", None)
        if use_64:
            if e4 is not None and getattr(e4, "active", False):
                self._color_pos = float(getattr(e4, "_color_pos", self._color_pos))
            else:
                self._color_pos = (self._color_pos + dt * (2.6 if audio_live else 1.2)) % 64.0

        # Smooth Bass (fast attack 0.65 / smooth decay 0.18) + phát hiện beat drop bắn hạt năng lượng
        bass_delta = max(0.0, bass_pulse - self._prev_bass)
        self._prev_bass = bass_pulse
        b_al = 0.65 if bass_pulse > self._smooth_bass else 0.18
        self._smooth_bass += (bass_pulse - self._smooth_bass) * b_al
        if self._smooth_bass < 0.004 and not audio_live:
            self._smooth_bass = 0.0

        if audio_live and (bass_delta > 0.075 or bass_pulse > 0.52):
            n_sp = 6 if bass_pulse > 0.68 else 3
            for _ in range(n_sp):
                if len(self._burst_particles) >= self.MAX_BURST_PARTICLES:
                    break
                ang_p = random.uniform(0.0, math.tau)
                self._burst_particles.append({
                    "ang": ang_p,
                    "rad": float(self.RADIUS_INNER + random.uniform(-4.0, 14.0)),
                    "vr": random.uniform(55.0, 115.0) * (0.7 + 0.5 * bass_pulse),
                    "va": random.uniform(-0.6, 0.6),
                    "r": random.uniform(1.8, 3.6),
                    "age": 0.0,
                    "max_age": random.uniform(0.40, 0.80),
                    "col_u": (ang_p / math.tau) * 64.0,
                })

        alive_bp = []
        max_r_p = sz * 0.5 - 12.0
        for bp in self._burst_particles:
            bp["age"] += dt
            bp["rad"] += bp["vr"] * dt
            bp["vr"] *= 0.93
            bp["ang"] += bp["va"] * dt
            if bp["age"] < bp["max_age"] and bp["rad"] < max_r_p:
                alive_bp.append(bp)
        self._burst_particles = alive_bp

        # 1. Tính độ dài 120 tia phổ 360° bằng NumPy vectorized (fast attack 0.65 / smooth decay 0.18)
        bands_np = np.asarray(bands, dtype=np.float32) if bands else np.zeros(64, dtype=np.float32)
        b_coords = np.linspace(0.0, 1.0, len(bands_np), dtype=np.float32)
        if audio_live:
            vals = np.interp(self._spec_u_np, b_coords, bands_np).astype(np.float32)
            hi_comp = 1.0 + 0.42 * np.power(self._spec_u_np, 1.1)
            # Tăng độ tương phản đỉnh-đáy giữa các tia phổ để vòng tia gồ ghề, sắc nét như ảnh mẫu!
            peak_mod = 0.38 + 0.62 * np.abs(np.sin(self._angles_np * 3.0 + 0.4))
            shaped = np.clip(np.power(np.clip(vals, 0.0, 1.0), 1.30) * hi_comp * peak_mod, 0.0, 1.2)
            targets = np.clip(
                self.BAR_LEN_MIN + shaped * 54.0 + self._smooth_bass * 28.0 * (0.12 + 0.88 * shaped),
                self.BAR_LEN_MIN,
                self.BAR_LEN_MAX,
            )
        else:
            # Khi im lặng: vòng tia nghỉ ngắn êm dịu 5-7px quanh lõi
            targets = np.full(self.NUM_BARS, 5.5, dtype=np.float32)

        al_arr = np.where(targets > self._smooth_bars, 0.65, 0.18).astype(np.float32)
        self._smooth_bars = self._smooth_bars + (targets - self._smooth_bars) * al_arr
        bar_lens = self._smooth_bars

        # Màu cho từng tia trong 120 tia (64 màu cầu vồng 360° hoặc chuyển sắc Theme)
        bar_cols = []
        for i in range(self.NUM_BARS):
            if use_64:
                col = _sample_64_rgb(self._color_pos + self._bar_color_u_np[i] * 64.0)
            else:
                xu = 0.5 + 0.5 * float(self._cos_np[i])
                col = _lerp_rgb(pal["c_left"], pal["c_mid"], xu * 2.0) if xu <= 0.5 else _lerp_rgb(pal["c_mid"], pal["c_right"], (xu - 0.5) * 2.0)
            bar_cols.append(col)

        # Góc xoay của 2 vòng hào quang kép BÊN NGOÀI (xoay ngược chiều nhau!)
        rot_spd = float(self.frame_cfg.get("rotation_speed", 0.045))
        self._rot_cw = (self._rot_cw + rot_spd * (1.0 + 0.8 * self._smooth_bass if audio_live else 0.7)) % math.tau
        self._rot_ccw = (self._rot_ccw - rot_spd * 0.75) % math.tau

        # Bán kính 2 vòng ngoài nảy nhẹ theo Bass (152px liền + 166px đứt nét)
        bass_exp = (self._smooth_bass * 5.0) if audio_live else 0.0
        r_h1 = self.RADIUS_INNER + bass_exp
        r_h2 = self.RADIUS_OUTER + bass_exp * 1.25

        # 2. LỚP GLOW DOWNSCALE 1/4 (102x102 -> GaussianBlur -> BILINEAR upscale -> siêu nhẹ CPU!)
        ds = 4
        gs = sz // ds
        gcx, gcy = gs * 0.5, gs * 0.5
        inv_ds = 1.0 / float(ds)
        c_mid_glow = _sample_64_rgb(self._color_pos + 16.0) if use_64 else pal["c_mid"]
        glow_im = Image.new("RGBA", (gs, gs), (*c_mid_glow, 0))
        gdr = ImageDraw.Draw(glow_im)

        r0_g = self.BAR_START_R * inv_ds
        for i in range(0, self.NUM_BARS, 2):
            bl = float(bar_lens[i])
            if bl < 3.0:
                continue
            r1_g = r0_g + bl * inv_ds
            ca, sa = float(self._cos_np[i]), float(self._sin_np[i])
            cr, cg, cb = bar_cols[i]
            ag = min(225, int(95 + 125 * (bl / self.BAR_LEN_MAX)))
            gdr.line((gcx + ca * r0_g, gcy + sa * r0_g, gcx + ca * r1_g, gcy + sa * r1_g), fill=(cr, cg, cb, ag), width=2)

        # Glow cho 2 vòng hào quang ngoài (r=152 & r=166)
        rh1_g = r_h1 * inv_ds
        rh2_g = r_h2 * inv_ds
        bb1_g = (gcx - rh1_g, gcy - rh1_g, gcx + rh1_g, gcy + rh1_g)
        bb2_g = (gcx - rh2_g, gcy - rh2_g, gcx + rh2_g, gcy + rh2_g)
        h_a_g = min(240, int(130 + 105 * self._smooth_bass)) if audio_live else 115
        cw_deg = math.degrees(self._rot_cw)
        ccw_deg = math.degrees(self._rot_ccw)
        for seg in range(8):
            c_seg = _sample_64_rgb(self._color_pos + seg * 8.0) if use_64 else _lerp_rgb(pal["ring_l"], pal["ring_r"], (seg % 4) / 3.0)
            gdr.arc(bb1_g, start=cw_deg + seg * 45.0, end=cw_deg + (seg + 1) * 45.0 + 2.0, fill=(*c_seg, h_a_g), width=3)
            gdr.arc(bb2_g, start=ccw_deg + seg * 45.0, end=ccw_deg + seg * 45.0 + 28.0, fill=(*c_seg, int(h_a_g * 0.85)), width=2)

        glow_blur = glow_im.filter(ImageFilter.GaussianBlur(radius=2.0))
        resample_bi = getattr(getattr(Image, "Resampling", Image), "BILINEAR", Image.BILINEAR)
        canvas = glow_blur.resize((sz, sz), resample_bi)

        # 3. VẼ 120 TIA PHỔ 360° SẮC NÉT 1:1 (bắn từ r=74px ra tới r=149px)
        dr = ImageDraw.Draw(canvas)
        r0 = float(self.BAR_START_R)
        for i in range(self.NUM_BARS):
            bl = float(bar_lens[i])
            if bl < 1.5:
                continue
            r1 = r0 + bl
            ca, sa = float(self._cos_np[i]), float(self._sin_np[i])
            cr, cg, cb = bar_cols[i]
            ab = min(254, int(198 + 56 * (bl / self.BAR_LEN_MAX)))
            dr.line((cx + ca * r0, cy + sa * r0, cx + ca * r1, cy + sa * r1), fill=(cr, cg, cb, ab), width=2)
            if bl > 32.0:
                r_tip = r1 - 4.0
                tip_c = _lerp_rgb((cr, cg, cb), (255, 255, 255), 0.55)
                dr.line((cx + ca * r_tip, cy + sa * r_tip, cx + ca * r1, cy + sa * r1), fill=(*tip_c, 250), width=2)

        # 4. VẼ VÒNG HÀO QUANG KÉP BÊN NGOÀI (12 cung liền xoay thuận + 12 cung đứt nét xoay ngược -> nhanh gấp 3x!)
        bb1 = (cx - r_h1, cy - r_h1, cx + r_h1, cy + r_h1)
        bb2 = (cx - r_h2, cy - r_h2, cx + r_h2, cy + r_h2)
        halo_alpha = min(255, int(192 + 63 * self._smooth_bass)) if audio_live else 180
        for seg in range(12):
            c_seg = _sample_64_rgb(self._color_pos + seg * (64.0 / 12.0)) if use_64 else _lerp_rgb(pal["ring_l"], pal["ring_r"], abs((seg / 6.0) - 1.0))
            c_hi = _lerp_rgb(c_seg, (255, 255, 255), 0.30 + 0.32 * self._smooth_bass)
            st_a = cw_deg + seg * 30.0
            dr.arc(bb1, start=st_a, end=st_a + 31.5, fill=(*c_hi, halo_alpha), width=3)

            c_seg2 = _sample_64_rgb(self._color_pos + 32.0 + seg * (64.0 / 12.0)) if use_64 else _lerp_rgb(pal["ring_r"], pal["ring_l"], abs((seg / 6.0) - 1.0))
            st_b = ccw_deg + seg * 30.0
            dr.arc(bb2, start=st_b, end=st_b + 18.0, fill=(*c_seg2, int(halo_alpha * 0.92)), width=3)
            dot_ang = math.radians(st_b + 24.0)
            dx = cx + math.cos(dot_ang) * r_h2
            dy = cy + math.sin(dot_ang) * r_h2
            dr.ellipse((dx - 1.8, dy - 1.8, dx + 1.8, dy + 1.8), fill=(255, 255, 255, int(halo_alpha * 0.85)))

        # 5. VẼ HẠT NĂNG LƯỢNG QUANH VÒNG TRÒN (26 sao bay + tối đa 44 hạt bắn theo Bass, giữ gọn trong khung)
        max_sp_r = sz * 0.5 - 10.0
        for sp in self._sparkles:
            ang = sp["ang"] + t_el * sp["speed"]
            tw = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t_el * 2.6 + sp["phase"]))
            rad = min(max_sp_r, sp["rad"] + (self._smooth_bass * 6.0 if audio_live else 0.0))
            sx = cx + math.cos(ang) * rad
            sy = cy + math.sin(ang) * rad
            sr = sp["r"] * (0.8 + 0.4 * tw)
            col_s = _sample_64_rgb(self._color_pos + sp["col_u"]) if use_64 else pal["sparkle"][int(sp["col_u"]) % 3]
            dr.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(*col_s, int(230 * tw)))

        for bp in self._burst_particles:
            fade = max(0.0, 1.0 - (bp["age"] / max(0.05, bp["max_age"])))
            if fade <= 0.04:
                continue
            sx = cx + math.cos(bp["ang"]) * bp["rad"]
            sy = cy + math.sin(bp["ang"]) * bp["rad"]
            sr = bp["r"] * (0.45 + 0.65 * fade)
            col_b = _sample_64_rgb(self._color_pos + bp["col_u"]) if use_64 else pal["sparkle"][int(bp["col_u"]) % 3]
            col_b = _lerp_rgb(col_b, (255, 255, 255), 0.42)
            dr.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(*col_b, int(250 * fade)))

        # 6. LỚP LÕI TRONG: Ảnh tĩnh / GIF (phình 1.00 -> 1.07 theo Bass) + viền mảnh phát sáng sát mép ảnh!
        c_off = int(round(cx - self.CORE_RADIUS))
        if self.core_mode == "media" and self._media_frames:
            if self._media_kind == "gif":
                nf = len(self._media_frames)
                if nf > 1:
                    self._gif_accum_ms += dt * 1000.0
                    dur = self._media_durs_ms[self._gif_idx % len(self._media_durs_ms)] if self._media_durs_ms else 60
                    while self._gif_accum_ms >= dur:
                        self._gif_accum_ms -= dur
                        self._gif_idx = (self._gif_idx + 1) % nf
                        dur = self._media_durs_ms[self._gif_idx % len(self._media_durs_ms)] if self._media_durs_ms else 60
                core_im = self._media_frames[self._gif_idx % nf]
                if audio_live and self._smooth_bass > 0.14:
                    sc_g = 1.0 + 0.07 * min(1.0, self._smooth_bass)
                    diam = self.CORE_RADIUS * 2
                    d_sc = int(round(diam * sc_g))
                    zoomed = core_im.resize((d_sc, d_sc), resample_bi)
                    x0 = (d_sc - diam) // 2
                    y0 = (d_sc - diam) // 2
                    cropped = zoomed.crop((x0, y0, x0 + diam, y0 + diam))
                    masked_g = Image.new("RGBA", (diam, diam), (0, 0, 0, 0))
                    masked_g.paste(cropped, (0, 0), self._core_circle_mask)
                    core_im = masked_g
            else:
                n_sc = len(self._media_frames)
                sc_idx = int(round(min(1.0, self._smooth_bass) * (n_sc - 1))) if audio_live else 0
                core_im = self._media_frames[max(0, min(n_sc - 1, sc_idx))]
            canvas.alpha_composite(core_im, (c_off, c_off))

        elif self.core_mode == "clock":
            diam = self.CORE_RADIUS * 2
            core_bg = Image.new("RGBA", (diam, diam), pal["core_bg"])
            masked_bg = Image.new("RGBA", (diam, diam), (0, 0, 0, 0))
            masked_bg.paste(core_bg, (0, 0), self._core_circle_mask)
            canvas.alpha_composite(masked_bg, (c_off, c_off))

            now = datetime.now()
            t_str = now.strftime("%H:%M")
            d_str = f"{VI_DAYS_EN[now.weekday()][:3]} {now.strftime('%d')} {MONTHS_SHORT[now.month - 1]}"
            dr = ImageDraw.Draw(canvas)
            dr.text((cx, cy - 11), t_str, fill=(248, 250, 252, 252), font=self._font_time, anchor="mm")
            dr.text((cx, cy + 16), d_str, fill=pal["text_sub"], font=self._font_date, anchor="mm")

        # Viền phát sáng mảnh sát mép lõi ảnh tròn (`r = CORE_RADIUS + 1`)
        if self.core_mode != "none":
            dr = ImageDraw.Draw(canvas)
            r_cr = self.CORE_RADIUS + 1.0
            rim_c = _sample_64_rgb(self._color_pos + 24.0) if use_64 else pal["ring_l"]
            rim_hi = _lerp_rgb(rim_c, (255, 255, 255), 0.35 + 0.35 * self._smooth_bass)
            dr.ellipse((cx - r_cr, cy - r_cr, cx + r_cr, cy + r_cr), outline=(*rim_hi, 245), width=2)

        return canvas

    # ------------------------------------------------------------------
    # WIN32 INTERACTIVE PER-PIXEL ALPHA (UpdateLayeredWindow)
    # ------------------------------------------------------------------
    @staticmethod
    def _get_top_hwnd(w):
        user32 = ctypes.windll.user32
        hwnd = int(w.winfo_id())
        return int(user32.GetAncestor(hwnd, 2) or user32.GetParent(hwnd) or hwnd)

    @classmethod
    def _apply_layered_interactive_win32(cls, w):
        try:
            user32 = ctypes.windll.user32
            top_hwnd = cls._get_top_hwnd(w)
            GWL_EXSTYLE = -20
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            ex = user32.GetWindowLongW(top_hwnd, GWL_EXSTYLE)
            ex = (ex | WS_EX_LAYERED | WS_EX_TOOLWINDOW) & (~WS_EX_TRANSPARENT)
            user32.SetWindowLongW(top_hwnd, GWL_EXSTYLE, ex)
            user32.SetWindowPos(top_hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0020)
            return top_hwnd
        except Exception:
            return 0

    @staticmethod
    def _create_dib_surface(w_px, h_px):
        class _BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class _BITMAPINFO(ctypes.Structure):
            _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

        gdi32 = ctypes.windll.gdi32
        user32 = ctypes.windll.user32
        user32.GetDC.argtypes = [wintypes.HWND]
        user32.GetDC.restype = wintypes.HDC
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        user32.ReleaseDC.restype = ctypes.c_int
        gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC, ctypes.POINTER(_BITMAPINFO), wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
        ]
        gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi32.SelectObject.restype = wintypes.HGDIOBJ

        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = int(w_px)
        bmi.bmiHeader.biHeight = -int(h_px)
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0

        screen_dc = user32.GetDC(0)
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(screen_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        user32.ReleaseDC(0, screen_dc)
        if not hbmp or not bits.value:
            if mem_dc:
                gdi32.DeleteDC(mem_dc)
            return None
        old_bmp = gdi32.SelectObject(mem_dc, hbmp)
        buf = (ctypes.c_ubyte * (int(w_px) * int(h_px) * 4)).from_address(bits.value)
        arr = np.ctypeslib.as_array(buf).reshape((int(h_px), int(w_px), 4))
        arr[:] = 0
        return {"mem_dc": mem_dc, "hbmp": hbmp, "old_bmp": old_bmp, "arr": arr, "w": int(w_px), "h": int(h_px)}

    @staticmethod
    def _free_dib(dib):
        if not dib:
            return
        try:
            gdi32 = ctypes.windll.gdi32
            if dib.get("mem_dc") and dib.get("old_bmp"):
                gdi32.SelectObject(dib["mem_dc"], dib["old_bmp"])
            if dib.get("hbmp"):
                gdi32.DeleteObject(dib["hbmp"])
            if dib.get("mem_dc"):
                gdi32.DeleteDC(dib["mem_dc"])
        except Exception:
            pass

    @staticmethod
    def _present_ulw(hwnd, dib, x_px, y_px):
        if not hwnd or not dib:
            return False

        class _POINT(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        class _SIZE(ctypes.Structure):
            _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]

        class _BLENDFUNCTION(ctypes.Structure):
            _fields_ = [
                ("BlendOp", ctypes.c_ubyte),
                ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte),
                ("AlphaFormat", ctypes.c_ubyte),
            ]

        user32 = ctypes.windll.user32
        user32.UpdateLayeredWindow.argtypes = [
            wintypes.HWND, wintypes.HDC, ctypes.POINTER(_POINT), ctypes.POINTER(_SIZE),
            wintypes.HDC, ctypes.POINTER(_POINT), wintypes.COLORREF,
            ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD,
        ]
        user32.UpdateLayeredWindow.restype = wintypes.BOOL

        pt_dst = _POINT(int(x_px), int(y_px))
        sz = _SIZE(dib["w"], dib["h"])
        pt_src = _POINT(0, 0)
        blend = _BLENDFUNCTION(0, 0, 255, 1)
        return bool(
            user32.UpdateLayeredWindow(
                hwnd, 0, ctypes.byref(pt_dst), ctypes.byref(sz),
                dib["mem_dc"], ctypes.byref(pt_src), 0, ctypes.byref(blend), 2,
            )
        )

    @staticmethod
    def _write_rgba_to_premul_bgra(im_rgba, dst_bgra):
        src = np.asarray(im_rgba, dtype=np.uint16)
        sa = src[:, :, 3]
        dst_bgra[:, :, 0] = ((src[:, :, 2] * sa + 127) // 255).astype(np.uint8)
        dst_bgra[:, :, 1] = ((src[:, :, 1] * sa + 127) // 255).astype(np.uint8)
        dst_bgra[:, :, 2] = ((src[:, :, 0] * sa + 127) // 255).astype(np.uint8)
        dst_bgra[:, :, 3] = sa.astype(np.uint8)

    def _on_press(self, event):
        self._dragging = True
        self.follow_cat = False
        self._drag_off_x = event.x_root - self._x
        self._drag_off_y = event.y_root - self._y

    def _on_motion(self, event):
        if not self._dragging or not self.active:
            return
        nx, ny = self._clamp_pos(event.x_root - self._drag_off_x, event.y_root - self._drag_off_y)
        self._x, self._y = nx, ny
        if self._hwnd and self._dib:
            self._present_ulw(self._hwnd, self._dib, self._x, self._y)

    def _on_release(self, event=None):
        if not self._dragging:
            return
        self._dragging = False
        self._save_config()

    def _open_context_menu(self, event):
        if self._ctx_menu is not None:
            try:
                self._ctx_menu.tk_popup(event.x_root, event.y_root)
            finally:
                try:
                    self._ctx_menu.grab_release()
                except Exception:
                    pass

    def _toggle_color_mode_from_ctx(self):
        if hasattr(self.pet, "toggle_64_color_mode"):
            self.pet.toggle_64_color_mode()
        else:
            self.frame_cfg["color_64_cycle"] = not bool(self.frame_cfg.get("color_64_cycle", True))

    def _tick_draw(self):
        self._tick_job = None
        if not self.active or self._dib is None or not self._hwnd:
            return
        try:
            now_m = time.monotonic()
            dt = max(0.01, min(0.08, now_m - self._last_frame_mono))
            self._last_frame_mono = now_m
            if self.follow_cat and not self._dragging:
                self._x, self._y = self._get_cat_centered_pos()
            bands, bass, mid, treb, audio_live = self._read_audio_bus(now_m)
            im_rgba = self.render_frame_rgba(dt, now_m, bands, bass, audio_live, mid=mid, treb=treb)
            self._write_rgba_to_premul_bgra(im_rgba, self._dib["arr"])
            self._present_ulw(self._hwnd, self._dib, self._x, self._y)
        except Exception as exc:
            print(f"[CIRCULAR-VIS] Render tick error: {exc}", flush=True)

        if self.active:
            try:
                self._tick_job = self.root.after(self.FPS_MS, self._tick_draw)
            except Exception:
                self._tick_job = None

    def start(self, lift_above=None):
        if sys.platform != "win32":
            return False
        bus = getattr(self.pet, "audio_bus", None)
        if bus is not None and hasattr(bus, "acquire"):
            bus.acquire("circular_visualizer")

        if self.active and self._win is not None and self._win.winfo_exists():
            if lift_above is not None:
                try:
                    self._win.lift(lift_above)
                except Exception:
                    pass
            return True

        if self.core_mode == "media" and not self._media_frames:
            self.load_media(persist=False)

        if self.follow_cat:
            self._x, self._y = self._get_cat_centered_pos()
        elif self._x is None or self._y is None:
            self._x, self._y = self._default_pos()
        else:
            self._x, self._y = self._clamp_pos(self._x, self._y)

        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.configure(bg="#000000")
        try:
            w.attributes("-topmost", True)
        except tk.TclError:
            pass
        try:
            w.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        w.geometry(f"{self.CANVAS_SIZE}x{self.CANVAS_SIZE}+{self._x}+{self._y}")
        w.update_idletasks()

        w.bind("<ButtonPress-1>", self._on_press)
        w.bind("<B1-Motion>", self._on_motion)
        w.bind("<ButtonRelease-1>", self._on_release)
        w.bind("<Button-3>", self._open_context_menu)
        w.bind("<Double-Button-1>", lambda _e: self.cycle_core_mode())

        self._ctx_menu = tk.Menu(
            w,
            tearoff=0,
            bg="#161829",
            fg="#F8FAFC",
            activebackground="#4C1D95",
            activeforeground="#FFFFFF",
            font=("Segoe UI", 9),
        )
        self._ctx_menu.add_command(label="🖼️ Chọn Ảnh / GIF Trong Vòng Tròn...", command=self.choose_media_file)
        self._ctx_menu.add_command(label="🌈 Đổi chế độ 64 Màu / Màu Neon Mặc Định", command=self._toggle_color_mode_from_ctx)
        self._ctx_menu.add_separator()
        self._ctx_menu.add_command(label="🎞️ Lõi: Ảnh / GIF", command=lambda: self.set_core_mode("media"))
        self._ctx_menu.add_command(label="🕒 Lõi: Đồng hồ tối giản", command=lambda: self.set_core_mode("clock"))
        self._ctx_menu.add_command(label="⭕ Lõi: Trống (chỉ vòng sóng)", command=lambda: self.set_core_mode("none"))
        self._ctx_menu.add_separator()
        self._ctx_menu.add_command(label="🧲 Tự căn giữa theo Con Mèo", command=lambda: self.set_follow_cat(True))
        self._ctx_menu.add_command(label="🙈 Ẩn Vòng Tròn Sóng Nhạc", command=self.stop)

        self._win = w
        self._hwnd = self._apply_layered_interactive_win32(w)
        self._dib = self._create_dib_surface(self.CANVAS_SIZE, self.CANVAS_SIZE)
        if lift_above is not None:
            try:
                w.lift(lift_above)
            except Exception:
                pass

        self._start_mono = time.monotonic()
        self._last_frame_mono = self._start_mono
        self.active = True
        self._tick_draw()
        print(
            f"[CIRCULAR-VIS] Started 4-Layer 360° Halo Circle ({self.CANVAS_SIZE}x{self.CANVAS_SIZE}, {self.NUM_BARS} rays, core={self.core_mode}, WASAPI AGC)",
            flush=True,
        )
        return True

    def stop(self):
        self.active = False
        if self._tick_job is not None:
            try:
                self.root.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None
        bus = getattr(self.pet, "audio_bus", None)
        if bus is not None and hasattr(bus, "release"):
            bus.release("circular_visualizer")
        self._free_dib(self._dib)
        self._dib = None
        self._hwnd = 0
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:
                pass
            self._win = None
        self._ctx_menu = None
        self._burst_particles.clear()

    def toggle(self, lift_above=None):
        if self.active:
            self.stop()
            return False
        return self.start(lift_above=lift_above)

    def destroy(self):
        self.stop()
