# -*- coding: utf-8 -*-
"""
================================================================================
🐦⬛ ITACHI KARASU BUNSHIN ENGINE — ANIME 2D EDITION (modules/camera/karasu_bunshin.py)
  - Nạp & phân tách sprite sheet `assets/anime_crows.png` (12 frame quạ anime 2D cel-shaded
    + 4 mẫu lông vũ đen anime 2D) và pre-render sẵn bản lật gương + chuỗi khói chakra trong RAM.
  - Quy trình vụ nổ đàn quạ Itachi 4 giai đoạn:
      + Giai đoạn 0 (0.0s -> 0.5s): Tích tụ ấn — vòng Sharingan đỏ (#FF3333) xoay thu nhỏ quanh tay
        + khói đen rỉ ra quanh tay/vai (chống rớt frame hysteresis 0.18s).
      + Giai đoạn 1 (0.0s -> 0.30s sau kích hoạt): BÙNG NỔ CỰC ĐẠI — sóng xung kích khói đen,
        xóa người ngay lập tức vào nền phòng trống `clean_bg` + phóng đồng loạt 42 con quạ anime 2D
        (7 cận cảnh lao về ống kính kèm motion blur, 23 trung cảnh, 12 viễn cảnh) dạng quạt & xoắn ốc 3D.
      + Giai đoạn 2 (0.30s -> 2.20s): Tán loạn & 95 chiếc lông vũ đen rơi lượn theo sóng sin,
        vận tốc nổ giảm dần (decelerating explosion) chuyển sang bay lượn, khói tan dần.
      + Giai đoạn 3 (> 2.20s): Tàng hình hoàn toàn trên `clean_bg`, thi thoảng 1-2 lông vũ rơi chậm.
  - Phím hỗ trợ: B (đếm ngược 2..1 lưu nền), K (nổ ngay lập tức), R (tụ khói 0.3s hiện lại).
================================================================================
"""

import math
import os
import random
import sys
from pathlib import Path

try:
    import numpy as np
except Exception:
    np = None

try:
    import cv2
except Exception:
    cv2 = None


def _resolve_anime_crows_sheet():
    """Tìm file `assets/anime_crows.png` tương thích cả PyInstaller _MEIPASS lẫn dev mode."""
    cands = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
        cands.append(Path(meipass) / "assets" / "anime_crows.png")
        cands.append(Path(sys.executable).resolve().parent / "assets" / "anime_crows.png")
    here = Path(__file__).resolve().parent
    for root in (here, here.parent, here.parent.parent, here.parent.parent.parent):
        cands.append(root / "assets" / "anime_crows.png")
    for p in cands:
        if p.is_file():
            return str(p)
    return None


def _normalize_sprite_square(patch_bgra, out_size):
    """Đưa sprite cắt ra về khung vuông `out_size x out_size` giữ đúng tỷ lệ, căn giữa gọn gàng."""
    ph, pw = patch_bgra.shape[:2]
    max_side = max(1, max(ph, pw))
    scale = (out_size * 0.90) / float(max_side)
    nw = max(4, int(round(pw * scale)))
    nh = max(4, int(round(ph * scale)))
    resized = cv2.resize(patch_bgra, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR)
    canvas = np.zeros((out_size, out_size, 4), dtype=np.uint8)
    ox = (out_size - nw) // 2
    oy = (out_size - nh) // 2
    canvas[oy:oy + nh, ox:ox + nw] = resized
    return canvas


