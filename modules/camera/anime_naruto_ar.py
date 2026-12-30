# -*- coding: utf-8 -*-
"""
================================================================================
🌀 ANIME: NARUTO RASENGAN AR MODULE (modules/camera/anime_naruto_ar.py)
  - Độc lập hoàn toàn, tương thích cả chạy in-process lẫn subprocess (.venv_concho).
  - Phụ kiện khuôn mặt (MediaPipe Face Mesh, max_num_faces=1, refine_landmarks=False):
      1. Băng trán Konoha (Konoha Headband) sinh sẵn trong RAM bằng PIL (PNG RGBA),
         tự co giãn theo khoảng cách mặt và xoay mượt theo góc nghiêng đầu (roll).
      2. Vết râu Naruto (3 cặp vệt râu mảnh hơi cong đối xứng 2 bên má, anti-aliased).
  - Cử chỉ bàn tay (MediaPipe Hands):
      3. Quả cầu Rasengan phát sáng xanh dương–trắng (additive blending), xoay liên tục
         kèm các vòng xoáy chakra & hạt năng lượng bay quanh lõi, scale-in/fade-out mượt
         khi xòe hoặc khum nhẹ lòng bàn tay hướng về camera.
  - Thanh trạng thái góc trên phải trong cửa sổ Camera cho phép xem & bấm bật/tắt nhanh
    3 hiệu ứng (hoặc phím 1/2/3, Esc/Q để đóng).
================================================================================
"""

import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    import numpy as np
except Exception:
    np = None

try:
    import cv2
except Exception:
    cv2 = None

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:
    Image = ImageDraw = ImageFont = None

try:
    import mediapipe as mp
    HAS_MEDIAPIPE = hasattr(mp, "solutions")
except Exception:
    mp = None
    HAS_MEDIAPIPE = False

try:
    from .karasu_bunshin import KarasuBunshinEngine
except Exception:
    try:
        from karasu_bunshin import KarasuBunshinEngine
    except Exception:
        KarasuBunshinEngine = None


WINDOW_TITLE_NARUTO = "Con Meo - Cu chi Camera (Ctrl+Alt+G) [Che do Anime: Naruto Rasenshuriken]"
WINDOW_TITLE_ITACHI = "Con Meo - Cu chi Camera (Ctrl+Alt+G) [Che do Anime: Itachi Karasu Bunshin]"
WINDOW_TITLE = WINDOW_TITLE_NARUTO


def resource_path(rel_path):
    """Phân giải đường dẫn tài nguyên tương thích PyInstaller _MEIPASS và dev mode."""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, str(rel_path or "").lstrip("/\\"))


