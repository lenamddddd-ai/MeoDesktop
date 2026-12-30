import sys
# -*- coding: utf-8 -*-
"""
================================================================================
⏱️ 3D LED NEON FOCUS CLOCK + FLYING NEON BUTTERFLIES & BEES (Ctrl+Alt+C)
  - Module độc lập 100%, không phụ thuộc Âm Nhạc hay Sticky Notes.
  - Cửa sổ tổng 420 x 240 px trong suốt hoàn toàn qua Win32 UpdateLayeredWindow
    (32-bit premultiplied BGRA), khối đồng hồ 3D vát cạnh trung tâm ~244 x 94 px
    đối xứng gọn gàng (KHÔNG nút tròn hay tai nhô ra).
  - 4 chữ số 7-segment 3D LED nghiêng nhẹ kiểu ảnh mẫu, thanh tắt tối sẫm, thanh
    sáng có hào quang neon + lõi trắng rực rỡ, 2 chấm giữa vàng ấm nhấp nháy mượt.
  - Đàn 6 bướm neon + 5 ong neon bay lượn tự nhiên quanh đồng hồ theo quỹ đạo
    Lissajous/Sinusoid đa hài, đập cánh mềm mại, vệt sáng mờ + hạt bụi phấn 3D.
  - Morph Toggle: bật -> ẩn Con Mèo, hiện đồng hồ tại tọa độ (x, y) của Mèo;
    tắt (Ctrl+Alt+C hoặc chuột phải -> Quay Lại Con Mèo) -> trả lại Con Mèo.
================================================================================
"""

import ctypes
from datetime import datetime
import json
import math
import os
import random
import time

if sys.platform == "win32":
    from ctypes import wintypes
else:
    wintypes = None
import tkinter as tk
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageTk


# Bảng mã 7-segment chuẩn: (a=top, b=top-right, c=bot-right, d=bot, e=bot-left, f=top-left, g=mid)
SEG_MAP = {
    "0": (1, 1, 1, 1, 1, 1, 0),
    "1": (0, 1, 1, 0, 0, 0, 0),
    "2": (1, 1, 0, 1, 1, 0, 1),
    "3": (1, 1, 1, 1, 0, 0, 1),
    "4": (0, 1, 1, 0, 0, 1, 1),
    "5": (1, 0, 1, 1, 0, 1, 1),
    "6": (1, 0, 1, 1, 1, 1, 1),
    "7": (1, 1, 1, 0, 0, 0, 0),
    "8": (1, 1, 1, 1, 1, 1, 1),
    "9": (1, 1, 1, 1, 0, 1, 1),
}

NEON_PALETTES = (
    {
        "key": "rainbow",
        "name": "Cầu Vồng",
        # Đúng thứ tự ảnh mẫu: số 1 Hồng neon, số 2 Cyan neon, 2 chấm Vàng ấm, số 3 Cyan neon, số 4 Tím neon
        "digits": (
            (255, 72, 168),   # D0: Hồng neon rực rỡ
            (0, 229, 255),    # D1: Xanh cyan neon
            (0, 229, 255),    # D2: Xanh cyan neon
            (196, 82, 255),   # D3: Tím neon
        ),
        "colon": (255, 209, 102),  # Vàng ấm
    },
    {
        "key": "white",
        "name": "Trắng Sáng",
        "digits": (
            (236, 248, 255),
            (220, 244, 255),
            (220, 244, 255),
            (236, 248, 255),
        ),
        "colon": (255, 245, 210),
    },
    {
        "key": "purple",
        "name": "Tím Đêm",
        "digits": (
            (224, 102, 255),
            (168, 85, 247),
            (139, 92, 246),
            (217, 70, 239),
        ),
        "colon": (240, 171, 252),
    },
)

BUTTERFLY_COLORS = (
    (0, 234, 255),     # Xanh cyan
    (255, 92, 184),    # Hồng neon
    (176, 118, 255),   # Tím lavender
    (255, 132, 206),   # Hồng phấn
    (155, 130, 255),   # Tím xanh
    (255, 176, 78),    # Vàng cam
)


def _lerp_rgb(c0, c1, t):
    t = max(0.0, min(1.0, float(t)))
    inv = 1.0 - t
    return (
        int(round(c0[0] * inv + c1[0] * t)),
        int(round(c0[1] * inv + c1[1] * t)),
        int(round(c0[2] * inv + c1[2] * t)),
    )


def _rotate_pts(pts, cx, cy, angle_rad):
    ca = math.cos(angle_rad)
    sa = math.sin(angle_rad)
    return [(cx + x * ca - y * sa, cy + x * sa + y * ca) for (x, y) in pts]


