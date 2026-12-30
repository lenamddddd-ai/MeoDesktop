# -*- coding: utf-8 -*-
"""
================================================================================
🌊 4-EDGE 64-COLOR SPECTRUM BARS V2 — Dải Cột Sóng 4 Cạnh Rực Rỡ (40-100px) + Sparks
  - Vẽ dải cột/tia phổ mật độ cao (cột 3px, hở 2px) dọc cả 4 cạnh (Trên / Dưới / Trái / Phải)
    bắn hướng vào trong màn hình:
      + Khi có nhạc: các đỉnh sóng vọt cao rõ rệt (`~40px -> 100px`) theo WASAPI Loopback FFT + AGC
        (`fast attack 0.65 / smooth decay 0.18`), có lớp lõi sáng sắc nét + neon glow/bloom 1/4-res
        + hạt tia lửa sáng (sparks) bắn nhẹ ra từ đỉnh sóng khi Bass đập mạnh.
      + Khi im lặng: tự hạ mượt về đường viền sáng mảnh sát mép (`~3-4px`).
  - Bảng LUT 64 màu chuyển sắc liên tục (`PALETTE_64_LUT`: Cyan -> Xanh dương -> Tím -> Hồng Neon
    -> Cam -> Vàng -> Xanh ngọc -> Cyan) chảy đều quanh 4 cạnh, trượt pha mượt và nhấn sáng khi beat drop.
  - Hỗ trợ chuyển đổi giữa 🌈 64 Màu Đa Sắc và 💎 Bảng Màu Neon Mặc Định (Cyan #00F5D4 -> Tím #C77DFF).
  - Xuyên chuột 100% (`WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_TOPMOST`) qua Win32 `UpdateLayeredWindow`.
================================================================================
"""

import colorsys
import ctypes
import math
import random
import sys
import time

if sys.platform == "win32":
    from ctypes import wintypes
else:
    wintypes = None
import tkinter as tk
import numpy as np
from PIL import Image, ImageFilter