def load_anime_crow_assets(crow_size=180, feather_size=52):
    """
    Nạp & phân tách sprite sheet `assets/anime_crows.png` (an toàn đường dẫn Unicode Windows):
      - Trả về (crows_right, crows_left, feathers_list) đã tiền xử lý & lật gương sẵn trong RAM.
      - Nếu thiếu file sheet -> fallback sang bộ sprite procedural tối giản để không bao giờ crash.
    """
    if np is None or cv2 is None:
        return [], [], []

    sheet_path = _resolve_anime_crows_sheet()
    crows_normal = []
    feathers = []

    if sheet_path is not None:
        try:
            raw = cv2.imdecode(np.fromfile(sheet_path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
            if raw is not None and raw.ndim == 3:
                h, w = raw.shape[:2]
                if raw.shape[2] == 4:
                    bgra = raw
                    fg = (bgra[:, :, 3] > 20).astype(np.uint8)
                else:
                    # Fallback nếu ảnh không có kênh alpha: flood-fill nền trắng từ 4 góc
                    bgr = raw[:, :, :3]
                    white = ((bgr[:, :, 0] > 235) & (bgr[:, :, 1] > 235) & (bgr[:, :, 2] > 235)).astype(np.uint8)
                    ff = white.copy()
                    mask_ff = np.zeros((h + 2, w + 2), dtype=np.uint8)
                    for sx, sy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
                        if ff[sy, sx] == 1:
                            cv2.floodFill(ff, mask_ff, (sx, sy), 2)
                    fg = (ff != 2).astype(np.uint8)
                    bgra = np.dstack([bgr, fg * 255])

                n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
                for i in range(1, n_lbl):
                    x, y, bw, bh, area = stats[i]
                    if area < 200:
                        continue
                    # Cô lập đúng component i để không dính viền quạ/lông bên cạnh
                    crop = bgra[y:y + bh, x:x + bw].copy()
                    comp_mask = (labels[y:y + bh, x:x + bw] == i)
                    crop[:, :, 3] = np.where(comp_mask, crop[:, :, 3], 0)
                    if area >= 3500:
                        crows_normal.append(_normalize_sprite_square(crop, crow_size))
                    else:
                        feathers.append(_normalize_sprite_square(crop, feather_size))
        except Exception as exc:
            print(f"[KARASU-BUNSHIN] Failed to parse anime_crows.png: {exc}", flush=True)

    # Fallback tối giản nếu thiếu file ảnh
    if not crows_normal:
        crows_normal = _build_fallback_crow_sprites(crow_size)
    if not feathers:
        feathers = [_build_fallback_feather_sprite(feather_size)]

    # Tiền xử lý bản lật gương ngang (flip horizontal) ngay lúc khởi tạo -> 0 chi phí mỗi frame
    crows_flipped = [cv2.flip(sp, 1) for sp in crows_normal]
    return crows_normal, crows_flipped, feathers


def _build_fallback_crow_sprites(size=160):
    sprites = []
    cx, cy = size // 2, size // 2
    s = size / 140.0
    for tip_dy, mid_dy in ((-40, -24), (-6, -12), (34, 16)):
        bgra = np.zeros((size, size, 4), dtype=np.uint8)
        for sign in (-1, 1):
            pts = np.array([
                [cx + int(sign * 6 * s), cy - int(4 * s)],
                [cx + int(sign * 26 * s), cy + int((mid_dy - 6) * s)],
                [cx + int(sign * 58 * s), cy + int(tip_dy * s)],
                [cx + int(sign * 44 * s), cy + int((mid_dy + 12) * s)],
                [cx + int(sign * 6 * s), cy + int(8 * s)],
            ], dtype=np.int32).reshape((-1, 1, 2))
            cv2.fillPoly(bgra, [pts], (18, 16, 22, 245), cv2.LINE_AA)
        cv2.ellipse(bgra, (cx, cy + int(2 * s)), (int(11 * s), int(18 * s)), 0, 0, 360, (16, 15, 20, 245), -1, cv2.LINE_AA)
        sprites.append(bgra)
    return sprites


def _build_fallback_feather_sprite(size=48):
    bgra = np.zeros((size, size, 4), dtype=np.uint8)
    pts = np.array([[6, size // 2 + 4], [size // 3, size // 3], [size - 6, size // 2 - 5], [size // 2, size // 2 + 6]], dtype=np.int32).reshape((-1, 1, 2))
    cv2.fillPoly(bgra, [pts], (18, 16, 24, 235), cv2.LINE_AA)
    return bgra


def build_smoke_plume_sprites_bgra(size=200):
    """Tạo chuỗi 3 sprite khói đen / khói chakra (smoke plume) cel-shaded mềm trong RAM."""
    if np is None or cv2 is None:
        return []
    plumes = []
    c = size // 2
    configs = [
        ((18, 16, 24, 235), (34, 28, 44, 200), (-26, -18), (28, 14)),
        ((14, 13, 20, 235), (28, 24, 38, 200), (24, -22), (-22, 18)),
        ((20, 18, 28, 230), (38, 32, 50, 195), (-18, 20), (24, -14)),
    ]
    for col1, col2, off1, off2 in configs:
        bgra = np.zeros((size, size, 4), dtype=np.uint8)
        r = int(size * 0.32)
        cv2.circle(bgra, (c, c), r, col1, -1, cv2.LINE_AA)
        cv2.circle(bgra, (c + off1[0], c + off1[1]), int(r * 0.78), col2, -1, cv2.LINE_AA)
        cv2.circle(bgra, (c + off2[0], c + off2[1]), int(r * 0.72), col1, -1, cv2.LINE_AA)
        bgra[:, :, 3] = cv2.GaussianBlur(bgra[:, :, 3], (43, 43), 0)
        plumes.append(bgra)
    return plumes


def _prebuild_rotated_feathers(feathers_bgra, out_size=36, n_angles=12):
    """Tiền xử lý sẵn 12 góc xoay cho mỗi mẫu lông vũ trong RAM -> 0 warpAffine/resize mỗi frame."""
    cache = []
    for sp in feathers_bgra:
        base = cv2.resize(sp, (out_size, out_size), interpolation=cv2.INTER_AREA)
        rots = []
        for k in range(n_angles):
            ang = k * (360.0 / n_angles)
            M = cv2.getRotationMatrix2D((out_size / 2.0, out_size / 2.0), ang, 1.0)
            rots.append(cv2.warpAffine(base, M, (out_size, out_size), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0)))
        cache.append(rots)
    return cache


def _blit_bgra_fast(frame_bgr, sprite_bgra, center_xy, scale=1.0, alpha_mult=1.0, fast_resize=False, motion_blur=False):
    """Dán sprite BGRA tốc độ cao bằng số nguyên uint16 + Safe ROI Clipping (không warpAffine mỗi frame)."""
    if sprite_bgra is None or scale <= 0.04 or alpha_mult <= 0.02:
        return
    fh, fw = frame_bgr.shape[:2]
    oh, ow = sprite_bgra.shape[:2]
    if abs(scale - 1.0) < 0.03:
        nw, nh = ow, oh
        img = sprite_bgra
    else:
        nw = max(6, int(round(ow * scale)))
        nh = max(6, int(round(oh * scale)))
        cx_chk, cy_chk = int(round(center_xy[0])), int(round(center_xy[1]))
        if cx_chk + nw < 0 or cx_chk - nw >= fw or cy_chk + nh < 0 or cy_chk - nh >= fh:
            return
        interp = cv2.INTER_NEAREST if fast_resize else cv2.INTER_LINEAR
        img = cv2.resize(sprite_bgra, (nw, nh), interpolation=interp)

    if motion_blur and nw >= 24:
        img = cv2.blur(img, (7, 3))

    cx, cy = int(round(center_xy[0])), int(round(center_xy[1]))
    x0 = cx - nw // 2
    y0 = cy - nh // 2
    x1 = x0 + nw
    y1 = y0 + nh

    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(fw, x1), min(fh, y1)
    if dx1 <= dx0 or dy1 <= dy0:
        return

    sx0, sy0 = dx0 - x0, dy0 - y0
    sx1, sy1 = sx0 + (dx1 - dx0), sy0 + (dy1 - dy0)
    patch = img[sy0:sy1, sx0:sx1]
    if patch.shape[0] != (dy1 - dy0) or patch.shape[1] != (dx1 - dx0):
        return

    a = patch[:, :, 3:4].astype(np.uint16)
    if alpha_mult < 0.99:
        a = (a * int(max(0, min(255, round(alpha_mult * 255.0))))) >> 8
    inv_a = 255 - a
    roi = frame_bgr[dy0:dy1, dx0:dx1].astype(np.uint16)
    fg = patch[:, :, :3].astype(np.uint16)
    frame_bgr[dy0:dy1, dx0:dx1] = ((fg * a + roi * inv_a) >> 8).astype(np.uint8)


# ==============================================================================
# 2. NHẬN DIỆN CỬ CHỈ KẾT ẤN ITACHI (TỶ LỆ KHOẢNG CÁCH CỔ TAY — 1 TAY & 2 TAY)
# ==============================================================================
def find_itachi_seal_anchor(multi_hand_landmarks):
    """
    Nhận diện cử chỉ kết ấn Itachi theo tỷ lệ khoảng cách tới cổ tay (landmark 0):
      - Ngón duỗi: dist(tip, wrist) > dist(pip, wrist) * 1.15
      - Ngón cụp : dist(tip, wrist) < dist(pip, wrist) * 1.05
    Hỗ trợ cả Kiểu 1 (1 tay kết ấn Itachi) & Kiểu 2 (2 tay chắp trung tâm).
    """
    if not multi_hand_landmarks:
        return None

    def _dist(a, b):
        return math.hypot(a.x - b.x, a.y - b.y)

    def _palm_center(lm):
        ids = (0, 5, 9, 13, 17)
        return (sum(lm[i].x for i in ids) / len(ids), sum(lm[i].y for i in ids) / len(ids))

    for h_lm in multi_hand_landmarks:
        lm = h_lm.landmark
        w = lm[0]
        idx_ext = _dist(lm[8], w) > _dist(lm[6], w) * 1.15 and lm[8].y < w.y
        mid_ext = _dist(lm[12], w) > _dist(lm[10], w) * 1.15 and lm[12].y < w.y
        ring_curled = _dist(lm[16], w) < _dist(lm[14], w) * 1.05
        pinky_curled = _dist(lm[20], w) < _dist(lm[18], w) * 1.05
        if idx_ext and mid_ext and ring_curled and pinky_curled:
            return ((lm[8].x + lm[12].x) * 0.5, (lm[8].y + lm[12].y) * 0.5)

    if len(multi_hand_landmarks) >= 2:
        p1x, p1y = _palm_center(multi_hand_landmarks[0].landmark)
        p2x, p2y = _palm_center(multi_hand_landmarks[1].landmark)
        hands_dist = math.hypot(p1x - p2x, p1y - p2y)
        mid_x = (p1x + p2x) * 0.5
        mid_y = (p1y + p2y) * 0.5
        if hands_dist <= 0.28 and (0.18 <= mid_x <= 0.82):
            return (mid_x, mid_y)

    return None


def is_itachi_ninja_seal(multi_hand_landmarks):
    return find_itachi_seal_anchor(multi_hand_landmarks) is not None


def _draw_sharingan_seal_ring(frame_bgr, center_xy, progress):
    """Giai đoạn 0 (0.0s -> 0.5s): Vòng ấn Sharingan đỏ rực (#FF3333) xoay thu nhỏ quanh tay."""
    if progress <= 0.01 or center_xy is None:
        return
    fh, fw = frame_bgr.shape[:2]
    p = min(1.0, max(0.0, float(progress)))
    r = int(round(88.0 - 58.0 * p))
    pad = r + 28
    cx, cy = int(round(center_xy[0])), int(round(center_xy[1]))
    x0, y0 = cx - pad, cy - pad
    x1, y1 = cx + pad, cy + pad
    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(fw, x1), min(fh, y1)
    if dx1 <= dx0 or dy1 <= dy0:
        return

    box = pad * 2 + 1
    c = (pad, pad)
    layer = np.zeros((box, box, 3), dtype=np.uint8)
    # #FF3333 -> BGR (51, 51, 255)
    cv2.circle(layer, c, r, (51, 51, 255), 3, cv2.LINE_AA)
    cv2.circle(layer, c, max(6, int(r * 0.58)), (40, 40, 230), 2, cv2.LINE_AA)
    spin = p * 5.6
    tomoe_r = max(4, int(r * 0.58))
    for k in range(3):
        ang = spin + k * (2.0 * math.pi / 3.0)
        tx = int(round(pad + math.cos(ang) * tomoe_r))
        ty = int(round(pad + math.sin(ang) * tomoe_r))
        cv2.circle(layer, (tx, ty), max(3, int(r * 0.10)), (51, 51, 255), -1, cv2.LINE_AA)

    soft = cv2.GaussianBlur(layer, (13, 13), 0)
    glow = cv2.addWeighted(layer, 0.92, soft, 0.88, 0.0)
    sx0, sy0 = dx0 - x0, dy0 - y0
    sx1, sy1 = sx0 + (dx1 - dx0), sy0 + (dy1 - dy0)
    frame_bgr[dy0:dy1, dx0:dx1] = cv2.add(frame_bgr[dy0:dy1, dx0:dx1], glow[sy0:sy1, sx0:sx1])


def _draw_dark_shockwave(frame_bgr, center_xy, progress):
    """Giai đoạn 1 (0.0s -> 0.30s): Sóng xung kích khói đen (dark chakra shockwave) bung mạnh từ ngực/tay."""
    if progress <= 0.0 or progress >= 1.0 or center_xy is None:
        return
    fh, fw = frame_bgr.shape[:2]
    p = min(1.0, max(0.0, float(progress)))
    rad = int(round(35 + (max(fw, fh) * 0.52) * (p ** 0.72)))
    cx, cy = int(round(center_xy[0])), int(round(center_xy[1]))
    overlay = frame_bgr.copy()
    thick = max(4, int(round(26 * (1.0 - p))))
    cv2.circle(overlay, (cx, cy), rad, (14, 12, 22), thick, cv2.LINE_AA)
    cv2.circle(overlay, (cx, cy), max(8, int(rad * 0.86)), (38, 22, 62), max(2, thick // 2), cv2.LINE_AA)
    alpha = (1.0 - p) * 0.65
    cv2.addWeighted(overlay, alpha, frame_bgr, 1.0 - alpha, 0.0, dst=frame_bgr)


# ==============================================================================
# 3. MÁY TRẠNG THÁI VỤ NỔ ĐÀN QUẠ ANIME 2D 4 GIAI ĐOẠN
# ==============================================================================
class KarasuBunshinEngine:
    """
    Quy trình vụ nổ đàn quạ Itachi 4 giai đoạn:
      - Giai đoạn 0 (IDLE + giữ ấn 0.0s -> 0.50s): Vòng Sharingan đỏ + khói đen rỉ quanh vai/tay.
      - Giai đoạn 1 (DISSOLVING 0.0s -> 0.30s): Sóng xung kích khói đen, xóa người lập tức vào `clean_bg`,
        nổ đồng loạt 42 quạ anime 2D (7 cận cảnh motion blur, 23 trung cảnh, 12 viễn cảnh).
      - Giai đoạn 2 (DISSOLVING 0.30s -> 2.20s): Quạ giảm tốc chuyển sang bay lượn + 95 lông vũ rơi sóng sin.
      - Giai đoạn 3 (VANISHED > 2.20s): Phòng trống `clean_bg` + 1-2 lông vũ cuối rơi chậm cho đến khi bấm R.
    """

    SEAL_HOLD_TARGET = 0.50
    SEAL_GRACE_PERIOD = 0.18
    BG_CAPTURE_DELAY = 2.00
    DISSOLVE_PERSON_DUR = 0.24
    SHOCKWAVE_DUR = 0.32
    BURST_TOTAL_DUR = 2.25
    REAPPEAR_DUR = 0.30

    def __init__(self):
        self.state = "IDLE"
        self.clean_bg = None
        self._active_bg = None
        self._bg_capture_countdown = -1.0
        self._bg_flash_timer = 0.0
        self._bg_saved_toast_timer = 0.0

        self.seal_hold_time = 0.0
        self._seal_lost_timer = 0.0
        self._seal_anchor_norm = None
        self._explosion_origin = None
        self.effect_time = 0.0
        self._dissolve_mask = None
        self._last_person_frame = None

        self._crows = []
        self._feathers = []
        self._smokes = []
        self._vanish_feathers = []

        self.crow_sprites, self.crow_sprites_flipped, self.feather_sprites = load_anime_crow_assets(136, 40)
        self.feather_rot_cache = _prebuild_rotated_feathers(self.feather_sprites, out_size=34, n_angles=12)
        self.smoke_sprites = build_smoke_plume_sprites_bgra(144)
        self.feather_sprite = self.feather_sprites[0] if self.feather_sprites else None
        self.smoke_sprite = self.smoke_sprites[0] if self.smoke_sprites else None

    def trigger_bg_capture(self):
        """Phím B: Đếm ngược 2.0s để người dùng né khỏi khung hình rồi chụp & khóa `clean_bg`."""
        self._bg_capture_countdown = self.BG_CAPTURE_DELAY

    def trigger_reset(self):
        """Phím R: Tụ khói/quạ nhanh 0.30s rồi hiện hình lại trạng thái IDLE."""
        if self.state in ("DISSOLVING", "VANISHED"):
            self.state = "REAPPEARING"
            self.effect_time = 0.0
            self.seal_hold_time = 0.0
            self._crows = []
            self._feathers = []
            self._smokes = []
            self._vanish_feathers = []
        else:
            self.state = "IDLE"
            self.seal_hold_time = 0.0

    def _build_fallback_bg(self, frame_bgr, person_mask):
        fh, fw = frame_bgr.shape[:2]
        small_w, small_h = max(48, fw // 6), max(28, fh // 6)
        small = cv2.resize(frame_bgr, (small_w, small_h), interpolation=cv2.INTER_AREA)
        if person_mask is not None:
            m_small = cv2.resize((person_mask > 0.30).astype(np.uint8) * 255, (small_w, small_h), interpolation=cv2.INTER_NEAREST)
            m_small = cv2.dilate(m_small, np.ones((5, 5), np.uint8), iterations=1)
            filled = cv2.inpaint(small, m_small, 7, cv2.INPAINT_TELEA)
        else:
            filled = small
        filled = cv2.GaussianBlur(filled, (15, 15), 0)
        return cv2.resize(filled, (fw, fh), interpolation=cv2.INTER_LINEAR)

    def _spawn_explosion_entities(self, person_mask, fw, fh):
        """
        Giai đoạn 1: Sinh đồng loạt 42 quạ anime 2D (7 cận cảnh, 23 trung cảnh, 12 viễn cảnh)
        + 95 lông vũ anime 2D + 18 khói đen bùng nổ từ đúng vùng silhouette cơ thể.
        """
        if person_mask is not None:
            ys, xs = np.where(person_mask > 0.35)
        else:
            ys, xs = np.array([]), np.array([])

        if len(xs) < 20:
            body_cx, body_cy = fw * 0.5, fh * 0.54
            coords = [(body_cx + random.uniform(-fw * 0.16, fw * 0.16), body_cy + random.uniform(-fh * 0.24, fh * 0.24)) for _ in range(160)]
        else:
            step = max(1, len(xs) // 280)
            coords = list(zip(xs[::step].tolist(), ys[::step].tolist()))
            body_cx = sum(p[0] for p in coords) / float(len(coords))
            body_cy = sum(p[1] for p in coords) / float(len(coords))

        self._explosion_origin = (body_cx, body_cy)
        n_crow_frames = max(1, len(self.crow_sprites))
        n_feat_frames = max(1, len(self.feather_sprites))
        n_smoke_frames = max(1, len(self.smoke_sprites))

        # 1) 18 làn khói đen chakra bùng nổ từ silhouette
        self._smokes = []
        for _ in range(18):
            sx, sy = random.choice(coords)
            ang = math.atan2(sy - body_cy, sx - body_cx) + random.uniform(-0.6, 0.6)
            spd = random.uniform(70.0, 220.0)
            self._smokes.append({
                "x": float(sx), "y": float(sy),
                "vx": math.cos(ang) * spd, "vy": math.sin(ang) * spd - random.uniform(20.0, 90.0),
                "scale": random.uniform(0.85, 1.55),
                "grow": random.uniform(1.2, 2.2),
                "angle": random.uniform(0, 360),
                "sprite_idx": random.randrange(n_smoke_frames),
                "life": random.uniform(0.55, 1.05),
            })

        # 2) 42 con quạ anime 2D chia 3 tầng chiều sâu (depth: 0=viễn cảnh, 1=trung cảnh, 2=cận cảnh)
        self._crows = []
        layer_plan = (
            [(0, 12)] +  # 12 quạ viễn cảnh (nhỏ, bay tản lên trần/cửa sổ)
            [(1, 23)] +  # 23 quạ trung cảnh (vỗ cánh sải rộng, bay chéo 2 bên & lên trên)
            [(2, 7)]     # 7 quạ cận cảnh (cực đại, lao vọt về ống kính kèm motion blur)
        )
        for depth, count in layer_plan:
            for j in range(count):
                sx, sy = random.choice(coords)
                # Góc nổ hình quạt + xoắn ốc 3D hướng từ ngực lên trên và 2 bên
                fan_ang = random.uniform(-math.pi * 0.96, math.pi * 0.12)
                if random.random() < 0.22:
                    fan_ang = random.uniform(0.12, math.pi * 0.88)
                # Vận tốc nổ ban đầu lớn: 15-28 px/frame (~450-840 px/s ở 30 FPS)
                speed_px_per_sec = random.uniform(450.0, 840.0)
                if depth == 2:
                    speed_px_per_sec *= random.uniform(0.85, 1.15)
                    scale = random.uniform(0.95, 1.35)
                    z_grow = random.uniform(1.8, 3.0)
                elif depth == 1:
                    scale = random.uniform(0.55, 0.92)
                    z_grow = random.uniform(0.20, 0.55)
                else:
                    speed_px_per_sec *= random.uniform(0.65, 0.90)
                    scale = random.uniform(0.28, 0.48)
                    z_grow = random.uniform(-0.05, 0.12)

                vx = math.cos(fan_ang) * speed_px_per_sec
                vy = math.sin(fan_ang) * speed_px_per_sec - random.uniform(60.0, 180.0)
                self._crows.append({
                    "x": float(sx),
                    "y": float(sy),
                    "vx": float(vx),
                    "vy": float(vy),
                    "scale": float(scale),
                    "z_grow": float(z_grow),
                    "frame_idx": random.randrange(n_crow_frames),
                    "frame_accum": random.uniform(0.0, 1.0),
                    "flap_fps": random.uniform(12.0, 18.0),
                    "angle": float(max(-35.0, min(35.0, math.degrees(math.atan2(vy, abs(vx) + 1.0)) * -0.45))),
                    "opacity": 1.0,
                    "life": random.uniform(1.65, self.BURST_TOTAL_DUR),
                    "depth": depth,
                    "flip_h": (vx < 0.0),
                    "swirl_sign": random.choice((-1.0, 1.0)),
                    "delay": random.uniform(0.0, 0.16),
                })

        # 3) 95 chiếc lông vũ đen anime 2D rơi lượn lờ theo hình sin
        self._feathers = []
        for _ in range(95):
            sx, sy = random.choice(coords)
            ang = random.uniform(0, 2.0 * math.pi)
            spd = random.uniform(140.0, 440.0)
            self._feathers.append({
                "x": float(sx), "y": float(sy),
                "vx": math.cos(ang) * spd,
                "vy": math.sin(ang) * spd - random.uniform(60.0, 190.0),
                "scale": random.uniform(0.45, 1.05),
                "angle": random.uniform(0, 360),
                "spin": random.uniform(-220.0, 220.0),
                "wave_freq": random.uniform(3.2, 6.0),
                "wave_phase": random.uniform(0.0, 6.28),
                "sprite_idx": random.randrange(n_feat_frames),
                "delay": random.uniform(0.02, 0.35),
            })

        # 4) 2 chiếc lông vũ rơi chậm còn sót lại trong Giai đoạn 3 (VANISHED)
        self._vanish_feathers = [
            {
                "x": fw * random.uniform(0.30, 0.70),
                "y": -25.0 - i * 90.0,
                "vy": random.uniform(36.0, 58.0),
                "scale": random.uniform(0.55, 0.85),
                "angle": random.uniform(0, 360),
                "spin": random.uniform(-65.0, 65.0),
                "wave_phase": random.uniform(0.0, 6.28),
                "sprite_idx": random.randrange(n_feat_frames),
            }
            for i in range(2)
        ]

    def activate_vanish(self, frame_bgr, person_mask=None):
        """Kích hoạt Giai đoạn 1 (BÙNG NỔ CỰC ĐẠI -> Tán loạn -> Tàng hình)."""
        fh, fw = frame_bgr.shape[:2]
        self._last_person_frame = frame_bgr.copy()
        self._dissolve_mask = person_mask.astype(np.float32) if person_mask is not None else np.ones((fh, fw), dtype=np.float32)
        if self.clean_bg is not None and self.clean_bg.shape == frame_bgr.shape:
            self._active_bg = self.clean_bg.copy()
        else:
            self._active_bg = self._build_fallback_bg(frame_bgr, person_mask)
        self._spawn_explosion_entities(person_mask, fw, fh)
        self.state = "DISSOLVING"
        self.effect_time = 0.0
        self.seal_hold_time = 0.0
        self._seal_lost_timer = 0.0

    def trigger_instant_vanish(self, frame_bgr, rgb_frame=None, selfie_seg=None):
        """Phím K: Kích hoạt vụ nổ đàn quạ ngay lập tức (Test mode)."""
        mask = None
        if selfie_seg is not None and rgb_frame is not None:
            try:
                seg_res = selfie_seg.process(rgb_frame)
                if seg_res is not None and seg_res.segmentation_mask is not None:
                    mask = seg_res.segmentation_mask
            except Exception:
                mask = None
        self._seal_anchor_norm = None
        self.activate_vanish(frame_bgr, person_mask=mask)

    def update_seal_and_maybe_trigger(self, dt, multi_hand_landmarks, frame_bgr, rgb_frame, selfie_seg=None):
        """
        Giai đoạn 0 (0.0s -> 0.5s): Kiểm tra kết ấn Itachi có chống rớt frame (Hysteresis 0.18s).
        """
        if self.state != "IDLE":
            self._seal_anchor_norm = None
            self._seal_lost_timer = 0.0
            return False
        dt_val = max(0.0, float(dt))
        anchor_norm = find_itachi_seal_anchor(multi_hand_landmarks)
        if anchor_norm is not None:
            self._seal_lost_timer = 0.0
            if self._seal_anchor_norm is None:
                self._seal_anchor_norm = anchor_norm
            else:
                self._seal_anchor_norm = (
                    self._seal_anchor_norm[0] * 0.45 + anchor_norm[0] * 0.55,
                    self._seal_anchor_norm[1] * 0.45 + anchor_norm[1] * 0.55,
                )
            self.seal_hold_time += dt_val
            if self.seal_hold_time >= self.SEAL_HOLD_TARGET:
                self.trigger_instant_vanish(frame_bgr, rgb_frame=rgb_frame, selfie_seg=selfie_seg)
            return True

        if self.seal_hold_time > 0.0:
            self._seal_lost_timer += dt_val
            if self._seal_lost_timer <= self.SEAL_GRACE_PERIOD:
                return True
            self.seal_hold_time = 0.0
            self._seal_lost_timer = 0.0
            self._seal_anchor_norm = None
        return False

    def process_frame(self, frame_bgr, dt):
        """Render trọn bộ 4 giai đoạn Karasu Bunshin + đếm ngược chụp nền B + nháy xanh 'Da luu nen!'."""
        dt = max(0.0, min(0.12, float(dt)))
        fh, fw = frame_bgr.shape[:2]

        # 1) Lưu nền phòng trống sau 2.0s khi bấm B (chụp trước khi vẽ overlay đếm ngược)
        countdown_display = None
        if self._bg_capture_countdown >= 0.0:
            self._bg_capture_countdown -= dt
            if self._bg_capture_countdown <= 0.0:
                self._bg_capture_countdown = -1.0
                self.clean_bg = frame_bgr.copy()
                self._bg_flash_timer = 0.40
                self._bg_saved_toast_timer = 1.00
            else:
                countdown_display = f"{int(math.ceil(self._bg_capture_countdown))}..."

        # 2) Render 4 giai đoạn
        if self.state == "DISSOLVING":
            self.effect_time += dt
            t = self.effect_time
            bg = self._active_bg if (self._active_bg is not None and self._active_bg.shape == frame_bgr.shape) else frame_bgr

            # Giai đoạn 1: Người dùng biến mất tức thì vào `clean_bg`
            if t < self.DISSOLVE_PERSON_DUR and self._last_person_frame is not None:
                p_fade = max(0.0, 1.0 - (t / self.DISSOLVE_PERSON_DUR))
                m = np.clip(self._dissolve_mask * p_fade, 0.0, 1.0)[:, :, None]
                blended = self._last_person_frame.astype(np.float32) * m + bg.astype(np.float32) * (1.0 - m)
                frame_bgr[:, :] = np.clip(blended, 0, 255).astype(np.uint8)
            else:
                frame_bgr[:, :] = bg

            # Sóng xung kích khói đen từ tâm ngực/tay (0.0s -> 0.32s)
            if t < self.SHOCKWAVE_DUR:
                _draw_dark_shockwave(frame_bgr, self._explosion_origin, t / self.SHOCKWAVE_DUR)

            # Làn khói đen chakra bùng nổ rồi loãng dần
            for sm in self._smokes:
                if t < sm["life"] and self.smoke_sprites:
                    prog = t / sm["life"]
                    sm["vx"] *= max(0.2, 1.0 - dt * 2.2)
                    sm["vy"] *= max(0.2, 1.0 - dt * 2.2)
                    sm["x"] += sm["vx"] * dt
                    sm["y"] += sm["vy"] * dt
                    sc = sm["scale"] * (0.75 + prog * sm["grow"])
                    al = (1.0 - prog) * 0.88
                    _blit_bgra_fast(frame_bgr, self.smoke_sprites[sm["sprite_idx"]], (sm["x"], sm["y"]), sc, alpha_mult=al, fast_resize=True)

            # 95 chiếc lông vũ đen anime 2D rơi lượn theo sóng sin (dùng bảng xoay pre-rendered -> 0 warpAffine)
            for ft in self._feathers:
                if t >= ft["delay"] and self.feather_rot_cache:
                    age = t - ft["delay"]
                    ft["vx"] *= max(0.15, 1.0 - dt * 1.8)
                    ft["vy"] += 150.0 * dt
                    ft["x"] += (ft["vx"] + math.sin(age * ft["wave_freq"] + ft["wave_phase"]) * 75.0) * dt
                    ft["y"] += ft["vy"] * dt
                    ft["angle"] = (ft["angle"] + ft["spin"] * dt) % 360.0
                    al = max(0.0, min(1.0, (self.BURST_TOTAL_DUR - t) / 0.65))
                    ang_idx = int(ft["angle"] / 30.0) % 12
                    _blit_bgra_fast(frame_bgr, self.feather_rot_cache[ft["sprite_idx"]][ang_idx], (ft["x"], ft["y"]), scale=1.0, alpha_mult=al)

            # 42 con quạ anime 2D phân tầng chiều sâu (Background -> Midground -> Foreground)
            if self.crow_sprites:
                n_cf = len(self.crow_sprites)
                for cr in sorted(self._crows, key=lambda c: (c["depth"], c["scale"])):
                    if t >= cr["delay"] and t <= cr["life"]:
                        drag = 1.0 - min(0.85, dt * (1.25 if cr["depth"] < 2 else 0.55))
                        cr["vx"] *= drag
                        cr["vy"] = cr["vy"] * drag - (45.0 * dt if cr["depth"] == 0 else 15.0 * dt)
                        cr["x"] += (cr["vx"] + math.sin(t * 4.5 + cr["frame_idx"]) * 45.0 * cr["swirl_sign"]) * dt
                        cr["y"] += cr["vy"] * dt
                        cr["scale"] = max(0.18, cr["scale"] + cr["z_grow"] * dt)

                        cr["frame_accum"] += dt * cr["flap_fps"]
                        if cr["frame_accum"] >= 1.0:
                            step_f = int(cr["frame_accum"])
                            cr["frame_accum"] -= step_f
                            cr["frame_idx"] = (cr["frame_idx"] + step_f) % n_cf

                        cr["opacity"] = max(0.0, min(1.0, (cr["life"] - t) / 0.40))
                        sp_list = self.crow_sprites_flipped if cr["flip_h"] else self.crow_sprites
                        _blit_bgra_fast(
                            frame_bgr,
                            sp_list[cr["frame_idx"]],
                            (cr["x"], cr["y"]),
                            scale=cr["scale"],
                            alpha_mult=cr["opacity"],
                            motion_blur=(cr["depth"] == 2 and cr["scale"] > 1.25),
                        )

            if self.effect_time >= self.BURST_TOTAL_DUR:
                self.state = "VANISHED"
                self._crows = []
                self._feathers = []
                self._smokes = []

        elif self.state == "VANISHED":
            if self._active_bg is not None and self._active_bg.shape == frame_bgr.shape:
                frame_bgr[:, :] = self._active_bg
            if self.feather_rot_cache:
                for vf in self._vanish_feathers:
                    vf["y"] += vf["vy"] * dt
                    vf["x"] += math.sin(vf["y"] * 0.025 + vf["wave_phase"]) * 32.0 * dt
                    vf["angle"] = (vf["angle"] + vf["spin"] * dt) % 360.0
                    if vf["y"] > fh + 30:
                        vf["y"] = -30.0 - random.uniform(40.0, 180.0)
                        vf["x"] = fw * random.uniform(0.20, 0.80)
                    ang_idx = int(vf["angle"] / 30.0) % 12
                    _blit_bgra_fast(frame_bgr, self.feather_rot_cache[vf["sprite_idx"]][ang_idx], (vf["x"], vf["y"]), scale=1.0, alpha_mult=0.85)

        elif self.state == "REAPPEARING":
            self.effect_time += dt
            prog = min(1.0, self.effect_time / self.REAPPEAR_DUR)
            if self._active_bg is not None and self._active_bg.shape == frame_bgr.shape:
                blended = frame_bgr.astype(np.float32) * prog + self._active_bg.astype(np.float32) * (1.0 - prog)
                frame_bgr[:, :] = np.clip(blended, 0, 255).astype(np.uint8)
            if self.smoke_sprites:
                _blit_bgra_fast(frame_bgr, self.smoke_sprites[0], (fw * 0.5, fh * 0.54), 2.3 - 1.3 * prog, alpha_mult=(1.0 - prog) * 0.75, fast_resize=True)
            if prog >= 1.0:
                self.state = "IDLE"
                self.effect_time = 0.0

        # 2b) Giai đoạn 0: Vòng Sharingan đỏ #FF3333 + khói đen rỉ quanh tay/vai khi đang tụ ấn (0.0s -> 0.5s)
        if self.state == "IDLE" and self._seal_anchor_norm is not None and self.seal_hold_time > 0.01:
            p0 = min(1.0, self.seal_hold_time / self.SEAL_HOLD_TARGET)
            sx = self._seal_anchor_norm[0] * fw
            sy = self._seal_anchor_norm[1] * fh
            if self.smoke_sprites:
                _blit_bgra_fast(frame_bgr, self.smoke_sprites[0], (sx - 75, sy + 55), 0.55 + 0.35 * p0, alpha_mult=0.32 * p0, fast_resize=True)
                _blit_bgra_fast(frame_bgr, self.smoke_sprites[-1], (sx + 75, sy + 55), 0.55 + 0.35 * p0, alpha_mult=0.32 * p0, fast_resize=True)
            _draw_sharingan_seal_ring(frame_bgr, (sx, sy), p0)

        # 3) Số đếm ngược 2... 1... khi bấm B chụp nền
        if countdown_display is not None:
            font = cv2.FONT_HERSHEY_SIMPLEX
            (tw, th), _ = cv2.getTextSize(countdown_display, font, 2.2, 4)
            tx = (fw - tw) // 2
            ty = (fh + th) // 2
            cv2.putText(frame_bgr, countdown_display, (tx + 2, ty + 2), font, 2.2, (15, 18, 25), 6, cv2.LINE_AA)
            cv2.putText(frame_bgr, countdown_display, (tx, ty), font, 2.2, (245, 252, 255), 4, cv2.LINE_AA)

        # 4) Viền xanh lá nháy 1 lần + 'Da luu nen!' biến mất sau 1.0s
        if self._bg_flash_timer > 0.0:
            self._bg_flash_timer = max(0.0, self._bg_flash_timer - dt)
            thick = max(4, int(round(10 * (self._bg_flash_timer / 0.40))))
            cv2.rectangle(frame_bgr, (2, 2), (fw - 3, fh - 3), (90, 235, 130), thick, cv2.LINE_AA)

        if self._bg_saved_toast_timer > 0.0:
            self._bg_saved_toast_timer = max(0.0, self._bg_saved_toast_timer - dt)
            toast = "Da luu nen!"
            font = cv2.FONT_HERSHEY_SIMPLEX
            (tw, th), _ = cv2.getTextSize(toast, font, 0.72, 2)
            tx = (fw - tw) // 2
            ty = 48
            ov = frame_bgr.copy()
            cv2.rectangle(ov, (tx - 16, ty - th - 10), (tx + tw + 16, ty + 10), (18, 34, 24), -1)
            cv2.addWeighted(ov, 0.72, frame_bgr, 0.28, 0.0, dst=frame_bgr)
            cv2.rectangle(frame_bgr, (tx - 16, ty - th - 10), (tx + tw + 16, ty + 10), (90, 235, 130), 1, cv2.LINE_AA)
            cv2.putText(frame_bgr, toast, (tx, ty), font, 0.72, (150, 255, 175), 2, cv2.LINE_AA)