# ==============================================================================
# 1. BACKEND — ĐỘNG CƠ ĐỒNG HỒ & QUỸ ĐẠO BAY TỰ NHIÊN ONG BƯỚM 3D
# ==============================================================================
class ClockNatureEngine:
    """Tách biệt hoàn toàn logic mô phỏng ong/bướm, vệt bụi sáng & trạng thái đồng hồ khỏi UI."""

    WIN_W = 420
    WIN_H = 240
    MAX_DUST = 90

    def __init__(self):
        self.palette_idx = 0
        self.nature_enabled = True
        self._rng = random.Random(202612)
        self.creatures = []
        self.dust = []
        self._init_creatures()

    def get_palette(self):
        return NEON_PALETTES[self.palette_idx % len(NEON_PALETTES)]

    def cycle_palette(self):
        self.palette_idx = (self.palette_idx + 1) % len(NEON_PALETTES)
        return self.get_palette()

    def toggle_nature(self):
        self.nature_enabled = not self.nature_enabled
        if not self.nature_enabled:
            self.dust.clear()
        return self.nature_enabled

    def _init_creatures(self):
        self.creatures = []
        rng = self._rng
        cx, cy = self.WIN_W * 0.5, self.WIN_H * 0.5

        # 6 con bướm neon (đủ màu cyan, hồng, tím, vàng cam) bay lượn vòng rộng quanh đồng hồ
        for i in range(6):
            ang0 = (i / 6.0) * math.tau + rng.uniform(-0.25, 0.25)
            self.creatures.append({
                "kind": "butterfly",
                "col": BUTTERFLY_COLORS[i % len(BUTTERFLY_COLORS)],
                "size": rng.uniform(11.5, 16.5),
                "cx": cx + rng.uniform(-22.0, 22.0),
                "cy": cy + rng.uniform(-10.0, 10.0),
                "rx": rng.uniform(138.0, 178.0),
                "ry": rng.uniform(72.0, 96.0),
                "wx": rng.uniform(0.32, 0.54) * (1.0 if i % 2 == 0 else -1.0),
                "wy": rng.uniform(0.45, 0.78),
                "w2": rng.uniform(0.85, 1.35),
                "p1": ang0,
                "p2": rng.uniform(0.0, math.tau),
                "pz": rng.uniform(0.0, math.tau),
                "flap_hz": rng.uniform(5.2, 7.6),
                "flap_p": rng.uniform(0.0, math.tau),
                "x": cx + math.cos(ang0) * 155.0,
                "y": cy + math.sin(ang0) * 82.0,
                "z": 0.75,
                "heading": 0.0,
                "trail": [],
                "dust_cd": rng.uniform(0.02, 0.09),
            })

        # 5 con ong neon nhỏ lấp lánh bay lượn nhanh, mềm mại sát trên/dưới/2 bên đồng hồ
        for i in range(5):
            ang0 = (i / 5.0) * math.tau + 0.4 + rng.uniform(-0.2, 0.2)
            self.creatures.append({
                "kind": "bee",
                "col": (255, 204, 77),
                "wing_col": (128, 245, 255),
                "size": rng.uniform(7.2, 9.2),
                "cx": cx + rng.uniform(-30.0, 30.0),
                "cy": cy + rng.uniform(-14.0, 14.0),
                "rx": rng.uniform(116.0, 166.0),
                "ry": rng.uniform(62.0, 92.0),
                "wx": rng.uniform(0.52, 0.86) * (-1.0 if i % 2 == 0 else 1.0),
                "wy": rng.uniform(0.68, 1.12),
                "w2": rng.uniform(1.20, 1.85),
                "p1": ang0,
                "p2": rng.uniform(0.0, math.tau),
                "pz": rng.uniform(0.0, math.tau),
                "flap_hz": rng.uniform(13.0, 17.5),
                "flap_p": rng.uniform(0.0, math.tau),
                "x": cx + math.cos(ang0) * 140.0,
                "y": cy + math.sin(ang0) * 74.0,
                "z": 0.82,
                "heading": 0.0,
                "trail": [],
                "dust_cd": rng.uniform(0.02, 0.08),
            })

    def step(self, dt, t_el):
        """Cập nhật vị trí quỹ đạo tự nhiên (Lissajous + sóng điều hòa), hướng bay, chiều sâu 3D và bụi phấn neon."""
        if not self.nature_enabled:
            return
        rng = self._rng
        margin_x = 24.0
        margin_y = 22.0

        for cr in self.creatures:
            px, py = cr["x"], cr["y"]
            # Quỹ đạo lượn vòng tự nhiên tránh che trung tâm chữ số (vành đai quanh khối đồng hồ)
            a1 = t_el * cr["wx"] + cr["p1"]
            a2 = t_el * cr["wy"] + cr["p2"]
            wob = 0.16 * math.sin(t_el * cr["w2"] + cr["p2"])
            rx = cr["rx"] * (0.86 + 0.14 * math.sin(t_el * 0.41 + cr["pz"]))
            ry = cr["ry"] * (0.86 + 0.14 * math.cos(t_el * 0.37 + cr["p1"]))

            nx = cr["cx"] + math.cos(a1) * rx + math.sin(a2) * 18.0
            ny = cr["cy"] + math.sin(a1 + wob) * ry + math.cos(a2 * 0.7) * 12.0

            # Đẩy nhẹ ra ngoài vùng lõi đồng hồ (220x82) để bướm/ong bay lượn quanh viền trên/dưới/2 bên rất tự nhiên
            dx_c = nx - self.WIN_W * 0.5
            dy_c = ny - self.WIN_H * 0.5
            ell = (dx_c / 128.0) ** 2 + (dy_c / 56.0) ** 2
            if ell < 1.0 and ell > 1e-4:
                push = 1.0 / math.sqrt(ell)
                nx = self.WIN_W * 0.5 + dx_c * push
                ny = self.WIN_H * 0.5 + dy_c * push

            nx = max(margin_x, min(self.WIN_W - margin_x, nx))
            ny = max(margin_y, min(self.WIN_H - margin_y, ny))

            vx = nx - px
            vy = ny - py
            if vx * vx + vy * vy > 1e-4:
                cr["heading"] = math.atan2(vy, vx)

            cr["x"] = nx
            cr["y"] = ny
            # Chiều sâu 3D z trong [0.58 .. 1.08] tạo hiệu ứng gần-xa mờ/rõ
            cr["z"] = 0.83 + 0.25 * math.sin(t_el * 0.65 + cr["pz"])

            tr = cr["trail"]
            tr.append((nx, ny, cr["z"]))
            if len(tr) > 14:
                del tr[0]

            cr["dust_cd"] -= dt
            if cr["dust_cd"] <= 0.0:
                cr["dust_cd"] = rng.uniform(0.055, 0.13)
                if len(self.dust) < self.MAX_DUST:
                    self.dust.append({
                        "x": nx + rng.uniform(-3.0, 3.0),
                        "y": ny + rng.uniform(-3.0, 3.0),
                        "vx": -vx * rng.uniform(0.8, 2.2) + rng.uniform(-8.0, 8.0),
                        "vy": -vy * rng.uniform(0.8, 2.2) + rng.uniform(-6.0, 10.0),
                        "r": rng.uniform(1.0, 2.3) * cr["z"],
                        "col": cr["col"],
                        "age": 0.0,
                        "max_age": rng.uniform(0.55, 1.15),
                        "star": (rng.random() < 0.24),
                    })

        alive_dust = []
        for p in self.dust:
            p["age"] += dt
            if p["age"] < p["max_age"]:
                p["x"] += p["vx"] * dt
                p["y"] += p["vy"] * dt
                p["vx"] *= 0.94
                p["vy"] *= 0.94
                alive_dust.append(p)
        self.dust = alive_dust