# ==============================================================================
# 1. TẠO ASSET BĂNG TRÁN KONOHA TRONG RAM (RGBA, KHÔNG CẦN FILE NGOÀI)
# ==============================================================================
def build_konoha_headband_rgba(width=460, height=120):
    """
    Sinh ảnh băng trán Konoha nền trong suốt (RGBA numpy array) ngay trong RAM:
      - Dải vải xanh navy đậm hơi bo cong ôm trán, có bóng đổ nhẹ ở mép.
      - Miếng kim loại bạc xước ở chính giữa với 6 đinh tán 2 bên.
      - Biểu tượng Làng Lá (Konoha spiral leaf) sắc nét ở tâm miếng kim loại.
    """
    if np is None:
        return None

    if Image is not None and ImageDraw is not None:
        img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img, "RGBA")

        # 1) Dải vải xanh navy đậm (#16284C -> #1E3563)
        band_y0 = int(height * 0.16)
        band_y1 = int(height * 0.84)
        band_h = band_y1 - band_y0
        for y in range(band_y0, band_y1):
            t = (y - band_y0) / max(1, band_h - 1)
            shade = 1.0 - 0.30 * abs(t - 0.45) * 2.0
            r = int(20 * shade)
            g = int(42 * shade)
            b = int(84 * shade)
            draw.line([(12, y), (width - 12, y)], fill=(r, g, b, 242))

        # Bo nhẹ 2 đầu dải vải (viền tối mềm, không bị cứng gắt) + đường chỉ may mảnh
        draw.rounded_rectangle(
            [8, band_y0, width - 8, band_y1],
            radius=16,
            outline=(14, 26, 52, 160),
            width=2,
        )
        draw.line([(20, band_y0 + 7), (width - 20, band_y0 + 7)], fill=(54, 86, 144, 110), width=1)
        draw.line([(20, band_y1 - 7), (width - 20, band_y1 - 7)], fill=(12, 22, 46, 120), width=1)

        # 2) Miếng kim loại bạc ở giữa
        pw = int(width * 0.44)
        ph = int(height * 0.62)
        px0 = (width - pw) // 2
        py0 = (height - ph) // 2
        px1 = px0 + pw
        py1 = py0 + ph

        # Bóng đổ mềm dưới miếng kim loại
        draw.rounded_rectangle(
            [px0 + 2, py0 + 3, px1 + 2, py1 + 3],
            radius=10,
            fill=(8, 14, 28, 110),
        )

        # Nền kim loại bạc gradient dọc + ánh sáng chéo
        for x in range(px0, px1):
            tx = (x - px0) / max(1, pw - 1)
            spec = math.exp(-((tx - 0.36) ** 2) / 0.04) * 48.0
            spec2 = math.exp(-((tx - 0.72) ** 2) / 0.03) * 28.0
            val = int(min(248, max(150, 185 + spec + spec2 - abs(tx - 0.5) * 34)))
            draw.line([(x, py0 + 2), (x, py1 - 2)], fill=(val, val + 3, min(255, val + 8), 252))

        draw.rounded_rectangle(
            [px0, py0, px1, py1],
            radius=10,
            outline=(78, 88, 104, 210),
            width=2,
        )
        draw.rounded_rectangle(
            [px0 + 3, py0 + 3, px1 - 3, py1 - 3],
            radius=8,
            outline=(238, 245, 252, 165),
            width=1,
        )

        # 6 đinh tán (3 trái, 3 phải)
        rivet_r = max(3, int(ph * 0.062))
        for rx in (px0 + int(pw * 0.085), px1 - int(pw * 0.085)):
            for frac in (0.24, 0.50, 0.76):
                ry = int(py0 + ph * frac)
                draw.ellipse([rx - rivet_r, ry - rivet_r, rx + rivet_r, ry + rivet_r],
                             fill=(122, 132, 146, 245), outline=(74, 82, 96, 200), width=1)
                draw.ellipse([rx - rivet_r + 1, ry - rivet_r + 1, rx, ry], fill=(242, 247, 255, 210))

        # 3) Biểu tượng Làng Lá (Konoha spiral) canh chuẩn tâm miếng kim loại bạc
        cx = (px0 + px1) * 0.50
        cy = (py0 + py1) * 0.52
        scale = ph * 0.31
        pts = []
        steps = 72
        for i in range(steps):
            t = i / float(steps - 1)
            theta = t * (2.60 * math.pi) - 0.45
            rad = scale * (0.08 + 0.88 * t)
            x = cx + math.cos(theta) * rad
            y = cy + math.sin(theta) * rad * 0.88
            pts.append((x, y))
        stroke_w = max(3, int(ph * 0.068))
        draw.line(pts, fill=(32, 36, 44, 235), width=stroke_w, joint="curve")

        # Đuôi lá kéo gọn sang phải dưới
        tail_start = pts[-1]
        tail_end = (cx + scale * 1.24, cy + scale * 0.54)
        draw.line([tail_start, tail_end], fill=(32, 36, 44, 235), width=stroke_w)

        # Tam giác mũi nhọn đặc trưng bên trái xoắn ốc
        tip_pts = [
            (cx - scale * 0.74, cy - scale * 0.14),
            (cx - scale * 1.38, cy + scale * 0.32),
            (cx - scale * 0.56, cy + scale * 0.38),
        ]
        draw.polygon(tip_pts, fill=(32, 36, 44, 235))

        return np.array(img, dtype=np.uint8)

    # Fallback OpenCV thuần nếu thiếu Pillow
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    cv2.rectangle(rgba, (10, 18), (width - 10, height - 18), (22, 44, 88, 240), -1)
    cv2.rectangle(rgba, (width // 3, 22), (2 * width // 3, height - 22), (200, 206, 214, 252), -1)
    return rgba


# ==============================================================================
# 2. CÁC HÀM VẼ AR HIỆU NĂNG CAO (HEADBAND, WHISKERS, SPINNING RASENGAN)
# ==============================================================================
def _overlay_rgba_rotated(frame_bgr, rgba_img, center_xy, target_w, angle_deg):
    """Xoay và dán ảnh RGBA (BGRA sau chuyển kênh) lên frame BGR với alpha blending mượt."""
    if rgba_img is None or target_w < 16:
        return
    fh, fw = frame_bgr.shape[:2]
    oh, ow = rgba_img.shape[:2]
    scale = float(target_w) / float(ow)
    nw = max(8, int(round(ow * scale)))
    nh = max(8, int(round(oh * scale)))

    resized = cv2.resize(rgba_img, (nw, nh), interpolation=cv2.INTER_AREA)
    # Chuyển RGBA -> BGRA cho OpenCV
    bgra = cv2.cvtColor(resized, cv2.COLOR_RGBA2BGRA)

    # Xoay quanh tâm với khung mở rộng để không bị cắt góc
    rad = math.radians(angle_deg)
    cos_a = abs(math.cos(rad))
    sin_a = abs(math.sin(rad))
    rot_w = int(math.ceil(nw * cos_a + nh * sin_a))
    rot_h = int(math.ceil(nw * sin_a + nh * cos_a))
    M = cv2.getRotationMatrix2D((nw / 2.0, nh / 2.0), -angle_deg, 1.0)
    M[0, 2] += (rot_w - nw) / 2.0
    M[1, 2] += (rot_h - nh) / 2.0
    rotated = cv2.warpAffine(
        bgra, M, (rot_w, rot_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0, 0),
    )

    cx, cy = int(round(center_xy[0])), int(round(center_xy[1]))
    x0 = cx - rot_w // 2
    y0 = cy - rot_h // 2
    x1 = x0 + rot_w
    y1 = y0 + rot_h

    # Cắt vùng hợp lệ trong khung hình
    sx0 = max(0, -x0)
    sy0 = max(0, -y0)
    dx0 = max(0, x0)
    dy0 = max(0, y0)
    dx1 = min(fw, x1)
    dy1 = min(fh, y1)
    if dx1 <= dx0 or dy1 <= dy0:
        return

    sx1 = sx0 + (dx1 - dx0)
    sy1 = sy0 + (dy1 - dy0)
    patch = rotated[sy0:sy1, sx0:sx1]
    alpha = (patch[:, :, 3:4].astype(np.float32)) / 255.0
    roi = frame_bgr[dy0:dy1, dx0:dx1].astype(np.float32)
    fg = patch[:, :, :3].astype(np.float32)
    blended = fg * alpha + roi * (1.0 - alpha)
    frame_bgr[dy0:dy1, dx0:dx1] = np.clip(blended, 0, 255).astype(np.uint8)


def draw_naruto_whiskers(frame_bgr, landmarks, fw, fh):
    """Vẽ 3 cặp vết râu Naruto mảnh, hơi cong, đen mờ (anti-aliased) bám sát landmark 2 bên má."""
    def _pt(idx):
        lm = landmarks[idx]
        return np.array([lm.x * fw, lm.y * fh], dtype=np.float32)

    # Cặp điểm chuẩn trên má trái và má phải (trong -> ngoài)
    # MediaPipe Face Mesh: mũi/cạnh mũi (205, 50, 207) -> gò má ngoài (123, 147, 213) và đối xứng bên phải
    left_inner = _pt(205)
    left_outer = _pt(123)
    right_inner = _pt(425)
    right_outer = _pt(352)

    # Vector hướng dọc khuôn mặt (trán 10 -> cằm 152) để xếp 3 vệt râu đều nhau
    down_vec = _pt(152) - _pt(10)
    face_h = float(np.linalg.norm(down_vec)) + 1e-5
    down_u = down_vec / face_h
    spacing = face_h * 0.048
    thickness = max(2, int(round(face_h * 0.011)))

    overlay = frame_bgr.copy()

    for inner_p, outer_p in ((left_inner, left_outer), (right_inner, right_outer)):
        cheek_vec = outer_p - inner_p
        # Thu gọn chiều dài vệt râu nằm gọn trên má
        p_start_base = inner_p + cheek_vec * 0.14
        p_end_base = inner_p + cheek_vec * 0.90

        for k, row_off in enumerate((-1.0, 0.0, 1.0)):
            # Độ nghiêng nhẹ hơi xòe ra ngoài tự nhiên như râu Naruto
            p0 = p_start_base + down_u * (row_off * spacing * 0.85)
            p2 = p_end_base + down_u * (row_off * spacing * 1.15)
            # Điểm uốn cong nhẹ ở giữa
            mid = (p0 + p2) * 0.5 + down_u * (spacing * (0.14 if k != 2 else 0.06))
            # Bezier bậc 2 -> 9 điểm mượt
            curve = []
            for s in range(9):
                t = s / 8.0
                pt = ((1.0 - t) ** 2) * p0 + 2.0 * (1.0 - t) * t * mid + (t ** 2) * p2
                curve.append([int(round(pt[0])), int(round(pt[1]))])
            pts_arr = np.array(curve, dtype=np.int32).reshape((-1, 1, 2))
            cv2.polylines(overlay, [pts_arr], False, (18, 18, 22), thickness, cv2.LINE_AA)

    # Pha mờ nhẹ (alpha ~ 0.62) để hòa vào da tự nhiên
    cv2.addWeighted(overlay, 0.62, frame_bgr, 0.38, 0.0, dst=frame_bgr)


def is_rasengan_hand_open(hand_landmarks):
    """
    Kiểm tra bàn tay đang xòe hoặc khum nhẹ lòng bàn tay hướng về camera (tách bạch 100% với ấn 2 ngón Itachi):
      - Yêu cầu cả 4-5 ngón mở (trong đó có ít nhất ngón áp út hoặc út cũng duỗi ra, không bị nhầm với ấn Itachi).
    """
    lm = hand_landmarks.landmark
    wrist = lm[0]

    def _dist(a, b):
        return math.hypot(a.x - b.x, a.y - b.y)

    idx_open = _dist(lm[8], wrist) > _dist(lm[6], wrist) * 1.06
    mid_open = _dist(lm[12], wrist) > _dist(lm[10], wrist) * 1.06
    ring_open = _dist(lm[16], wrist) > _dist(lm[14], wrist) * 1.06
    pinky_open = _dist(lm[20], wrist) > _dist(lm[18], wrist) * 1.06
    thumb_open = _dist(lm[4], lm[17]) > _dist(lm[3], lm[17]) * 1.04
    open_count = int(idx_open) + int(mid_open) + int(ring_open) + int(pinky_open) + int(thumb_open)
    return open_count >= 4 and (ring_open or pinky_open)


def compute_rasengan_anchor(hand_landmarks, fw, fh):
    """
    Tính tâm lơ lửng phía trên lòng bàn tay (dịch Y lên 0.80 * hand_size, tách gọn trên đầu ngón tay)
    và trả về (anchor_xy, hand_size) để tính kích thước đĩa 4 cánh (3.2x-3.8x hand_size) & cầu lõi 1:1.
    """
    lm = hand_landmarks.landmark
    palm_ids = (0, 5, 9, 13, 17)
    cx = sum(lm[i].x for i in palm_ids) / len(palm_ids) * fw
    cy = sum(lm[i].y for i in palm_ids) / len(palm_ids) * fh

    # Kích thước tham chiếu bàn tay: khoảng cách cổ tay (0) -> khớp gốc ngón giữa (9)
    wx, wy = lm[0].x * fw, lm[0].y * fh
    mx, my = lm[9].x * fw, lm[9].y * fh
    hand_size = math.hypot(mx - wx, my - wy)
    hand_size = max(42.0, min(240.0, hand_size))

    # Tâm lơ lửng trên lòng bàn tay: center_y = palm_y - int(hand_size * 0.80), tách gọn trên đầu ngón
    min_tip_y = min(lm[i].y * fh for i in (4, 8, 12, 16, 20))
    elevated_y = cy - hand_size * 0.80
    anchor_x = cx
    anchor_y = min(elevated_y, min_tip_y - hand_size * 0.34)
    return (anchor_x, anchor_y), hand_size


def draw_hand_skeleton_neon(frame_bgr, hand_landmarks, fw, fh, intensity=1.0):
    """Vẽ khung xương bàn tay nét mảnh màu xanh cyan nhạt (#80DEEA) độ mờ nhẹ khớp thẩm mỹ quả cầu."""
    if intensity <= 0.05:
        return
    lm = hand_landmarks.landmark
    conns = (
        (0, 1), (1, 2), (2, 3), (3, 4),
        (0, 5), (5, 6), (6, 7), (7, 8),
        (5, 9), (9, 10), (10, 11), (11, 12),
        (9, 13), (13, 14), (14, 15), (15, 16),
        (13, 17), (17, 18), (18, 19), (19, 20), (0, 17),
    )
    overlay = frame_bgr.copy()
    pts = [(int(round(p.x * fw)), int(round(p.y * fh))) for p in lm]
    # #80DEEA -> BGR (234, 222, 128)
    for a, b in conns:
        cv2.line(overlay, pts[a], pts[b], (234, 222, 128), 1, cv2.LINE_AA)
    for px, py in pts:
        cv2.circle(overlay, (px, py), 3, (234, 222, 128), -1, cv2.LINE_AA)
        cv2.circle(overlay, (px, py), 3, (255, 252, 240), 1, cv2.LINE_AA)
    alpha = min(0.58, 0.48 * intensity)
    cv2.addWeighted(overlay, alpha, frame_bgr, 1.0 - alpha, 0.0, dst=frame_bgr)


def is_hand_fist(hand_landmarks):
    """Kiểm tra cử chỉ nắm tay (Fist Reset): tối đa 1 ngón mở."""
    lm = hand_landmarks.landmark
    wrist = lm[0]

    def _dist(a, b):
        return math.hypot(a.x - b.x, a.y - b.y)

    open_count = 0
    for tip_i, pip_i in ((8, 6), (12, 10), (16, 14), (20, 18)):
        if _dist(lm[tip_i], wrist) > _dist(lm[pip_i], wrist) * 1.06:
            open_count += 1
    return open_count <= 1


def _screen_blend_roi(frame_bgr, fg_patch, dx0, dy0, dx1, dy1, alpha=0.68):
    """
    Screen Blending có kiểm soát alpha (0.55–0.75):
      screen = 255 - ((255 - bg) * (255 - fg)) // 255
      out    = bg * (1 - alpha) + screen * alpha
    Giữ trọn chi tiết vân xoáy khí, không bao giờ cháy trắng gắt như cv2.add.
    """
    if alpha <= 0.01:
        return
    bg = frame_bgr[dy0:dy1, dx0:dx1].astype(np.uint16)
    fg = fg_patch.astype(np.uint16)
    screen = 255 - (((255 - bg) * (255 - fg)) // 255)
    a = min(1.0, max(0.0, float(alpha)))
    out = bg.astype(np.float32) * (1.0 - a) + screen.astype(np.float32) * a
    frame_bgr[dy0:dy1, dx0:dx1] = np.clip(out, 0, 255).astype(np.uint8)


def build_rasenshuriken_blades_bgr(size=512):
    """
    Tạo sẵn sprite 4 cánh Rasenshuriken chuẩn Anime trong RAM (BGR uint8 cho Screen Blending):
      - Tông trắng tinh phát sáng (#FFFFFF) làm chủ đạo, chỉ phớt xanh băng cực nhẹ (#E0FFFF) ở tâm.
      - 4 cánh lưỡi liềm bản cực to và dày liền khối với tâm (kiểu chong chóng phong độn khổng lồ),
        thân cánh phình rộng rồi vuốt cong nhọn về đầu cánh.
      - Phủ lớp sương gió trắng mờ + vòng khí xoáy mềm bao quanh mép ngoài 4 cánh.
    """
    if np is None or cv2 is None:
        return None

    cx = cy = size // 2
    max_r = size * 0.47

    def _draw_4_anime_blades(canvas, angle_offset_rad, color_bgr, width_scale=1.0, r_scale=1.0):
        for k in range(4):
            a0 = angle_offset_rad + k * (math.pi * 0.5)
            outer_edge = []
            inner_edge = []
            steps = 28
            for s in range(steps):
                t = s / float(steps - 1)
                rad = max_r * r_scale * (0.05 + 0.95 * t)
                # Dáng chong chóng lưỡi liềm anime bản rất dày, cong mạnh rồi vuốt nhọn sắc ở mũi
                ang_out = a0 + 1.08 * (t ** 1.15)
                # Phình rộng ở thân cánh (t ~ 0.35-0.65), liền khối với tâm (t ~ 0), vuốt nhọn ở mũi (t -> 1)
                body = (math.sin(t * math.pi) ** 0.72) * 0.82 + (1.0 - t) ** 2.2 * 0.45
                ang_in = ang_out - body * width_scale
                outer_edge.append([int(round(cx + math.cos(ang_out) * rad)), int(round(cy + math.sin(ang_out) * rad))])
                inner_edge.append([int(round(cx + math.cos(ang_in) * rad)), int(round(cy + math.sin(ang_in) * rad))])
            poly = np.array(outer_edge + list(reversed(inner_edge)), dtype=np.int32).reshape((-1, 1, 2))
            cv2.fillPoly(canvas, [poly], color_bgr, cv2.LINE_AA)

    # 1) Lớp sương gió trắng mờ dày đặc (soft radial/Gaussian wind mist) + vòng khí xoáy bao ngoài
    layer_mist = np.zeros((size, size, 3), dtype=np.uint8)
    for lag_i, weight in ((0, 0.85), (1, 0.62), (2, 0.44), (3, 0.28), (4, 0.16)):
        tmp = np.zeros((size, size, 3), dtype=np.uint8)
        _draw_4_anime_blades(tmp, -lag_i * 0.14, (242, 244, 240), width_scale=1.18, r_scale=1.02)
        layer_mist = cv2.add(layer_mist, np.clip(tmp.astype(np.float32) * weight, 0, 255).astype(np.uint8))
    # Vòng khí xoáy mờ bao quanh mép ngoài 4 cánh
    cv2.circle(layer_mist, (cx, cy), int(max_r * 0.86), (220, 224, 220), 10, cv2.LINE_AA)
    cv2.circle(layer_mist, (cx, cy), int(max_r * 0.96), (180, 188, 184), 6, cv2.LINE_AA)
    layer_mist = cv2.GaussianBlur(layer_mist, (45, 45), 0)

    # 2) Thân 4 cánh trắng rực dày liền khối tâm + motion-blur bám đuôi
    layer_body = np.zeros((size, size, 3), dtype=np.uint8)
    for lag_i, weight in ((0, 1.0), (1, 0.55), (2, 0.28)):
        tmp = np.zeros((size, size, 3), dtype=np.uint8)
        _draw_4_anime_blades(tmp, -lag_i * 0.10, (255, 255, 255), width_scale=0.96, r_scale=0.99)
        layer_body = cv2.add(layer_body, np.clip(tmp.astype(np.float32) * weight, 0, 255).astype(np.uint8))
    # Lõi hợp nhất tâm cánh trắng tinh
    cv2.circle(layer_body, (cx, cy), int(max_r * 0.34), (255, 255, 255), -1, cv2.LINE_AA)
    layer_body_soft = cv2.GaussianBlur(layer_body, (15, 15), 0)

    # 3) Lớp ánh xanh băng cực nhẹ (#E0FFFF -> BGR 255, 255, 224) chỉ ở chính tâm lõi cầu
    layer_core = np.zeros((size, size, 3), dtype=np.uint8)
    cv2.circle(layer_core, (cx, cy), int(max_r * 0.22), (255, 255, 224), -1, cv2.LINE_AA)
    layer_core = cv2.GaussianBlur(layer_core, (21, 21), 0)

    # Gộp mượt không viền cứng
    combined = cv2.addWeighted(layer_mist, 0.72, layer_body_soft, 0.78, 0.0)
    combined = cv2.addWeighted(combined, 0.82, layer_body, 0.65, 0.0)
    combined = cv2.addWeighted(combined, 0.92, layer_core, 0.35, 0.0)
    return combined


class RasenganChargeState:
    """
    Máy trạng thái tích tụ năng lượng Rasengan -> Rasenshuriken theo thời gian giữ tay (time.perf_counter):
      - Giai đoạn 1 (0.0s -> 1.8s): Tụ Rasengan (scale 0.5x -> 1.2x, tăng tốc xoay & độ sáng).
      - Giai đoạn 2 (1.8s -> 2.5s): Chuyển hóa (bung vòng shockwave + kéo dài 4 cánh phi tiêu gió).
      - Giai đoạn 3 (>= 2.5s):      Rasenshuriken Toàn Lực (4 cánh lớn ~3.6x-4x đường kính ban đầu, quay nhanh).
      - Fist Reset / Mất tay:       Thu nhỏ & mờ tắt nhanh trong 0.25s, reset charge_time = 0.0.
    """

    STAGE1_END = 1.8
    STAGE2_END = 2.5
    DISMISS_DURATION = 0.25

    def __init__(self):
        self.charge_time = 0.0
        self.dismiss_time = 0.0
        self.dismissing = False
        self._last_peak_charge = 0.0
        self.phase = 0.0
        self.blade_angle_deg = 0.0

    def update(self, dt, hand_open, fist_closed=False):
        dt = max(0.0, min(0.15, float(dt)))
        if hand_open and not fist_closed:
            if self.dismissing:
                # Mở tay lại sau khi nắm tay -> tụ mới từ đầu
                self.dismissing = False
                self.dismiss_time = 0.0
                self.charge_time = 0.0
            self.charge_time += dt
            self._last_peak_charge = self.charge_time
            # Tốc độ xoay tăng mạnh khi đạt RASENSHURIKEN (MAX)
            p_total = min(1.0, self.charge_time / self.STAGE2_END)
            self.phase += dt * (5.2 + 10.5 * p_total)
            self.blade_angle_deg = (self.blade_angle_deg + dt * (540.0 + 620.0 * p_total)) % 360.0
        else:
            # Nắm tay hoặc rút tay khỏi khung hình -> thu nhỏ & mờ tắt trong 0.25s, reset charge_time = 0.0
            if self.charge_time > 0.0 and not self.dismissing:
                self._last_peak_charge = self.charge_time
                self.charge_time = 0.0
                self.dismissing = True
                self.dismiss_time = 0.0
            if self.dismissing:
                self.dismiss_time += dt
                self.phase += dt * 7.0
                self.blade_angle_deg = (self.blade_angle_deg + dt * 520.0) % 360.0
                if self.dismiss_time >= self.DISMISS_DURATION:
                    self.dismissing = False
                    self.dismiss_time = 0.0
                    self._last_peak_charge = 0.0
        return self.snapshot()

    def snapshot(self):
        if self.dismissing:
            fade = max(0.0, 1.0 - (self.dismiss_time / self.DISMISS_DURATION))
            eff_charge = self._last_peak_charge
            active = fade > 0.01
            shrink = 0.35 + 0.65 * fade
        else:
            eff_charge = self.charge_time
            fade = min(1.0, eff_charge / 0.18) if eff_charge > 0.0 else 0.0
            active = eff_charge > 0.0
            shrink = 1.0

        if not active:
            return {
                "active": False, "stage": 0, "charge_time": 0.0, "charge_pct": 0,
                "core_scale": 0.5, "blade_scale": 0.0, "shockwave_t": -1.0,
                "intensity": 0.0, "phase": self.phase, "blade_angle_deg": self.blade_angle_deg,
                "label": "", "is_max": False,
            }

        if eff_charge < self.STAGE1_END:
            stage = 1
            p1 = eff_charge / self.STAGE1_END
            core_scale = (0.50 + 0.70 * p1) * shrink
            blade_scale = 0.0
            shockwave_t = -1.0
            intensity = (0.62 + 0.38 * p1) * fade
        elif eff_charge < self.STAGE2_END:
            stage = 2
            t_m = (eff_charge - self.STAGE1_END) / (self.STAGE2_END - self.STAGE1_END)
            core_scale = (1.05 + 0.05 * t_m) * shrink
            blade_scale = (t_m ** 0.75) * shrink
            shockwave_t = t_m
            intensity = 1.0 * fade
        else:
            stage = 3
            pulse = 1.0 + 0.025 * math.sin(self.phase * 1.4)
            # Giữ lõi cầu vừa phải (tối đa ~1.1x) để nổi bật độ đồ sộ của 4 cánh phi tiêu gió
            core_scale = 1.10 * pulse * shrink
            blade_scale = 1.0 * pulse * shrink
            shockwave_t = -1.0
            intensity = 1.0 * fade

        pct = int(min(100, round((self.charge_time / self.STAGE2_END) * 100.0))) if not self.dismissing else 0
        is_max = (stage == 3 and not self.dismissing)
        label = "RASENSHURIKEN (MAX)" if is_max else (f"Rasengan (Dang tu {pct}%)" if not self.dismissing else "")
        return {
            "active": True,
            "stage": stage,
            "charge_time": self.charge_time,
            "charge_pct": pct,
            "core_scale": core_scale,
            "blade_scale": blade_scale,
            "shockwave_t": shockwave_t,
            "intensity": intensity,
            "phase": self.phase,
            "blade_angle_deg": self.blade_angle_deg,
            "label": label,
            "is_max": is_max,
        }


def draw_rasenshuriken_blades_3d(frame_bgr, blades_sprite, center_xy, hand_size, blade_scale, angle_deg, intensity=1.0, scale_y=0.38):
    """
    Lớp 1 — Đĩa 4 Cánh Trắng Nằm Ngang 3D (Bắt buộc Xoay Trước -> Ép Dọc Sau):
      - Bước 1: Xoay sprite vuông (N x N) quanh tâm theo `angle_deg` bằng `cv2.warpAffine`.
      - Bước 2: Sau khi xoay xong, dùng `cv2.resize` ép dẹt trục dọc Y (`scale_y = 0.38`, trong 0.36-0.42).
      - Bước 3: TUYỆT ĐỐI KHÔNG xoay thêm theo góc cổ tay -> trục ngang song song cạnh dưới màn hình.
      - Chiều ngang đĩa `disk_w` ~ 3.5x `hand_size` (trong khoảng 3.2x-3.8x), cắt biên ROI an toàn.
    """
    if blades_sprite is None or blade_scale <= 0.02 or intensity <= 0.02:
        return
    fh, fw = frame_bgr.shape[:2]
    sh, sw = blades_sprite.shape[:2]

    disk_w = max(48, int(round(hand_size * 3.55 * blade_scale)))
    disk_h = max(18, int(round(disk_w * float(scale_y))))

    cx, cy = int(round(center_xy[0])), int(round(center_xy[1]))
    x0 = cx - disk_w // 2
    y0 = cy - disk_h // 2
    x1 = x0 + disk_w
    y1 = y0 + disk_h

    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(fw, x1), min(fh, y1)
    if dx1 <= dx0 or dy1 <= dy0:
        return

    # Bước 1: Xoay sprite vuông quanh tâm trước
    M = cv2.getRotationMatrix2D((sw / 2.0, sh / 2.0), angle_deg, 1.0)
    rotated = cv2.warpAffine(blades_sprite, M, (sw, sh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
    # Bước 2: Ép dẹt trục dọc Y sau khi xoay (khóa nằm ngang song song cạnh dưới màn hình)
    horizontal_disk = cv2.resize(rotated, (disk_w, disk_h), interpolation=cv2.INTER_LINEAR)

    sx0, sy0 = dx0 - x0, dy0 - y0
    sx1, sy1 = sx0 + (dx1 - dx0), sy0 + (dy1 - dy0)
    patch = horizontal_disk[sy0:sy1, sx0:sx1]
    if patch.shape[0] != (dy1 - dy0) or patch.shape[1] != (dx1 - dx0):
        return
    _screen_blend_roi(frame_bgr, patch, dx0, dy0, dx1, dy1, alpha=0.86 * float(intensity))


def draw_shockwave_ring_3d(frame_bgr, center_xy, hand_size, shockwave_t, intensity=1.0, scale_y=0.38):
    """Vẽ vòng sóng xung kích khí trắng nằm ngang 3D (scale_y=0.38) trong Giai đoạn 2 (1.8s -> 2.5s)."""
    if shockwave_t < 0.0 or shockwave_t >= 1.0 or intensity <= 0.02:
        return
    fh, fw = frame_bgr.shape[:2]
    ax = int(round(hand_size * (0.65 + 1.45 * shockwave_t)))
    ay = max(8, int(round(ax * float(scale_y))))
    alpha = (1.0 - shockwave_t) * intensity * 0.72
    if alpha <= 0.02:
        return
    pad = ax + 18
    cx, cy = int(round(center_xy[0])), int(round(center_xy[1]))
    x0, y0 = cx - pad, cy - pad
    x1, y1 = cx + pad, cy + pad
    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(fw, x1), min(fh, y1)
    if dx1 <= dx0 or dy1 <= dy0:
        return
    box = pad * 2
    ring = np.zeros((box, box, 3), dtype=np.uint8)
    cv2.ellipse(ring, (pad, pad), (ax, ay), 0, 0, 360, (255, 255, 240), 3, cv2.LINE_AA)
    ring = cv2.GaussianBlur(ring, (9, 9), 0)
    sx0, sy0 = dx0 - x0, dy0 - y0
    sx1, sy1 = sx0 + (dx1 - dx0), sy0 + (dy1 - dy0)
    _screen_blend_roi(frame_bgr, ring[sy0:sy1, sx0:sx1], dx0, dy0, dx1, dy1, alpha=alpha)


def draw_rasengan_additive(frame_bgr, center_xy, radius, phase_rad, intensity=1.0, extra_halo=False):
    """
    Lớp 2 — Quả Cầu Lõi 3D (Tỷ lệ hình tròn 1:1, KHÔNG bị ép dẹt theo đĩa cánh):
      - Tâm trắng rực + vân xoáy mảnh xanh băng (#E0F7FA / #80DEEA) + Screen Blending tạo khối 3D nổi rõ.
    """
    if intensity <= 0.02 or radius < 10:
        return
    fh, fw = frame_bgr.shape[:2]
    r = int(round(radius))
    pad = int(r * (1.75 if extra_halo else 1.50))
    box = pad * 2 + 1

    cx, cy = int(round(center_xy[0])), int(round(center_xy[1]))
    x0, y0 = cx - pad, cy - pad
    x1, y1 = x0 + box, y0 + box

    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(fw, x1), min(fh, y1)
    if dx1 <= dx0 or dy1 <= dy0:
        return

    glow = np.zeros((box, box, 3), dtype=np.uint8)
    c = (pad, pad)

    # 1) Hào quang cầu 1:1 dịu: viền xanh băng (#80DEEA -> BGR 234,222,128), thân trắng xanh (#E0F7FA), lõi trắng nhỏ
    if extra_halo:
        cv2.circle(glow, c, int(r * 1.28), (175, 165, 90), -1, cv2.LINE_AA)
    cv2.circle(glow, c, int(r * 1.02), (234, 222, 128), -1, cv2.LINE_AA)   # #80DEEA
    cv2.circle(glow, c, int(r * 0.74), (250, 247, 224), -1, cv2.LINE_AA)   # #E0F7FA
    cv2.circle(glow, c, max(3, int(r * 0.24)), (255, 255, 255), -1, cv2.LINE_AA)
    ksize = max(13, (r // 2) | 1)
    if ksize % 2 == 0:
        ksize += 1
    glow = cv2.GaussianBlur(glow, (ksize, ksize), 0)

    # 2) Vân xoáy mảnh sắc nét (#E0F7FA & #80DEEA) + vòng vỏ cầu 1:1 tạo khối 3D rõ nét
    swirls = np.zeros((box, box, 3), dtype=np.uint8)
    cv2.circle(swirls, c, int(r * 0.94), (234, 222, 128), 1, cv2.LINE_AA)
    for ring_i in range(7):
        ang_deg = math.degrees(phase_rad * (1.8 + 0.35 * ring_i) * (1 if ring_i % 2 == 0 else -1)) + ring_i * 27.0
        ax = max(6, int(r * (0.42 + 0.08 * ring_i)))
        ay = max(4, int(ax * (0.38 + 0.12 * ((ring_i + 1) % 3))))
        start_a = (ring_i * 51 + int(math.degrees(phase_rad * 2.8))) % 360
        end_a = start_a + 245
        col = (250, 247, 224) if ring_i % 2 == 0 else (234, 222, 128)
        cv2.ellipse(swirls, c, (ax, ay), ang_deg, start_a, end_a, col, 1, cv2.LINE_AA)

    for arm in range(3):
        base_a = phase_rad * 4.0 + arm * (2.0 * math.pi / 3.0)
        pts = []
        for s in range(16):
            t = s / 15.0
            rad_s = r * (0.12 + 0.82 * t)
            a = base_a + t * 3.4
            px = int(round(pad + math.cos(a) * rad_s))
            py = int(round(pad + math.sin(a) * rad_s))
            pts.append([px, py])
        cv2.polylines(swirls, [np.array(pts, dtype=np.int32).reshape((-1, 1, 2))], False, (250, 247, 224), 1, cv2.LINE_AA)

    swirls_soft = cv2.GaussianBlur(swirls, (5, 5), 0)
    combined = cv2.addWeighted(glow, 0.72, swirls, 0.88, 0.0)
    combined = cv2.addWeighted(combined, 1.0, swirls_soft, 0.40, 0.0)
    cv2.circle(combined, c, max(3, int(r * 0.24)), (255, 255, 255), -1, cv2.LINE_AA)

    sx0, sy0 = dx0 - x0, dy0 - y0
    sx1, sy1 = sx0 + (dx1 - dx0), sy0 + (dy1 - dy0)
    _screen_blend_roi(frame_bgr, combined[sy0:sy1, sx0:sx1], dx0, dy0, dx1, dy1, alpha=0.78 * float(intensity))


# ==============================================================================
# 3. HUD TRẠNG THÁI GÓC TRÊN PHẢI & GÓC DƯỚI TRÁI (CÓ CLICK BẬT/TẮT NHANH)
# ==============================================================================
class _HudPillDrawer:
    """Vẽ thanh trạng thái góc trên phải (3 hiệu ứng [ON]/[OFF]) và thanh FPS góc dưới trái."""

    def __init__(self):
        self.hitboxes = []  # list of (key, x0, y0, x1, y1)

    def draw(self, frame_bgr, state, fps_val, charge_snap=None):
        fh, fw = frame_bgr.shape[:2]
        self.hitboxes = []
        snap = charge_snap or {}
        is_max = bool(snap.get("is_max", False))
        charge_label = str(snap.get("label", "") or "")
        charge_pct = int(snap.get("charge_pct", 0) or 0)

        # Thanh góc trên phải: 3 nút bật/tắt nhanh
        rs_tag = "RASENSHURIKEN [MAX]" if (state["rasengan"] and is_max) else f"Cu chi Rasengan [{'ON' if state['rasengan'] else 'OFF'}]"
        items = [
            ("headband", f"Bang tran Konoha [{'ON' if state['headband'] else 'OFF'}]", state["headband"]),
            ("whiskers", f"Vet rau Naruto [{'ON' if state['whiskers'] else 'OFF'}]", state["whiskers"]),
            ("rasengan", rs_tag, state["rasengan"]),
        ]
        font = cv2.FONT_HERSHEY_SIMPLEX
        f_scale = 0.44
        f_thick = 1
        pad_x = 8
        gap = 8

        sizes = [cv2.getTextSize(txt, font, f_scale, f_thick)[0] for _, txt, _ in items]
        total_w = sum(w + pad_x * 2 for w, _ in sizes) + gap * (len(items) - 1) + 16
        bar_h = 30
        bx1 = fw - 12
        bx0 = max(12, bx1 - total_w)
        by0 = 10
        by1 = by0 + bar_h

        overlay = frame_bgr.copy()
        cv2.rectangle(overlay, (bx0, by0), (bx1, by1), (20, 24, 34), -1)
        cv2.addWeighted(overlay, 0.72, frame_bgr, 0.28, 0.0, dst=frame_bgr)
        cv2.rectangle(frame_bgr, (bx0, by0), (bx1, by1), (82, 96, 128), 1, cv2.LINE_AA)

        cur_x = bx0 + 8
        for (key, txt, is_on), (tw, th) in zip(items, sizes):
            ix0 = cur_x
            ix1 = cur_x + tw + pad_x * 2
            iy0 = by0 + 3
            iy1 = by1 - 3
            self.hitboxes.append((key, ix0, iy0, ix1, iy1))
            if key == "rasengan" and is_on and is_max:
                col = (245, 235, 110)
            else:
                col = (145, 245, 165) if is_on else (150, 155, 170)
            cv2.putText(frame_bgr, txt, (ix0 + pad_x, by0 + 20), font, f_scale, col, f_thick, cv2.LINE_AA)
            cur_x = ix1 + gap

        # Thanh trạng thái cử chỉ Rasengan -> Rasenshuriken
        if state["rasengan"] and charge_label:
            r_txt = f"Cu chi: {charge_label}"
            rw, _ = cv2.getTextSize(r_txt, font, 0.48, 1)[0]
            rx0 = max(12, (fw - rw) // 2 - 12)
            rx1 = min(fw - 12, rx0 + rw + 24)
            ry1 = fh - 48
            ry0 = ry1 - 28
            ov2 = frame_bgr.copy()
            cv2.rectangle(ov2, (rx0, ry0), (rx1, ry1), (24, 34, 52), -1)
            cv2.addWeighted(ov2, 0.76, frame_bgr, 0.24, 0.0, dst=frame_bgr)
            border_c = (255, 235, 115) if is_max else (245, 195, 95)
            txt_c = (255, 250, 220) if is_max else (235, 245, 255)
            cv2.rectangle(frame_bgr, (rx0, ry0), (rx1, ry1), border_c, 1, cv2.LINE_AA)
            cv2.putText(frame_bgr, r_txt, (rx0 + 12, ry0 + 19), font, 0.48, txt_c, 1, cv2.LINE_AA)

        # Thanh góc dưới trái: chế độ + tiến độ + FPS
        mode_tag = f"Rasenshuriken (Tich tu: {charge_pct}% | {int(round(fps_val))} FPS)"
        bot_txt = f"Che do: Anime - {mode_tag} | Phim 1/2/3: Bat-Tat | ESC: Thoat"
        bw, _ = cv2.getTextSize(bot_txt, font, 0.44, 1)[0]
        ov3 = frame_bgr.copy()
        cv2.rectangle(ov3, (12, fh - 36), (min(fw - 12, 28 + bw), fh - 10), (18, 22, 32), -1)
        cv2.addWeighted(ov3, 0.72, frame_bgr, 0.28, 0.0, dst=frame_bgr)
        cv2.putText(frame_bgr, bot_txt, (20, fh - 18), font, 0.44, (230, 238, 250), 1, cv2.LINE_AA)

    def hit_test(self, x, y):
        for key, x0, y0, x1, y1 in self.hitboxes:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return key
        return None


# ==============================================================================
# 4. VÒNG LẶP CAMERA AR CHÍNH (CHẠY KHI CÓ MEDIAPIPE + CV2)
# ==============================================================================
def run_anime_naruto_camera_loop(state_file=None, initial_state=None, camera_index=0, mode="naruto"):
    """
    Chạy cửa sổ Camera AR tách biệt hoàn toàn 2 chế độ:
      - mode="naruto" : CHỈ chạy Băng trán Konoha, Vết râu Naruto & Rasengan -> Rasenshuriken (tắt Karasu).
      - mode="itachi" : CHỈ chạy Itachi Karasu Bunshin (kết ấn -> vòng đỏ -> nổ quạ & tàng hình, phím B/K/R; tắt Rasengan).
    """
    if cv2 is None or np is None or not HAS_MEDIAPIPE:
        print("[ANIME-NARUTO-AR] Missing cv2 / numpy / mediapipe.solutions in current interpreter.", flush=True)
        return False

    norm_mode = "itachi" if str(mode or "naruto").strip().lower() == "itachi" else "naruto"
    is_itachi = (norm_mode == "itachi")
    win_title = WINDOW_TITLE_ITACHI if is_itachi else WINDOW_TITLE_NARUTO

    state = {"headband": True, "whiskers": True, "rasengan": True, "karasu": True}
    if isinstance(initial_state, dict):
        for k in state:
            if k in initial_state:
                state[k] = bool(initial_state[k])

    def _sync_state_from_file(last_mtime):
        if not state_file or not os.path.isfile(state_file):
            return last_mtime
        try:
            mt = os.path.getmtime(state_file)
            if mt != last_mtime:
                with open(state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    if data.get("stop"):
                        state["_stop"] = True
                    for k in ("headband", "whiskers", "rasengan", "karasu"):
                        if k in data:
                            state[k] = bool(data[k])
                return mt
        except Exception:
            pass
        return last_mtime

    def _write_state_to_file():
        if not state_file:
            return
        try:
            with open(state_file, "w", encoding="utf-8") as f:
                json.dump({
                    "headband": bool(state["headband"]),
                    "whiskers": bool(state["whiskers"]),
                    "rasengan": bool(state["rasengan"]),
                    "karasu": bool(state["karasu"]),
                }, f)
        except Exception:
            pass

    headband_rgba = None if is_itachi else build_konoha_headband_rgba(460, 120)
    blades_sprite = None if is_itachi else build_rasenshuriken_blades_bgr(512)
    charge_sm = None if is_itachi else RasenganChargeState()
    karasu = (KarasuBunshinEngine() if (is_itachi and KarasuBunshinEngine is not None) else None)
    hud = _HudPillDrawer()

    cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        print("[ANIME-NARUTO-AR] Cannot open webcam.", flush=True)
        return False

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 540)
    cap.set(cv2.CAP_PROP_FPS, 60)

    face_mesh = None
    if not is_itachi:
        face_mesh = mp.solutions.face_mesh.FaceMesh(
            static_image_mode=False,
            max_num_faces=1,
            refine_landmarks=False,
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5,
        )
    hands = mp.solutions.hands.Hands(
        static_image_mode=False,
        max_num_hands=2,
        model_complexity=0,
        min_detection_confidence=0.55,
        min_tracking_confidence=0.5,
    )
    selfie_seg = None
    if is_itachi:
        try:
            selfie_seg = mp.solutions.selfie_segmentation.SelfieSegmentation(model_selection=1)
        except Exception:
            selfie_seg = None

    cv2.namedWindow(win_title, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win_title, 960, 540)

    # Ẩn toàn bộ HUD & khung xương tay mặc định cho cam sạch đẹp (nhấn phím H nếu muốn bật lại HUD debug)
    show_hud = False

    def _on_mouse(event, x, y, _flags, _param):
        if show_hud and (not is_itachi) and event == cv2.EVENT_LBUTTONDOWN:
            hit = hud.hit_test(x, y)
            if hit in ("headband", "whiskers", "rasengan"):
                state[hit] = not state[hit]
                _write_state_to_file()

    cv2.setMouseCallback(win_title, _on_mouse)

    # Trạng thái làm mượt (EMA) cho băng trán và vị trí Rasengan / Rasenshuriken
    smooth_hb = {"cx": None, "cy": None, "w": None, "angle": 0.0}
    last_rasengan_pos = None
    last_rasengan_rad = 64.0
    fps_ema = 30.0
    t_prev = time.perf_counter()
    last_state_mtime = 0.0

    try:
        while True:
            last_state_mtime = _sync_state_from_file(last_state_mtime)
            if state.get("_stop"):
                break

            ok, frame = cap.read()
            if not ok or frame is None:
                time.sleep(0.01)
                continue

            frame = cv2.flip(frame, 1)
            fh, fw = frame.shape[:2]
            now = time.perf_counter()
            dt = max(1e-4, now - t_prev)
            t_prev = now
            fps_ema = fps_ema * 0.85 + (1.0 / dt) * 0.15

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            rgb.flags.writeable = False
            snap = charge_sm.snapshot() if charge_sm is not None else {}

            if is_itachi:
                # ==================== CHẾ ĐỘ ITACHI KARASU BUNSHIN (ĐỘC LẬP) ====================
                if karasu is not None:
                    if karasu.state == "IDLE":
                        h_res = hands.process(rgb)
                        karasu.update_seal_and_maybe_trigger(
                            dt, h_res.multi_hand_landmarks if h_res else None, frame, rgb, selfie_seg=selfie_seg
                        )
                    karasu.process_frame(frame, dt)
            else:
                # ==================== CHẾ ĐỘ NARUTO RASENSHURIKEN (ĐỘC LẬP) ====================
                if face_mesh is not None and (state["headband"] or state["whiskers"]):
                    f_res = face_mesh.process(rgb)
                    if f_res.multi_face_landmarks:
                        lms = f_res.multi_face_landmarks[0].landmark

                        if state["whiskers"]:
                            draw_naruto_whiskers(frame, lms, fw, fh)

                        if state["headband"]:
                            lx, ly = lms[33].x * fw, lms[33].y * fh
                            rx, ry = lms[263].x * fw, lms[263].y * fh
                            roll_deg = math.degrees(math.atan2(ry - ly, rx - lx))

                            tx0, ty0 = lms[234].x * fw, lms[234].y * fh
                            tx1, ty1 = lms[454].x * fw, lms[454].y * fh
                            face_w = math.hypot(tx1 - tx0, ty1 - ty0)

                            fx = (lms[10].x * 0.58 + lms[151].x * 0.42) * fw
                            fy = (lms[10].y * 0.58 + lms[151].y * 0.42) * fh - face_w * 0.04
                            target_w = face_w * 1.24

                            if smooth_hb["cx"] is None:
                                smooth_hb.update({"cx": fx, "cy": fy, "w": target_w, "angle": roll_deg})
                            else:
                                a = 0.42
                                smooth_hb["cx"] += (fx - smooth_hb["cx"]) * a
                                smooth_hb["cy"] += (fy - smooth_hb["cy"]) * a
                                smooth_hb["w"] += (target_w - smooth_hb["w"]) * a
                                smooth_hb["angle"] += (roll_deg - smooth_hb["angle"]) * a

                            _overlay_rgba_rotated(
                                frame,
                                headband_rgba,
                                (smooth_hb["cx"], smooth_hb["cy"]),
                                smooth_hb["w"],
                                smooth_hb["angle"],
                            )

                hand_open = False
                fist_closed = False
                if state["rasengan"]:
                    h_res = hands.process(rgb)
                    if h_res.multi_hand_landmarks:
                        for h_lm in h_res.multi_hand_landmarks:
                            if is_rasengan_hand_open(h_lm):
                                hand_open = True
                                anchor, rad = compute_rasengan_anchor(h_lm, fw, fh)
                                if last_rasengan_pos is None:
                                    last_rasengan_pos = anchor
                                    last_rasengan_rad = rad
                                else:
                                    last_rasengan_pos = (
                                        last_rasengan_pos[0] * 0.55 + anchor[0] * 0.45,
                                        last_rasengan_pos[1] * 0.55 + anchor[1] * 0.45,
                                    )
                                    last_rasengan_rad = last_rasengan_rad * 0.65 + rad * 0.35
                                break
                            elif is_hand_fist(h_lm):
                                fist_closed = True

                snap = charge_sm.update(dt, hand_open=(state["rasengan"] and hand_open), fist_closed=fist_closed)

                if state["rasengan"] and snap["active"] and last_rasengan_pos is not None:
                    if snap["shockwave_t"] >= 0.0:
                        draw_shockwave_ring_3d(
                            frame, last_rasengan_pos, last_rasengan_rad,
                            snap["shockwave_t"], intensity=snap["intensity"], scale_y=0.38,
                        )
                    if snap["blade_scale"] > 0.02:
                        draw_rasenshuriken_blades_3d(
                            frame, blades_sprite, last_rasengan_pos, last_rasengan_rad,
                            snap["blade_scale"], snap["blade_angle_deg"],
                            intensity=snap["intensity"], scale_y=0.38,
                        )
                    core_r = last_rasengan_rad * 0.42 * snap["core_scale"]
                    if snap["blade_scale"] > 0.02:
                        disk_w_cur = last_rasengan_rad * 3.55 * snap["blade_scale"]
                        core_r = max(core_r * 0.65, disk_w_cur * 0.23 * 0.5)
                    draw_rasengan_additive(
                        frame, last_rasengan_pos, core_r,
                        snap["phase"], intensity=snap["intensity"], extra_halo=snap["is_max"],
                    )

            # --- 3) Chỉ vẽ HUD khi người dùng nhấn phím H bật chế độ debug (mặc định show_hud = False) ---
            if show_hud and not is_itachi:
                hud.draw(frame, state, fps_ema, charge_snap=snap)
            cv2.imshow(win_title, frame)

            key = cv2.waitKey(1) & 0xFF
            if key in (27, ord("q"), ord("Q")):
                break
            elif key in (ord("h"), ord("H")):
                show_hud = not show_hud
            elif is_itachi and karasu is not None:
                if key in (ord("b"), ord("B")):
                    karasu.trigger_bg_capture()
                elif key in (ord("k"), ord("K")):
                    karasu.trigger_instant_vanish(frame, rgb_frame=rgb, selfie_seg=selfie_seg)
                elif key in (ord("r"), ord("R")):
                    karasu.trigger_reset()
            elif not is_itachi:
                if key == ord("1"):
                    state["headband"] = not state["headband"]
                    _write_state_to_file()
                elif key == ord("2"):
                    state["whiskers"] = not state["whiskers"]
                    _write_state_to_file()
                elif key == ord("3"):
                    state["rasengan"] = not state["rasengan"]
                    _write_state_to_file()

            # Kiểm tra người dùng bấm nút X đóng cửa sổ OpenCV
            if cv2.getWindowProperty(win_title, cv2.WND_PROP_VISIBLE) < 1:
                break
    finally:
        try:
            cap.release()
        except Exception:
            pass
        if face_mesh is not None:
            try:
                face_mesh.close()
            except Exception:
                pass
        try:
            hands.close()
        except Exception:
            pass
        if selfie_seg is not None:
            try:
                selfie_seg.close()
            except Exception:
                pass
        try:
            cv2.destroyAllWindows()
        except Exception:
            pass
    return True


# ==============================================================================
# 5. CONTROLLER TÍCH HỢP VỚI CON MÈO (IN-PROCESS HOẶC SUBPROCESS .venv_concho)
# ==============================================================================
class AnimeNarutoARManager:
    """
    Quản lý vòng đời chế độ `🌀 Anime: Naruto Rasengan` cho Con Mèo:
      - Nếu interpreter hiện tại có `mediapipe.solutions` -> chạy luồng nền trực tiếp.
      - Nếu interpreter hiện tại chưa có `mediapipe` (vd Python 3.14) -> tự động tìm
        `namle/.venv_concho/Scripts/pythonw.exe` (giống GestureProcessManager) để chạy mượt.
      - Giải phóng webcam & RAM sạch sẽ khi tắt hoặc chuyển sang chế độ cơ bản.
    """

    def __init__(self, pet_app=None):
        self.pet = pet_app
        self._lock = threading.Lock()
        self._proc = None
        self._thread = None
        self.active_mode = None  # None | "naruto" | "itachi"
        self._state_file = self._resolve_state_file()
        self.features = {"headband": True, "whiskers": True, "rasengan": True}

    @staticmethod
    def _resolve_state_file():
        import tempfile
        return os.path.join(tempfile.gettempdir(), "meo_anime_naruto_state.json")

    @staticmethod
    def _resolve_mediapipe_python():
        """Tìm Python có mediapipe (`namle/.venv_concho/Scripts/pythonw.exe` / `python.exe`)."""
        if getattr(sys, "frozen", False):
            anchor = Path(sys.executable).resolve().parent
        else:
            anchor = Path(__file__).resolve().parent
        cand_roots = [anchor, anchor.parent, anchor.parent.parent, anchor.parent.parent.parent]
        for root in cand_roots:
            for rel in (
                Path("namle") / ".venv_concho" / "Scripts" / "pythonw.exe",
                Path("namle") / ".venv_concho" / "Scripts" / "python.exe",
                Path(".venv_concho") / "Scripts" / "pythonw.exe",
                Path(".venv_concho") / "Scripts" / "python.exe",
            ):
                p = root / rel
                if p.is_file():
                    return str(p.resolve())
        return sys.executable

    def _write_state(self, stop=False):
        try:
            payload = dict(self.features)
            if stop:
                payload["stop"] = True
            with open(self._state_file, "w", encoding="utf-8") as f:
                json.dump(payload, f)
        except Exception:
            pass

    def _sync_features_from_disk(self):
        try:
            if os.path.isfile(self._state_file):
                with open(self._state_file, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    for k in ("headband", "whiskers", "rasengan", "karasu"):
                        if k in d:
                            self.features[k] = bool(d[k])
        except Exception:
            pass

    def is_running(self, mode=None):
        with self._lock:
            alive = False
            if self._proc is not None:
                if self._proc.poll() is None:
                    alive = True
                else:
                    self._proc = None
            if not alive and self._thread is not None and self._thread.is_alive():
                alive = True
            elif not alive:
                self._thread = None
            if not alive:
                self.active_mode = None
                return False
            if mode is not None:
                return self.active_mode == str(mode).strip().lower()
            return True

    def toggle_feature(self, key):
        if key not in self.features:
            return False
        self._sync_features_from_disk()
        self.features[key] = not self.features[key]
        self._write_state(stop=False)
        return self.features[key]

    def start(self, mode="naruto"):
        norm_mode = "itachi" if str(mode or "naruto").strip().lower() == "itachi" else "naruto"
        if self.is_running(mode=norm_mode):
            return True
        if self.is_running():
            self.stop()
        self._write_state(stop=False)
        with self._lock:
            self.active_mode = norm_mode
            if HAS_MEDIAPIPE and cv2 is not None and np is not None:
                def _run_inproc():
                    try:
                        run_anime_naruto_camera_loop(
                            state_file=self._state_file,
                            initial_state=dict(self.features),
                            mode=norm_mode,
                        )
                    finally:
                        with self._lock:
                            if self.active_mode == norm_mode:
                                self.active_mode = None
                        if self.pet is not None and hasattr(self.pet, "_post_ui") and hasattr(self.pet, "_refresh_camera_menu_labels"):
                            try:
                                self.pet._post_ui(self.pet._refresh_camera_menu_labels)
                            except Exception:
                                pass
                self._thread = threading.Thread(target=_run_inproc, daemon=True, name=f"AnimeAR_{norm_mode}")
                self._thread.start()
                return True

            # Chạy bằng interpreter .venv_concho có sẵn mediapipe.solutions
            py_exe = self._resolve_mediapipe_python()
            script_path = os.path.abspath(__file__)
            creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
            try:
                self._proc = subprocess.Popen(
                    [py_exe, script_path, "--state-file", self._state_file, "--mode", norm_mode],
                    cwd=os.path.dirname(script_path),
                    creationflags=creationflags,
                )
            except Exception as exc:
                print(f"[ANIME-NARUTO-AR] Failed to launch subprocess: {exc}", flush=True)
                self._proc = None
                self.active_mode = None
                return False

            proc_ref = self._proc
            def _watch():
                try:
                    proc_ref.wait()
                except Exception:
                    pass
                with self._lock:
                    if self._proc is proc_ref:
                        self._proc = None
                        self.active_mode = None
                if self.pet is not None and hasattr(self.pet, "_post_ui") and hasattr(self.pet, "_refresh_camera_menu_labels"):
                    try:
                        self.pet._post_ui(self.pet._refresh_camera_menu_labels)
                    except Exception:
                        pass
            threading.Thread(target=_watch, daemon=True, name="AnimeARWatcher").start()
            return True

    def stop(self):
        self._write_state(stop=True)
        with self._lock:
            proc = self._proc
            self._proc = None
            self.active_mode = None
        if proc is not None:
            try:
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
        return True

    def toggle(self, mode="naruto"):
        norm_mode = "itachi" if str(mode or "naruto").strip().lower() == "itachi" else "naruto"
        if self.is_running(mode=norm_mode):
            self.stop()
            return False
        return self.start(mode=norm_mode)


def _main_cli():
    state_file = None
    mode = "naruto"
    args = sys.argv[1:]
    if "--state-file" in args:
        i = args.index("--state-file")
        if i + 1 < len(args):
            state_file = args[i + 1]
    if "--mode" in args:
        i = args.index("--mode")
        if i + 1 < len(args):
            mode = args[i + 1]
    run_anime_naruto_camera_loop(state_file=state_file, mode=mode)


if __name__ == "__main__":
    _main_cli()