def _build_64_spectrum_lut():
    """Tạo bảng LUT 64 màu cầu vồng neon (Cyan -> Blue -> Purple -> Pink -> Orange -> Yellow -> Green -> Cyan)."""
    stops = (
        (0.00, (0, 245, 212)),    # Cyan neon
        (0.14, (56, 138, 255)),   # Electric Blue
        (0.28, (155, 81, 255)),   # Neon Violet
        (0.42, (255, 46, 178)),   # Hot Neon Pink
        (0.57, (255, 112, 42)),   # Neon Orange
        (0.71, (255, 224, 48)),   # Vivid Yellow-Gold
        (0.85, (34, 238, 138)),   # Neon Emerald / Mint
        (1.00, (0, 245, 212)),    # Loop smoothly back to Cyan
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
PALETTE_64_RGB_NP = np.asarray(PALETTE_64_COLORS, dtype=np.float32)  # (64, 3) RGB

DEFAULT_EDGE_COLORS = ("#00F5D4", "#C77DFF")  # Cyan neon -> Tím neon cố định (không phụ thuộc Theme)

VISUALIZER_4_EDGES_CONFIG = {
    "enabled": True,
    "color_64_cycle": True,   # True: 64 Màu Đa Sắc | False: Bảng Màu Neon Mặc Định
    "bar_width": 3,           # Bề rộng mỗi tia cột phổ (px)
    "bar_gap": 2,             # Khoảng hở giữa 2 cột (px) -> pitch = 5px (mật độ cao!)
    "bar_min_idle": 3.5,      # Độ dày viền mảnh khi im lặng (px)
    "wave_amplitude_min": 40, # Độ vươn tối thiểu các đỉnh sóng khi có nhạc (px)
    "wave_amplitude_max": 100,# Độ vươn tối đa các đỉnh sóng khi nhạc mạnh/bass (px)
    "attack": 0.65,           # Fast attack bén theo nhịp trống
    "decay": 0.18,            # Smooth decay hạ mượt
    "default_colors": list(DEFAULT_EDGE_COLORS),
}


def _hex_to_rgb(hx):
    s = str(hx or "#00F5D4").strip().lstrip("#")
    if len(s) != 6:
        return (0, 245, 212)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _lerp_rgb(c0, c1, t):
    t = max(0.0, min(1.0, float(t)))
    inv = 1.0 - t
    return (
        int(round(c0[0] * inv + c1[0] * t)),
        int(round(c0[1] * inv + c1[1] * t)),
        int(round(c0[2] * inv + c1[2] * t)),
    )


def sample_64_color(pos_float):
    """Nội suy mượt màu RGB tại vị trí thực `pos_float` trong bảng 64 màu LUT."""
    p = float(pos_float) % 64.0
    i0 = int(p)
    i1 = (i0 + 1) % 64
    frac = p - i0
    return _lerp_rgb(PALETTE_64_COLORS[i0], PALETTE_64_COLORS[i1], frac)


def sample_64_array_rgb(positions_1d):
    """Lấy mảng màu `(N, 3) float32` RGB cực nhanh từ bảng LUT 64 màu bằng NumPy."""
    p = np.mod(positions_1d, 64.0)
    i0 = p.astype(np.int32)
    i1 = (i0 + 1) & 63
    frac = (p - i0)[:, None]
    return PALETTE_64_RGB_NP[i0] * (1.0 - frac) + PALETTE_64_RGB_NP[i1] * frac


class Edge4WaveVisualizerOverlay:
    """
    Viền cột sóng phổ 4 cạnh toàn màn hình (Trên / Dưới / Trái / Phải) mật độ cao bắn vào trong:
      - Cột 3px / hở 2px, cao 40..100px khi có nhạc (WASAPI Loopback FFT + AGC), hạ mượt còn ~3.5px khi im lặng.
      - Lớp bloom/glow 1/4-res GaussianBlur + lõi sáng sắc nét + tia lửa sparks bắn từ đỉnh sóng khi Bass đập.
      - Bảng 64 màu chuyển động mượt quanh 4 cạnh (hoặc chuyển về màu Theme hiện tại).
      - Xuyên chuột 100% (`WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_TOPMOST`) qua `UpdateLayeredWindow`.
    """

    STRIP_DEPTH = 112         # Chứa gọn đỉnh sóng tới 100px + hào quang & sparks không bị cắt
    FPS_MS = 33               # ~30 FPS mượt mà
    MAX_SPARKS_PER_EDGE = 20

    def __init__(self, pet_app, config=None):
        self.pet = pet_app
        self.root = pet_app.root
        self.config = dict(VISUALIZER_4_EDGES_CONFIG)
        if isinstance(config, dict):
            self.config.update(config)

        self.enabled_pref = bool(self.config.get("enabled", True))
        self.color_64_mode = bool(self.config.get("color_64_cycle", True))
        self.active = False

        self._sw = 1920
        self._sh = 1080
        self._wins = {}
        self._hwnds = {}
        self._dibs = {}
        self._tick_job = None

        self._color_pos = 0.0
        self._color_vel = 0.0
        self._prev_bass = 0.0
        self._beat_flash = 0.0
        self._last_beat_mono = 0.0
        self._last_tick_mono = 0.0

        # Trạng thái chiều cao mượt cho từng cột trên 4 cạnh (khởi tạo động theo độ phân giải)
        self._bar_state = {}
        self._edge_geom_cache = {}
        self._sparks = {"top": [], "right": [], "bottom": [], "left": []}

    # ------------------------------------------------------------------
    # WIN32 CLICK-THROUGH PER-PIXEL ALPHA HELPERS
    # ------------------------------------------------------------------
    @staticmethod
    def _get_top_hwnd(w):
        user32 = ctypes.windll.user32
        hwnd = int(w.winfo_id())
        return int(user32.GetAncestor(hwnd, 2) or user32.GetParent(hwnd) or hwnd)

    @classmethod
    def _apply_clickthrough_win32(cls, w):
        try:
            user32 = ctypes.windll.user32
            top_hwnd = cls._get_top_hwnd(w)
            GWL_EXSTYLE = -20
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_LAYERED = 0x00080000
            WS_EX_NOACTIVATE = 0x08000000
            flags = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            ex = user32.GetWindowLongW(top_hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(top_hwnd, GWL_EXSTYLE, ex | flags)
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

    def get_current_64_colors(self):
        """Trả về 3 màu đồng bộ từ vòng 64 màu hiện tại cho các widget/vòng tròn dùng chung."""
        p = self._color_pos
        return (sample_64_color(p), sample_64_color(p + 16.0), sample_64_color(p + 32.0))

    def _get_default_color_pair(self):
        pair = self.config.get("default_colors", DEFAULT_EDGE_COLORS)
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            return _hex_to_rgb(pair[0]), _hex_to_rgb(pair[1])
        return _hex_to_rgb(DEFAULT_EDGE_COLORS[0]), _hex_to_rgb(DEFAULT_EDGE_COLORS[1])

    def _read_audio_bus(self):
        """Lấy phổ FFT 64 dải thực tế từ `pet.audio_bus` (WASAPI Loopback Output + AGC)."""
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

    def _get_edge_geom(self, edge_name):
        horiz = edge_name in ("top", "bottom")
        length = self._sw if horiz else self._sh
        bw = max(2, int(self.config.get("bar_width", 3)))
        gap = max(1, int(self.config.get("bar_gap", 2)))
        pitch = bw + gap
        key = (edge_name, length, bw, gap)
        cached = self._edge_geom_cache.get(key)
        if cached is not None:
            return cached

        n_bars = max(16, (length + gap) // pitch)
        # Mảng ánh xạ mỗi pixel dọc cạnh -> chỉ số thanh & mặt nạ khe hở 2px
        x_idx = np.arange(length, dtype=np.int32)
        bar_idx_per_px = np.minimum(n_bars - 1, x_idx // pitch)
        is_bar_px = (x_idx % pitch) < bw
        u_bars = np.linspace(0.0, 1.0, n_bars, dtype=np.float32)

        # Tạo dạng sóng nhiều cụm đỉnh phổ sắc nét (đỉnh nhọn cao 80-100px xen kẽ thung lũng sâu 12-25px như ảnh mẫu!)
        n_clusters = 5.0 if horiz else 3.0
        phase_f = np.abs(np.sin(u_bars * math.pi * n_clusters))
        spec_u = np.clip(1.0 - phase_f, 0.0, 1.0)
        # Biến thiên gai góc + vát nhẹ 4 góc (6% mỗi đầu) để 4 cạnh không chồng chéo nhau ở góc màn hình
        micro_env = 0.28 + 0.72 * np.power(np.abs(np.sin(u_bars * math.pi * (n_clusters * 2.5) + 0.35)), 1.35)
        corner_taper = np.minimum(1.0, np.minimum(u_bars, 1.0 - u_bars) / 0.065)
        micro_env = micro_env * (0.14 + 0.86 * corner_taper)

        geom = {
            "horiz": horiz,
            "length": length,
            "n_bars": n_bars,
            "bar_idx_per_px": bar_idx_per_px,
            "is_bar_px": is_bar_px,
            "u_bars": u_bars,
            "spec_u": spec_u,
            "micro_env": micro_env,
        }
        self._edge_geom_cache[key] = geom
        return geom

    def _step_bars_and_sparks(self, dt, now_m, bands, bass, mid, treb, audio_live):
        """Cập nhật chiều cao từng cột trên 4 cạnh (fast attack 0.65 / smooth decay 0.18), trượt 64 màu & bắn sparks."""
        atk = float(self.config.get("attack", 0.65))
        dec = float(self.config.get("decay", 0.18))
        idle_h = float(self.config.get("bar_min_idle", 3.5))
        max_h = float(self.config.get("wave_amplitude_max", 100.0))

        # Phát hiện cú đánh Bass mạnh -> tăng tốc trượt 64 màu + nhấn sáng + bắn sparks
        bass_delta = max(0.0, bass - self._prev_bass)
        self._prev_bass = bass
        is_beat = bool(
            audio_live
            and (bass_delta > 0.075 or (bass > 0.54 and (now_m - self._last_beat_mono) > 0.28))
            and (now_m - self._last_beat_mono) > 0.16
        )
        if is_beat:
            self._last_beat_mono = now_m
            self._color_vel = min(16.0, self._color_vel + 7.5)
            self._beat_flash = min(1.0, 0.55 + 0.45 * bass)
            self._spawn_sparks(bass)
        else:
            self._beat_flash *= max(0.0, 1.0 - dt * 5.0)

        self._color_pos = (self._color_pos + dt * ((2.6 if audio_live else 1.1) + self._color_vel)) % 64.0
        self._color_vel *= max(0.0, 1.0 - dt * 3.6)

        bands_np = np.asarray(bands, dtype=np.float32) if bands else np.zeros(64, dtype=np.float32)
        n_b = len(bands_np)
        b_coords = np.linspace(0.0, 1.0, n_b, dtype=np.float32)

        for name in ("top", "right", "bottom", "left"):
            g = self._get_edge_geom(name)
            nb = g["n_bars"]
            st = self._bar_state.get(name)
            if st is None or len(st) != nb:
                st = np.full(nb, idle_h, dtype=np.float32)

            if audio_live:
                # Lấy năng lượng phổ FFT cho từng thanh với độ tương phản đỉnh-thung lũng sắc nét như ảnh mẫu
                vals = np.interp(g["spec_u"], b_coords, bands_np).astype(np.float32)
                hi_comp = 1.0 + 0.45 * (g["spec_u"] ** 1.1)
                shaped = np.clip(np.power(np.clip(vals, 0.0, 1.0), 1.25) * hi_comp * g["micro_env"], 0.0, 1.25)
                punch = (bass * 0.58 + mid * 0.25 + treb * 0.17) * (0.10 + 0.90 * shaped)
                raw_h = idle_h + (shaped * 78.0 + punch * 38.0)
                targets = np.clip(raw_h, idle_h + 2.0, max_h)
            else:
                targets = np.full(nb, idle_h, dtype=np.float32)

            # Fast Attack (0.65) / Smooth Decay (0.18) bằng NumPy vectorized!
            alpha = np.where(targets > st, atk, dec).astype(np.float32)
            st = st + (targets - st) * alpha
            self._bar_state[name] = st

            # Cập nhật hạt sparks bắn ra từ đỉnh sóng
            alive = []
            for sp in self._sparks[name]:
                sp["age"] += dt
                sp["u"] += sp["vu"] * dt
                sp["d"] += sp["vd"] * dt
                sp["vd"] *= 0.93
                if sp["age"] < sp["max_age"] and 0.01 <= sp["u"] <= 0.99 and 4.0 <= sp["d"] < (self.STRIP_DEPTH - 3.0):
                    alive.append(sp)
            self._sparks[name] = alive

    def _spawn_sparks(self, bass):
        """Bắn hạt tia lửa sáng từ các đỉnh cột sóng cao nhất trên 4 cạnh khi Bass đập mạnh."""
        cnt = 4 if bass > 0.68 else 2
        for name in ("top", "right", "bottom", "left"):
            st = self._bar_state.get(name)
            if st is None or len(st) == 0:
                continue
            lst = self._sparks[name]
            nb = len(st)
            for _ in range(cnt):
                if len(lst) >= self.MAX_SPARKS_PER_EDGE:
                    break
                # Chọn các cột đang vươn cao làm điểm bắn spark
                idx = random.randint(0, nb - 1)
                h_val = float(st[idx])
                if h_val < 18.0:
                    idx = int(np.argmax(st))
                    h_val = float(st[idx])
                lst.append({
                    "u": idx / float(max(1, nb - 1)),
                    "d": min(self.STRIP_DEPTH - 12.0, h_val + 2.0),
                    "vu": random.uniform(-0.035, 0.035),
                    "vd": random.uniform(32.0, 68.0) * (0.75 + 0.45 * bass),
                    "r": random.choice((1, 2)),
                    "age": 0.0,
                    "max_age": random.uniform(0.35, 0.68),
                })

    def _get_edge_color_lut(self, edge_name, length):
        """Trả về mảng màu RGB `(length, 3) float32` cho cạnh hiện tại (64 màu cầu vồng liên tục hoặc 2 màu Theme)."""
        u = np.linspace(0.0, 1.0, length, dtype=np.float32)
        if self.color_64_mode:
            # 64 màu chảy liền mạch trọn vòng 4 cạnh: Top(0..24), Right(24..36), Bottom(36..60), Left(60..64+0)
            spans = {
                "top": (0.0, 32.0),
                "right": (32.0, 44.0),
                "bottom": (64.0, 32.0),   # Chảy đối xứng cầu vồng rất bắt mắt như ảnh mẫu
                "left": (0.0, 16.0),
            }
            s0, s1 = spans[edge_name]
            pos = self._color_pos + s0 + u * (s1 - s0)
            return sample_64_array_rgb(pos)
        c0, c1 = self._get_default_color_pair()
        c0_np = np.array(c0, dtype=np.float32)
        c1_np = np.array(c1, dtype=np.float32)
        return c0_np[None, :] * (1.0 - u[:, None]) + c1_np[None, :] * u[:, None]

    def _render_edge_bgra_direct(self, edge_name, dst_bgra=None):
        """
        Render 1 cạnh cột sóng phổ 40..100px + neon bloom 1/4-res + sparks thẳng vào Premultiplied BGRA.
        Hoàn toàn vectorized bằng NumPy (0 vòng lặp qua hàng trăm cột -> ~3ms/cạnh!).
        """
        g = self._get_edge_geom(edge_name)
        horiz = g["horiz"]
        length = g["length"]
        depth = self.STRIP_DEPTH
        w = length if horiz else depth
        h = depth if horiz else length

        st = self._bar_state.get(edge_name)
        if st is None or len(st) != g["n_bars"]:
            st = np.full(g["n_bars"], float(self.config.get("bar_min_idle", 3.5)), dtype=np.float32)

        # Chiều cao cột tại từng pixel dọc cạnh
        h_per_px = st[g["bar_idx_per_px"]]                  # (length,) float32
        bar_mask_1d = g["is_bar_px"]                        # (length,) bool

        # 1. Tính ở nửa độ sâu (56 bước dọc 2px, giữ 100% sắc nét 1:1 theo chiều ngang của từng cột 3px/2px!)
        #    -> giảm 2x số pixel tính toán, tổng cả 4 cạnh toàn màn hình chỉ ~12-16ms (~60 FPS)!
        half_d = depth // 2
        if edge_name in ("bottom", "right"):
            d_axis = np.arange(depth - 1, -1, -2, dtype=np.float32)   # (56,)
        else:
            d_axis = np.arange(0, depth, 2, dtype=np.float32)         # (56,)

        k_w = 15
        pad_h = np.pad(h_per_px, k_w // 2, mode="edge")
        csum = np.cumsum(np.insert(pad_h, 0, 0.0), dtype=np.float32)
        h_smooth = (csum[k_w:] - csum[:-k_w]) * (1.0 / float(k_w))
        h_env = np.maximum(h_per_px, h_smooth * 1.08)

        if horiz:
            d_grid = d_axis[:, None]                        # (56, 1)
            h_grid = h_per_px[None, :]                      # (1, length)
            m_grid = bar_mask_1d[None, :]                   # (1, length)
            h_env_grid = h_env[None, :]                     # (1, length)
        else:
            d_grid = d_axis[None, :]                        # (1, 56)
            h_grid = h_per_px[:, None]                      # (length, 1)
            m_grid = bar_mask_1d[:, None]                   # (length, 1)
            h_env_grid = h_env[:, None]                     # (length, 1)

        # Lớp lõi cột sóng sắc nét (3px cột / 2px hở) + viền gốc 3px sát mép
        core_a = np.where((d_grid < h_grid) & m_grid, np.clip((h_grid - d_grid) * 0.5, 0.0, 1.0), 0.0)
        core_a = np.where(d_grid < 3.5, 1.0, core_a)

        # Lớp hào quang Neon Bloom mượt lan tỏa +14px quanh đỉnh và khe cột
        g_out = np.clip(1.0 - np.maximum(0.0, d_grid - h_env_grid) * 0.072, 0.0, 1.0)
        glow_a = (g_out * g_out) * (0.46 + 0.16 * self._beat_flash) * np.clip(h_env_grid * 0.08, 0.35, 1.0)
        out_a = np.maximum(core_a, glow_a)

        # 2. Tô bảng 64 màu cầu vồng (hoặc Theme) + nhấn sáng trắng ở mũi cột & gốc mép
        rgb_1d = self._get_edge_color_lut(edge_name, length)
        if horiz:
            r_2d, g_2d, b_2d = rgb_1d[None, :, 0], rgb_1d[None, :, 1], rgb_1d[None, :, 2]
            half_buf = np.empty((half_d, w, 4), dtype=np.uint8)
        else:
            r_2d, g_2d, b_2d = rgb_1d[:, None, 0], rgb_1d[:, None, 1], rgb_1d[:, None, 2]
            half_buf = np.empty((h, half_d, 4), dtype=np.uint8)

        hi = core_a * (46.0 + 44.0 * self._beat_flash)
        half_buf[:, :, 0] = (np.minimum(255.0, b_2d + hi) * out_a).astype(np.uint8)
        half_buf[:, :, 1] = (np.minimum(255.0, g_2d + hi) * out_a).astype(np.uint8)
        half_buf[:, :, 2] = (np.minimum(255.0, r_2d + hi) * out_a).astype(np.uint8)
        half_buf[:, :, 3] = (out_a * 255.0).astype(np.uint8)

        out = dst_bgra if dst_bgra is not None else np.empty((h, w, 4), dtype=np.uint8)
        if horiz:
            out.reshape(half_d, 2, w, 4)[:] = half_buf[:, None, :, :]
        else:
            out.reshape(h, half_d, 2, 4)[:] = half_buf[:, :, None, :]

        # 4. Vẽ hạt tia lửa sáng (sparks) bắn ra từ đỉnh sóng
        sparks = self._sparks.get(edge_name)
        if sparks:
            for sp in sparks:
                fade = max(0.0, 1.0 - (sp["age"] / max(0.05, sp["max_age"])))
                if fade <= 0.04:
                    continue
                pos_along = int(round(sp["u"] * (length - 1)))
                pos_depth = int(round(((depth - 1.0) - sp["d"]) if edge_name in ("bottom", "right") else sp["d"]))
                sx = pos_along if horiz else pos_depth
                sy = pos_depth if horiz else pos_along
                sr = int(sp["r"])
                y0, y1 = max(0, sy - sr), min(h, sy + sr + 1)
                x0, x1 = max(0, sx - sr), min(w, sx + sr + 1)
                if y1 <= y0 or x1 <= x0:
                    continue
                c_base = rgb_1d[min(length - 1, max(0, pos_along))]
                sa_u8 = int(min(255, round(250 * fade)))
                pr = int(min(255, (c_base[0] * 0.55 + 255.0 * 0.45)) * sa_u8) // 255
                pg = int(min(255, (c_base[1] * 0.55 + 255.0 * 0.45)) * sa_u8) // 255
                pb = int(min(255, (c_base[2] * 0.55 + 255.0 * 0.45)) * sa_u8) // 255
                out[y0:y1, x0:x1, 0] = np.maximum(out[y0:y1, x0:x1, 0], pb)
                out[y0:y1, x0:x1, 1] = np.maximum(out[y0:y1, x0:x1, 1], pg)
                out[y0:y1, x0:x1, 2] = np.maximum(out[y0:y1, x0:x1, 2], pr)
                out[y0:y1, x0:x1, 3] = np.maximum(out[y0:y1, x0:x1, 3], sa_u8)

        return out

    def render_edge_into_dib(self, edge_name, dst_bgra):
        self._render_edge_bgra_direct(edge_name, dst_bgra=dst_bgra)

    def render_edge_rgba(self, edge_name):
        """Render 1 cạnh dạng PIL RGBA (dùng cho xem trước / QA)."""
        bgra = self._render_edge_bgra_direct(edge_name, dst_bgra=None)
        a = bgra[:, :, 3:4].astype(np.float32)
        safe_a = np.maximum(1.0, a)
        rgba = np.empty_like(bgra)
        rgba[:, :, 0] = np.clip(bgra[:, :, 2].astype(np.float32) * 255.0 / safe_a[:, :, 0], 0, 255).astype(np.uint8)
        rgba[:, :, 1] = np.clip(bgra[:, :, 1].astype(np.float32) * 255.0 / safe_a[:, :, 0], 0, 255).astype(np.uint8)
        rgba[:, :, 2] = np.clip(bgra[:, :, 0].astype(np.float32) * 255.0 / safe_a[:, :, 0], 0, 255).astype(np.uint8)
        rgba[:, :, 3] = bgra[:, :, 3]
        return Image.fromarray(rgba, "RGBA")

    def _tick_draw(self):
        self._tick_job = None
        if not self.active:
            return
        try:
            now_m = time.monotonic()
            dt = max(0.01, min(0.08, now_m - self._last_tick_mono)) if self._last_tick_mono > 0 else 0.033
            self._last_tick_mono = now_m

            bands, bass, mid, treb, audio_live = self._read_audio_bus()
            self._step_bars_and_sparks(dt, now_m, bands, bass, mid, treb, audio_live)

            pos_map = (
                ("top", 0, 0),
                ("right", self._sw - self.STRIP_DEPTH, 0),
                ("bottom", 0, self._sh - self.STRIP_DEPTH),
                ("left", 0, 0),
            )
            for name, gx, gy in pos_map:
                hwnd = self._hwnds.get(name, 0)
                dib = self._dibs.get(name)
                if hwnd and dib:
                    self.render_edge_into_dib(name, dib["arr"])
                    self._present_ulw(hwnd, dib, gx, gy)
        except Exception as exc:
            print(f"[EDGE4-VIS] Render tick error: {exc}", flush=True)

        if self.active:
            try:
                self._tick_job = self.root.after(self.FPS_MS, self._tick_draw)
            except Exception:
                self._tick_job = None

    def set_color_64_mode(self, enabled):
        self.color_64_mode = bool(enabled)
        return self.color_64_mode

    def toggle_color_64_mode(self):
        return self.set_color_64_mode(not self.color_64_mode)

    def start(self, lift_above=None):
        if sys.platform != "win32":
            return False
        bus = getattr(self.pet, "audio_bus", None)
        if bus is not None and hasattr(bus, "acquire"):
            bus.acquire("edge_4_visualizer")

        if self.active:
            if lift_above is not None:
                for w in self._wins.values():
                    try:
                        w.lift(lift_above)
                    except Exception:
                        pass
            return True

        self._sw = max(640, int(self.root.winfo_screenwidth()))
        self._sh = max(480, int(self.root.winfo_screenheight()))
        self._last_tick_mono = time.monotonic()
        self._edge_geom_cache.clear()
        self._bar_state.clear()
        d = self.STRIP_DEPTH
        geoms = {
            "top": (self._sw, d, 0, 0),
            "bottom": (self._sw, d, 0, self._sh - d),
            "left": (d, self._sh, 0, 0),
            "right": (d, self._sh, self._sw - d, 0),
        }

        for name, (w_px, h_px, gx, gy) in geoms.items():
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.configure(bg="#000000")
            try:
                win.attributes("-topmost", True)
            except tk.TclError:
                pass
            try:
                win.attributes("-toolwindow", True)
            except tk.TclError:
                pass
            win.geometry(f"{w_px}x{h_px}+{gx}+{gy}")
            win.update_idletasks()
            hwnd = self._apply_clickthrough_win32(win)
            dib = self._create_dib_surface(w_px, h_px)
            if lift_above is not None:
                try:
                    win.lift(lift_above)
                except Exception:
                    pass
            self._wins[name] = win
            self._hwnds[name] = hwnd
            self._dibs[name] = dib

        self.active = True
        self._tick_draw()
        mode_s = "64-Color Rainbow" if self.color_64_mode else "Default Neon Cyan-Purple"
        print(f"[EDGE4-VIS] Started 4-Edge Spectrum Bars ({self._sw}x{self._sh}, {mode_s}, 40-100px inward, 100% click-through)", flush=True)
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
            bus.release("edge_4_visualizer")
        for dib in self._dibs.values():
            self._free_dib(dib)
        self._dibs.clear()
        self._hwnds.clear()
        for win in self._wins.values():
            try:
                win.destroy()
            except Exception:
                pass
        self._wins.clear()
        for k in self._sparks:
            self._sparks[k].clear()

    def toggle(self, lift_above=None):
        if self.active:
            self.enabled_pref = False
            self.stop()
            return False
        self.enabled_pref = True
        return self.start(lift_above=lift_above)

    def destroy(self):
        self.stop()