# ==============================================================================
# 2. UI — OVERLAY ĐỒNG HỒ 3D LED NEON + ONG BƯỚM BAY (UpdateLayeredWindow)
# ==============================================================================
class FocusClockOverlay:
    """
    Cửa sổ Đồng Hồ Học 3D LED Neon độc lập (420 x 240 px, nền trong suốt 100%):
      - Morph Toggle với Con Mèo qua `Ctrl+Alt+C` hoặc menu chuột phải.
      - Kéo thả chuột trái di chuyển tự do, chuột phải mở menu 3 lựa chọn gọn.
    """

    WIN_W = ClockNatureEngine.WIN_W   # 420 px
    WIN_H = ClockNatureEngine.WIN_H   # 240 px
    FPS_MS = 33                       # ~30 FPS mượt, nhẹ CPU

    # Kích thước khối đồng hồ trung tâm (~244 x 94 px, hoàn toàn đối xứng, không tai/nút phụ)
    CLOCK_W = 244
    CLOCK_H = 94

    def __init__(self, pet_app):
        self.pet = pet_app
        self.root = pet_app.root
        self.engine = ClockNatureEngine()

        if getattr(sys, "frozen", False):
            proj_dir = os.path.dirname(os.path.abspath(sys.executable))
        else:
            mod_dir = os.path.dirname(os.path.abspath(__file__))
            proj_dir = os.path.dirname(os.path.dirname(mod_dir))
        self.config_path = os.path.join(proj_dir, "data", "focus_clock_pos.json")

        self.active = False
        self._win = None
        self._hwnd = 0
        self._dib = None
        self._tick_job = None
        self._ctx_menu = None

        self._x = None
        self._y = None
        self._has_saved_pos = False
        self._dragging = False
        self._drag_off_x = 0
        self._drag_off_y = 0

        self._start_mono = 0.0
        self._last_mono = 0.0
        self._chassis_cache = {}  # palette_key -> PIL RGBA (WIN_W, WIN_H) thân máy 3D pre-rendered
        self._load_pos()

    def _load_pos(self):
        try:
            if os.path.isfile(self.config_path):
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and "x" in data and "y" in data:
                    self._x = int(data["x"])
                    self._y = int(data["y"])
                    self._has_saved_pos = True
        except Exception:
            pass

    def _save_pos(self):
        if self._x is None or self._y is None:
            return
        try:
            parent = os.path.dirname(os.path.abspath(self.config_path))
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            tmp = f"{self.config_path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"x": int(self._x), "y": int(self._y)}, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.config_path)
            self._has_saved_pos = True
        except Exception as exc:
            print(f"[FOCUS-CLOCK] Failed to save pos: {exc}", flush=True)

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

    # ------------------------------------------------------------------
    # GEOMETRY & 3D TITANIUM CHASSIS + 7-SEGMENT LED RENDERING
    # ------------------------------------------------------------------
    @staticmethod
    def _slant_poly(pts, y_ref, slant=-0.085):
        """Nghiêng nhẹ kiểu chữ số đồng hồ thể thao 3D (~5° giống ảnh mẫu)."""
        return [(x + (y - y_ref) * slant, y) for (x, y) in pts]

    def _digit_boxes(self):
        """Tọa độ đối xứng tuyệt đối của 4 ô bát giác chữ số + khối cầu nối 2 chấm ở giữa."""
        cx = self.WIN_W * 0.5
        cy = self.WIN_H * 0.5
        dw = 52.0
        dh = 92.0
        gap_pair = 4.0
        colon_w = 24.0
        y0 = cy - dh * 0.5
        # Đối xứng 2 bên tâm cx
        x_colon0 = cx - colon_w * 0.5
        x_colon1 = cx + colon_w * 0.5
        x1 = x_colon0 - dw - 2.0
        x0 = x1 - dw - gap_pair
        x2 = x_colon1 + 2.0
        x3 = x2 + dw + gap_pair
        return [(x0, y0, dw, dh), (x1, y0, dw, dh), (x2, y0, dw, dh), (x3, y0, dw, dh)], (x_colon0, y0 + 8.0, x_colon1, y0 + dh - 8.0)

    def _segment_polys(self, x0, y0, dw, dh):
        """Trả về 7 đa giác vát đầu (a..g) nằm gọn trong khung bát giác 3D."""
        pad_x = 10.0
        pad_y = 10.0
        t = 6.2
        half_t = t * 0.5
        lx = x0 + pad_x
        rx = x0 + dw - pad_x
        ty = y0 + pad_y
        by = y0 + dh - pad_y
        my = (ty + by) * 0.5
        g = 2.6  # Khe hở giữa các thanh
        y_ref = (ty + by) * 0.5

        def h_seg(xa, xb, yc):
            pts = [
                (xa + g, yc),
                (xa + g + half_t, yc - half_t),
                (xb - g - half_t, yc - half_t),
                (xb - g, yc),
                (xb - g - half_t, yc + half_t),
                (xa + g + half_t, yc + half_t),
            ]
            return self._slant_poly(pts, y_ref)

        def v_seg(xc, ya, yb):
            pts = [
                (xc, ya + g),
                (xc + half_t, ya + g + half_t),
                (xc + half_t, yb - g - half_t),
                (xc, yb - g),
                (xc - half_t, yb - g - half_t),
                (xc - half_t, ya + g + half_t),
            ]
            return self._slant_poly(pts, y_ref)

        return (
            h_seg(lx, rx, ty),    # a: top
            v_seg(rx, ty, my),    # b: top-right
            v_seg(rx, my, by),    # c: bot-right
            h_seg(lx, rx, by),    # d: bottom
            v_seg(lx, my, by),    # e: bot-left
            v_seg(lx, ty, my),    # f: top-left
            h_seg(lx, rx, my),    # g: middle
        )

    def _get_chassis_rgba(self, pal):
        """Pre-render thân máy vát cạnh 3D xám đen titan lì + rãnh thanh tắt (1 lần mỗi bảng màu -> siêu nhẹ CPU)."""
        pkey = pal["key"]
        cached = self._chassis_cache.get(pkey)
        if cached is not None:
            return cached

        s = 2
        w2, h2 = self.WIN_W * s, self.WIN_H * s
        im2 = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im2)

        boxes, colon_rect = self._digit_boxes()
        # 1. Khối cầu nối 2 chấm ở giữa (xám đen titan vát cạnh)
        cx0, cy0, cx1, cy1 = colon_rect
        y_ref = self.WIN_H * 0.5
        c_poly = self._slant_poly([(cx0, cy0), (cx1, cy0), (cx1, cy1), (cx0, cy1)], y_ref)
        c_poly2 = [(x * s, y * s) for (x, y) in c_poly]
        dr.polygon(c_poly2, fill=(20, 24, 32, 244), outline=(72, 82, 98, 225))

        # 2. Bốn khối bát giác 3D vát cạnh sắc nét cho từng chữ số
        for idx, (bx, by, bw, bh) in enumerate(boxes):
            accent = pal["digits"][idx]
            cham = 9.5
            outer_pts = self._slant_poly([
                (bx + cham, by),
                (bx + bw - cham, by),
                (bx + bw, by + cham),
                (bx + bw, by + bh - cham),
                (bx + bw - cham, by + bh),
                (bx + cham, by + bh),
                (bx, by + bh - cham),
                (bx, by + cham),
            ], y_ref)
            outer2 = [(x * s, y * s) for (x, y) in outer_pts]

            # Bóng đổ 3D nhẹ phía dưới khối
            shd2 = [(x + 3, y + 6) for (x, y) in outer2]
            dr.polygon(shd2, fill=(4, 6, 12, 145))

            # Thân ngoài vát kim loại titan
            dr.polygon(outer2, fill=(32, 37, 47, 248))

            # Mặt vát trong sâu (xám đen titan lì)
            inset = 4.2
            cham_in = 7.0
            inner_pts = self._slant_poly([
                (bx + inset + cham_in, by + inset),
                (bx + bw - inset - cham_in, by + inset),
                (bx + bw - inset, by + inset + cham_in),
                (bx + bw - inset, by + bh - inset - cham_in),
                (bx + bw - inset - cham_in, by + bh - inset),
                (bx + inset + cham_in, by + bh - inset),
                (bx + inset, by + bh - inset - cham_in),
                (bx + inset, by + inset + cham_in),
            ], y_ref)
            inner2 = [(x * s, y * s) for (x, y) in inner_pts]
            dr.polygon(inner2, fill=(16, 19, 26, 250), outline=(54, 62, 76, 210))

            # Viền cạnh trên/ngoài hắt nhẹ ánh neon của chữ số tương ứng (giống ảnh mẫu)
            rim_col = _lerp_rgb((118, 128, 146), accent, 0.42)
            dr.line(outer2 + [outer2[0]], fill=(*rim_col, 235), width=3)

            # Vẽ toàn bộ 7 rãnh thanh LED ở trạng thái TẮT hoàn toàn (màu tối sẫm)
            for seg_pts in self._segment_polys(bx, by, bw, bh):
                sp2 = [(x * s, y * s) for (x, y) in seg_pts]
                dr.polygon(sp2, fill=(24, 28, 37, 235), outline=(38, 44, 56, 180))

        resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
        out = im2.resize((self.WIN_W, self.WIN_H), resample)
        self._chassis_cache[pkey] = out
        return out

    @staticmethod
    def _draw_butterfly(draw_core, draw_glow, cr, t_el, glow_scale=0.5):
        """Vẽ bướm neon cánh mềm mại có nhịp đập cánh & chiều sâu 3D."""
        x, y, z = cr["x"], cr["y"], cr["z"]
        sz = cr["size"] * z
        flap = 0.38 + 0.62 * abs(math.sin(t_el * cr["flap_hz"] + cr["flap_p"]))
        ang = cr["heading"] + math.pi * 0.5
        col = cr["col"]
        hi = _lerp_rgb(col, (255, 255, 255), 0.52)
        alpha = int(max(130, min(252, 238 * z)))

        # Cánh trên & cánh dưới đối xứng 2 bên, co giãn độ mở cánh theo `flap`
        wx_u = sz * flap
        wx_l = sz * 0.68 * flap
        left_upper = _rotate_pts([
            (0.0, -sz * 0.10), (-wx_u * 0.95, -sz * 0.78), (-wx_u * 1.15, -sz * 0.15), (-wx_u * 0.45, sz * 0.16),
        ], x, y, ang)
        right_upper = _rotate_pts([
            (0.0, -sz * 0.10), (wx_u * 0.95, -sz * 0.78), (wx_u * 1.15, -sz * 0.15), (wx_u * 0.45, sz * 0.16),
        ], x, y, ang)
        left_lower = _rotate_pts([
            (0.0, sz * 0.08), (-wx_l * 0.85, sz * 0.18), (-wx_l * 0.68, sz * 0.75), (-wx_l * 0.15, sz * 0.52),
        ], x, y, ang)
        right_lower = _rotate_pts([
            (0.0, sz * 0.08), (wx_l * 0.85, sz * 0.18), (wx_l * 0.68, sz * 0.75), (wx_l * 0.15, sz * 0.52),
        ], x, y, ang)

        # Hào quang mềm ở lớp glow
        gs = glow_scale
        for poly in (left_upper, right_upper, left_lower, right_lower):
            draw_glow.polygon([(px * gs, py * gs) for (px, py) in poly], fill=(*col, int(alpha * 0.62)))

        # Lớp cánh trong mờ + viền neon sáng sắc nét
        for poly in (left_upper, right_upper, left_lower, right_lower):
            draw_core.polygon(poly, fill=(*col, int(alpha * 0.34)), outline=(*hi, alpha))

        # Thân bướm mảnh phát sáng
        body = _rotate_pts([(0.0, -sz * 0.42), (0.0, sz * 0.46)], x, y, ang)
        draw_core.line(body, fill=(255, 255, 255, alpha), width=2)

    @staticmethod
    def _draw_bee(draw_core, draw_glow, cr, t_el, glow_scale=0.5):
        """Vẽ ong neon nhỏ lấp lánh với sọc vàng-đen & đôi cánh cyan rung nhanh."""
        x, y, z = cr["x"], cr["y"], cr["z"]
        sz = cr["size"] * z
        flap = 0.45 + 0.55 * abs(math.sin(t_el * cr["flap_hz"] + cr["flap_p"]))
        ang = cr["heading"]
        col = cr["col"]
        wcol = cr["wing_col"]
        alpha = int(max(145, min(252, 240 * z)))

        gs = glow_scale
        draw_glow.ellipse(((x - sz * 1.1) * gs, (y - sz * 1.1) * gs, (x + sz * 1.1) * gs, (y + sz * 1.1) * gs), fill=(*col, int(alpha * 0.58)))

        # Đôi cánh cyan rung mềm phía trên thân ong
        wy = sz * 0.85 * flap
        w1 = _rotate_pts([(0.0, -sz * 0.15), (-sz * 0.42, -wy - sz * 0.35), (sz * 0.25, -wy - sz * 0.20)], x, y, ang)
        w2 = _rotate_pts([(-sz * 0.12, -sz * 0.10), (-sz * 0.72, -wy * 0.92 - sz * 0.12), (-sz * 0.18, -sz * 0.45)], x, y, ang)
        draw_core.polygon(w1, fill=(*wcol, int(alpha * 0.42)), outline=(220, 252, 255, alpha))
        draw_core.polygon(w2, fill=(*wcol, int(alpha * 0.32)), outline=(*wcol, int(alpha * 0.9)))

        # Thân ong bầu dục vàng neon + 2 sọc tối
        body = _rotate_pts([
            (sz * 0.85, 0.0), (sz * 0.42, -sz * 0.45), (-sz * 0.48, -sz * 0.42),
            (-sz * 0.85, 0.0), (-sz * 0.48, sz * 0.42), (sz * 0.42, sz * 0.45),
        ], x, y, ang)
        draw_core.polygon(body, fill=(*col, alpha), outline=(255, 245, 200, alpha))
        for sx in (-sz * 0.22, sz * 0.16):
            st = _rotate_pts([(sx, -sz * 0.38), (sx, sz * 0.38)], x, y, ang)
            draw_core.line(st, fill=(32, 24, 16, alpha), width=2)

    def render_frame_rgba(self, dt, now_m, force_time_str=None):
        """Render toàn bộ khung hình 420x240 RGBA: Thân máy 3D + LED 7-segment phát sáng + Ong Bướm bay & Bụi phấn."""
        t_el = now_m - self._start_mono
        self.engine.step(dt, t_el)

        pal = self.engine.get_palette()
        now_dt = datetime.now()
        t_str = force_time_str if force_time_str is not None else now_dt.strftime("%H:%M")
        digits_str = f"{t_str.replace(':', ''):0>4}"[:4]
        colon_pulse = 0.55 + 0.45 * math.sin(now_dt.timestamp() * math.pi)  # Nhấp nháy mượt theo giây

        # 1. Lớp hào quang Glow (half-res 210x120 -> GaussianBlur -> upscale BILINEAR cho hiệu năng siêu nhẹ)
        gs = 0.5
        gw, gh = int(self.WIN_W * gs), int(self.WIN_H * gs)
        glow_im = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
        gdr = ImageDraw.Draw(glow_im)

        boxes, colon_rect = self._digit_boxes()

        # Glow cho các thanh LED đang SÁNG
        for idx, (bx, by, bw, bh) in enumerate(boxes):
            ch = digits_str[idx]
            mask = SEG_MAP.get(ch, SEG_MAP["0"])
            col = pal["digits"][idx]
            for seg_i, seg_pts in enumerate(self._segment_polys(bx, by, bw, bh)):
                if mask[seg_i]:
                    gdr.polygon([(px * gs, py * gs) for (px, py) in seg_pts], fill=(*col, 215))

        # Glow cho 2 chấm dọc giữa
        cx_c = (colon_rect[0] + colon_rect[2]) * 0.5
        cy_c = self.WIN_H * 0.5
        ccol = pal["colon"]
        ca_glow = int(130 + 115 * colon_pulse)
        for dy in (-15.0, 15.0):
            rc = 7.0 * gs
            gdr.ellipse((cx_c * gs - rc, (cy_c + dy) * gs - rc, cx_c * gs + rc, (cy_c + dy) * gs + rc), fill=(*ccol, ca_glow))

        # 2. Ghép thân máy 3D + lớp LED lõi sắc nét
        canvas = self._get_chassis_rgba(pal).copy()

        # Vẽ lớp Ong & Bướm phía sau (z < 0.80) vào glow & canvas
        back_creatures = [c for c in self.engine.creatures if c["z"] < 0.80] if self.engine.nature_enabled else []
        front_creatures = [c for c in self.engine.creatures if c["z"] >= 0.80] if self.engine.nature_enabled else []

        # Vẽ vệt bay mờ & bụi phấn neon vào glow
        if self.engine.nature_enabled:
            for cr in self.engine.creatures:
                tr = cr["trail"]
                if len(tr) >= 2:
                    for k in range(1, len(tr)):
                        frac = k / float(len(tr))
                        x0, y0, z0 = tr[k - 1]
                        x1, y1, z1 = tr[k]
                        gdr.line((x0 * gs, y0 * gs, x1 * gs, y1 * gs), fill=(*cr["col"], int(120 * frac * z1)), width=2)
            for p in self.engine.dust:
                fade = max(0.0, 1.0 - p["age"] / max(0.05, p["max_age"]))
                pr = p["r"] * gs * 1.4
                gdr.ellipse((p["x"] * gs - pr, p["y"] * gs - pr, p["x"] * gs + pr, p["y"] * gs + pr), fill=(*p["col"], int(165 * fade)))

        # Vẽ cánh bướm/ong lên glow layer trước khi blur
        tmp_dummy = ImageDraw.Draw(Image.new("RGBA", (1, 1), (0, 0, 0, 0)))
        for cr in back_creatures + front_creatures:
            if cr["kind"] == "butterfly":
                self._draw_butterfly(tmp_dummy, gdr, cr, t_el, glow_scale=gs)
            else:
                self._draw_bee(tmp_dummy, gdr, cr, t_el, glow_scale=gs)

        glow_blur = glow_im.filter(ImageFilter.GaussianBlur(radius=4.5))
        resample_bi = getattr(getattr(Image, "Resampling", Image), "BILINEAR", Image.BILINEAR)
        glow_full = glow_blur.resize((self.WIN_W, self.WIN_H), resample_bi)

        # Vẽ các bướm/ong ở lớp sau trước, rồi đặt thân máy đồng hồ lên trên
        if back_creatures:
            back_im = Image.new("RGBA", (self.WIN_W, self.WIN_H), (0, 0, 0, 0))
            bdr = ImageDraw.Draw(back_im)
            for cr in back_creatures:
                if cr["kind"] == "butterfly":
                    self._draw_butterfly(bdr, tmp_dummy, cr, t_el, glow_scale=gs)
                else:
                    self._draw_bee(bdr, tmp_dummy, cr, t_el, glow_scale=gs)
            back_im.alpha_composite(canvas)
            canvas = back_im

        # Ghép hào quang neon lên trên thân máy
        canvas.alpha_composite(glow_full)

        # 3. Vẽ lõi các thanh LED đang SÁNG (ống màu neon + lõi trắng rực rỡ ở tâm thanh)
        dr = ImageDraw.Draw(canvas)
        for idx, (bx, by, bw, bh) in enumerate(boxes):
            ch = digits_str[idx]
            mask = SEG_MAP.get(ch, SEG_MAP["0"])
            col = pal["digits"][idx]
            core_hi = _lerp_rgb(col, (255, 255, 255), 0.72)
            for seg_i, seg_pts in enumerate(self._segment_polys(bx, by, bw, bh)):
                if not mask[seg_i]:
                    continue
                dr.polygon(seg_pts, fill=(*col, 252), outline=(*core_hi, 255))
                # Lõi sáng trắng mảnh chạy dọc tâm ống LED
                xs = [p[0] for p in seg_pts]
                ys = [p[1] for p in seg_pts]
                mx0 = (seg_pts[0][0] + seg_pts[1][0] + seg_pts[5][0]) / 3.0
                my0 = (seg_pts[0][1] + seg_pts[1][1] + seg_pts[5][1]) / 3.0
                mx1 = (seg_pts[2][0] + seg_pts[3][0] + seg_pts[4][0]) / 3.0
                my1 = (seg_pts[2][1] + seg_pts[3][1] + seg_pts[4][1]) / 3.0
                dr.line((mx0, my0, mx1, my1), fill=(255, 255, 255, 245), width=2)

        # 2 chấm dọc giữa vàng ấm có nhân trắng sáng
        ca_core = int(175 + 80 * colon_pulse)
        for dy in (-15.0, 15.0):
            r_o = 5.0
            r_i = 2.6
            dr.ellipse((cx_c - r_o, cy_c + dy - r_o, cx_c + r_o, cy_c + dy + r_o), fill=(*ccol, ca_core))
            dr.ellipse((cx_c - r_i, cy_c + dy - r_i, cx_c + r_i, cy_c + dy + r_i), fill=(255, 252, 232, ca_core))

        # 4. Vẽ vệt bay mảnh, bụi phấn sao & đàn bướm/ong ở lớp trước (z >= 0.80)
        if self.engine.nature_enabled:
            for cr in self.engine.creatures:
                tr = cr["trail"]
                if len(tr) >= 2:
                    for k in range(1, len(tr)):
                        frac = k / float(len(tr))
                        x0, y0, z0 = tr[k - 1]
                        x1, y1, z1 = tr[k]
                        dr.line((x0, y0, x1, y1), fill=(*_lerp_rgb(cr["col"], (255, 255, 255), 0.35), int(145 * frac * z1)), width=1)
            for p in self.engine.dust:
                fade = max(0.0, 1.0 - p["age"] / max(0.05, p["max_age"]))
                px, py, pr = p["x"], p["y"], p["r"]
                pc = _lerp_rgb(p["col"], (255, 255, 255), 0.55)
                pa = int(240 * fade)
                if p["star"]:
                    dr.line((px - pr * 2.1, py, px + pr * 2.1, py), fill=(*pc, pa), width=1)
                    dr.line((px, py - pr * 2.1, px, py + pr * 2.1), fill=(*pc, pa), width=1)
                else:
                    dr.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(*pc, pa))

            for cr in front_creatures:
                if cr["kind"] == "butterfly":
                    self._draw_butterfly(dr, tmp_dummy, cr, t_el, glow_scale=gs)
                else:
                    self._draw_bee(dr, tmp_dummy, cr, t_el, glow_scale=gs)

        return canvas

    # ------------------------------------------------------------------
    # INTERACTION & MORPH TOGGLE (FULL-SCREEN INNER-CORE CLAMP + TOPMOST)
    # ------------------------------------------------------------------
    def _clock_core_rect(self):
        """Hình chữ nhật lõi khối đồng hồ 3D thực tế bên trong canvas 420x240."""
        boxes, _ = self._digit_boxes()
        # Tính thêm biên độ nghiêng nhẹ của 4 khối bát giác (~4px)
        x0 = boxes[0][0] - 4.0
        y0 = boxes[0][1]
        x1 = boxes[3][0] + boxes[3][2] + 4.0
        y1 = boxes[3][1] + boxes[3][3]
        return (x0, y0, x1, y1)

    def _get_full_screen_bounds(self):
        """Lấy biên toàn màn hình thực (đa màn hình Virtual Screen hoặc SM_CXSCREEN/SM_CYSCREEN, KHÔNG cắt Taskbar)."""
        try:
            user32 = ctypes.windll.user32
            vx = int(user32.GetSystemMetrics(76))   # SM_XVIRTUALSCREEN
            vy = int(user32.GetSystemMetrics(77))   # SM_YVIRTUALSCREEN
            vw = int(user32.GetSystemMetrics(78))   # SM_CXVIRTUALSCREEN
            vh = int(user32.GetSystemMetrics(79))   # SM_CYVIRTUALSCREEN
            if vw >= 640 and vh >= 480:
                return (vx, vy, vx + vw, vy + vh)
            sw = int(user32.GetSystemMetrics(0))    # SM_CXSCREEN
            sh = int(user32.GetSystemMetrics(1))    # SM_CYSCREEN
            if sw >= 640 and sh >= 480:
                return (0, 0, sw, sh)
        except Exception:
            pass
        sw = max(640, int(self.root.winfo_screenwidth()))
        sh = max(480, int(self.root.winfo_screenheight()))
        return (0, 0, sw, sh)

    def _get_cursor_pos(self, event=None):
        """Đọc tọa độ chuột toàn cục (Win32 GetCursorPos -> fallback winfo_pointerxy) để kéo sát mép không tuột chuột."""
        try:
            class _PT(ctypes.Structure):
                _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]
            pt = _PT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
        except Exception:
            pass
        try:
            px, py = self.root.winfo_pointerxy()
            return int(px), int(py)
        except Exception:
            if event is not None:
                return int(event.x_root), int(event.y_root)
            return 0, 0

    def _ensure_topmost(self):
        """Giữ cờ WS_EX_TOPMOST nổi trên cả thanh Windows Taskbar (kể cả góc dưới bên phải)."""
        if not self._hwnd:
            return
        try:
            user32 = ctypes.windll.user32
            HWND_TOPMOST = -1
            SWP_NOSIZE = 0x0001
            SWP_NOMOVE = 0x0002
            SWP_NOACTIVATE = 0x0010
            user32.SetWindowPos(self._hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        except Exception:
            pass

    def _clamp_pos(self, x, y, edge_pad=4):
        """
        Chặn biên theo hình chữ nhật LÕI đồng hồ (`_clock_core_rect`):
        cho phép vùng bay trong suốt của ong bướm tràn ra ngoài mép màn hình để khối số 3D LED
        áp sát 0-6px vào cả 4 cạnh & 4 góc màn hình (kể cả góc dưới phải trên Taskbar).
        """
        vx0, vy0, vx1, vy1 = self._get_full_screen_bounds()
        cx0, cy0, cx1, cy1 = self._clock_core_rect()
        pad = int(edge_pad)
        min_x = int(round(vx0 + pad - cx0))
        max_x = int(round(vx1 - pad - cx1))
        min_y = int(round(vy0 + pad - cy0))
        max_y = int(round(vy1 - pad - cy1))
        return max(min_x, min(max_x, int(round(x)))), max(min_y, min(max_y, int(round(y))))

    def _on_press(self, event):
        mx, my = self._get_cursor_pos(event)
        self._dragging = True
        self._drag_off_x = mx - int(self._x)
        self._drag_off_y = my - int(self._y)

    def _on_motion(self, event):
        if not self._dragging or not self.active:
            return
        mx, my = self._get_cursor_pos(event)
        self._x, self._y = self._clamp_pos(mx - self._drag_off_x, my - self._drag_off_y)
        if self._hwnd and self._dib:
            self._present_ulw(self._hwnd, self._dib, self._x, self._y)

    def _on_release(self, _event=None):
        if not self._dragging:
            return
        self._dragging = False
        self._ensure_topmost()
        self._save_pos()

    def _open_context_menu(self, event):
        if self._ctx_menu is not None:
            self._refresh_ctx_labels()
            try:
                self._ctx_menu.tk_popup(event.x_root, event.y_root)
            finally:
                try:
                    self._ctx_menu.grab_release()
                except Exception:
                    pass

    def _refresh_ctx_labels(self):
        if self._ctx_menu is None:
            return
        try:
            pal = self.engine.get_palette()
            self._ctx_menu.entryconfig(1, label=f"🎨 Đổi Màu Neon: {pal['name']}")
            nat_s = "BẬT" if self.engine.nature_enabled else "TẮT"
            self._ctx_menu.entryconfig(2, label=f"🦋 Ong Bướm Bay Lượn: {nat_s}")
        except Exception:
            pass

    def _on_cycle_color(self):
        self.engine.cycle_palette()
        self._refresh_ctx_labels()

    def _on_toggle_nature(self):
        self.engine.toggle_nature()
        self._refresh_ctx_labels()

    def _tick_draw(self):
        self._tick_job = None
        if not self.active:
            return
        if sys.platform == "win32" and (self._dib is None or not self._hwnd):
            return
        try:
            now_m = time.monotonic()
            dt = max(0.01, min(0.08, now_m - self._last_mono)) if self._last_mono > 0 else 0.033
            self._last_mono = now_m
            im_rgba = self.render_frame_rgba(dt, now_m)
            if sys.platform == "win32":
                self._write_rgba_to_premul_bgra(im_rgba, self._dib["arr"])
                self._present_ulw(self._hwnd, self._dib, self._x, self._y)
            elif getattr(self, "_tk_cv", None) is not None and getattr(self, "_tk_img_item", None) is not None:
                photo = ImageTk.PhotoImage(im_rgba)
                self._tk_photo_ref = photo
                self._tk_cv.itemconfig(self._tk_img_item, image=photo)
        except Exception as exc:
            print(f"[FOCUS-CLOCK] Render tick error: {exc}", flush=True)

        if self.active:
            try:
                self._tick_job = self.root.after(self.FPS_MS, self._tick_draw)
            except Exception:
                self._tick_job = None

    def start(self):
        """Biến hình: Ẩn Con Mèo, hiển thị Đồng hồ 3D LED Neon (ưu tiên vị trí góc đã lưu, lần đầu căn theo Con Mèo)."""
        if self.active and self._win is not None and self._win.winfo_exists():
            self._ensure_topmost()
            return True

        if self._has_saved_pos and self._x is not None and self._y is not None:
            self._x, self._y = self._clamp_pos(self._x, self._y)
        else:
            pw = float(getattr(self.pet, "W", 120) or 120)
            ph = float(getattr(self.pet, "H", 120) or 120)
            px = float(getattr(self.pet, "x", 300) or 300) + pw * 0.5 - self.WIN_W * 0.5
            py = float(getattr(self.pet, "y", 300) or 300) + ph * 0.5 - self.WIN_H * 0.5
            self._x, self._y = self._clamp_pos(px, py)

        # Ẩn nhân vật Con Mèo khi bật chế độ Đồng hồ
        try:
            if hasattr(self.pet, "hide_ai_speech_bubble"):
                self.pet.hide_ai_speech_bubble()
        except Exception:
            pass
        try:
            self.root.withdraw()
        except Exception:
            pass

        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        bg_key = "systemTransparent" if sys.platform == "darwin" else "#000000"
        w.configure(bg=bg_key)
        try:
            w.attributes("-topmost", True)
        except tk.TclError:
            pass
        try:
            w.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        if sys.platform == "darwin":
            try:
                w.wm_attributes("-transparent", True)
            except tk.TclError:
                pass
        w.geometry(f"{self.WIN_W}x{self.WIN_H}+{self._x}+{self._y}")
        w.update_idletasks()

        if sys.platform != "win32":
            cv = tk.Canvas(w, width=self.WIN_W, height=self.WIN_H, bg=bg_key, highlightthickness=0, bd=0)
            cv.pack(fill="both", expand=True)
            self._tk_cv = cv
            self._tk_img_item = cv.create_image(0, 0, anchor="nw")
            self._tk_photo_ref = None
            for target_w in (w, cv):
                target_w.bind("<ButtonPress-1>", self._on_press)
                target_w.bind("<B1-Motion>", self._on_motion)
                target_w.bind("<ButtonRelease-1>", self._on_release)
                target_w.bind("<Button-3>", self._open_context_menu)
                target_w.bind("<Button-2>", self._open_context_menu)
                target_w.bind("<Control-Button-1>", self._open_context_menu)
        else:
            self._tk_cv = None
            self._tk_img_item = None
            w.bind("<ButtonPress-1>", self._on_press)
            w.bind("<B1-Motion>", self._on_motion)
            w.bind("<ButtonRelease-1>", self._on_release)
            w.bind("<Button-3>", self._open_context_menu)

        self._ctx_menu = tk.Menu(
            w,
            tearoff=0,
            bg="#161822",
            fg="#F8FAFC",
            activebackground="#4C1D95",
            activeforeground="#FFFFFF",
            font=("Segoe UI", 9),
        )
        self._ctx_menu.add_command(label="🐱 Quay Lại Con Mèo (Ctrl+Alt+C)", command=lambda: self.stop(restore_cat=True))
        self._ctx_menu.add_command(label="🎨 Đổi Màu Neon: Cầu Vồng", command=self._on_cycle_color)
        self._ctx_menu.add_command(label="🦋 Ong Bướm Bay Lượn: BẬT", command=self._on_toggle_nature)

        self._win = w
        if sys.platform == "win32":
            self._hwnd = self._apply_layered_interactive_win32(w)
            self._dib = self._create_dib_surface(self.WIN_W, self.WIN_H)
        else:
            self._hwnd = None
            self._dib = None
        self._start_mono = time.monotonic()
        self._last_mono = self._start_mono
        self.active = True
        self._tick_draw()
        self._ensure_topmost()
        return True

    def stop(self, restore_cat=True):
        """Tắt đồng hồ, lưu tọa độ hiện tại và trả lại nhân vật Con Mèo."""
        was_active = self.active
        self.active = False
        if was_active and self._x is not None and self._y is not None:
            self._save_pos()
        if self._tick_job is not None:
            try:
                self.root.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None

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

        if restore_cat and was_active:
            try:
                self.root.deiconify()
                self.root.lift()
            except Exception:
                pass
        return False

    def toggle(self):
        if self.active:
            return self.stop(restore_cat=True)
        return self.start()

    def destroy(self):
        self.stop(restore_cat=False)
