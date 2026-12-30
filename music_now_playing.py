import sys
# -*- coding: utf-8 -*-
"""
================================================================================
🎧 STANDALONE NOW PLAYING WIDGET — Thẻ Nhạc Động Độc Lập Cho Mục "🎵 Âm Nhạc"
  - Kích thước 352 x 96 px, bo góc kính tối (#071126) + viền phát sáng Cyan–Tím
    (#00F5D4 -> #C77DFF) thở mượt theo nhịp nhạc, KHÔNG phụ thuộc bất kỳ Theme nào.
  - Ảnh bìa bo tròn 10px (64 x 64 px) từ Windows Media Session (SMTC).
  - Tên bài hát cuộn ngang mượt (smooth pixel marquee) không cắt cụt.
  - Cụm 7 cột sóng nhạc mini nhảy mượt theo âm thanh hệ thống thật (WASAPI Loopback).
  - 3 nút điều khiển nhạc ⏮ ⏯ ⏭ rõ ràng, dễ bấm.
  - Kéo thả tự do bằng chuột trái & tự lưu tọa độ vào `now_playing_pos.json`.
================================================================================
"""

import asyncio
import ctypes
import io
import json
import math
import os
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
from PIL import Image, ImageDraw, ImageTk


TRANSPARENT_KEY = "#010203"

VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_KEYUP = 0x0002

# Bảng màu cố định duy nhất cho thẻ Now Playing (không phụ thuộc hệ thống Theme)
MUSIC_CARD_PALETTE = {
    "bg_top": (7, 17, 38),          # #071126
    "bg_bot": (13, 24, 52),         # #0D1834
    "border": (0, 245, 212),        # #00F5D4 (Cyan neon)
    "border2": (199, 125, 255),     # #C77DFF (Tím neon)
    "accent_hex": "#38F9D7",
    "sub_hex": "#94A3B8",
    "alpha": 0.90,
}


def _rgb_to_hex(rgb):
    r, g, b = rgb
    return f"#{max(0, min(255, int(r))):02X}{max(0, min(255, int(g))):02X}{max(0, min(255, int(b))):02X}"


def _blend_rgb(c0, c1, t):
    t = max(0.0, min(1.0, float(t)))
    inv = 1.0 - t
    return (
        int(round(c0[0] * inv + c1[0] * t)),
        int(round(c0[1] * inv + c1[1] * t)),
        int(round(c0[2] * inv + c1[2] * t)),
    )


def _send_media_key(vk_code):
    """Gửi trực tiếp phím media Windows (Prev / Play-Pause / Next) qua keybd_event."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(int(vk_code), 0, 0, 0)
        time.sleep(0.015)
        user32.keybd_event(int(vk_code), 0, KEYEVENTF_KEYUP, 0)
        return True
    except Exception as exc:
        print(f"[NOW-PLAYING] Media key error (vk={hex(vk_code)}): {exc}", flush=True)
        return False


def _atomic_write_json(path, payload):
    try:
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        tmp_path = f"{path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
        return True
    except Exception as exc:
        print(f"[NOW-PLAYING] Failed to save {path}: {exc}", flush=True)
        return False


def _render_card_bg_pil(width, height, radius, pulse=0.0):
    """Render 1 khung nền kính bo tròn sắc nét với viền gradient Cyan -> Tím và hiệu ứng pulse nhẹ."""
    w, h, r = int(width), int(height), int(radius)
    pulse = max(0.0, min(1.0, float(pulse)))

    bg_top = MUSIC_CARD_PALETTE["bg_top"]
    bg_bot = MUSIC_CARD_PALETTE["bg_bot"]
    c_b1 = _blend_rgb(MUSIC_CARD_PALETTE["border"], (255, 255, 255), 0.22 * pulse)
    c_b2 = _blend_rgb(MUSIC_CARD_PALETTE["border2"], (255, 255, 255), 0.22 * pulse)

    im = Image.new("RGB", (w, h), (1, 2, 3))
    grad = Image.new("RGB", (w, h), bg_top)
    gdr = ImageDraw.Draw(grad)
    for yy in range(h):
        u = yy / float(max(1, h - 1))
        col = _blend_rgb(bg_top, bg_bot, u)
        gdr.line((0, yy, w, yy), fill=col)

    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((1, 1, w - 2, h - 2), radius=r, fill=255)
    im.paste(grad, (0, 0), mask)

    # Viền gradient Cyan -> Tím sắc nét + glow nhẹ theo pulse
    border_img = Image.new("RGB", (w, h), (1, 2, 3))
    bdr = ImageDraw.Draw(border_img)
    for xx in range(w):
        u = xx / float(max(1, w - 1))
        col = _blend_rgb(c_b1, c_b2, u)
        bdr.line((xx, 0, xx, h), fill=col)

    ring_mask = Image.new("L", (w, h), 0)
    rmd = ImageDraw.Draw(ring_mask)
    bw = 3 if pulse > 0.55 else 2
    rmd.rounded_rectangle((1, 1, w - 2, h - 2), radius=r, outline=255, width=bw)
    im.paste(border_img, (0, 0), ring_mask)

    # Đường phản chiếu kính mảnh phía trên
    dr = ImageDraw.Draw(im)
    hi_c = _blend_rgb(bg_top, c_b1, 0.28 + 0.22 * pulse)
    dr.line((r + 2, 3, w - r - 2, 3), fill=hi_c, width=1)
    return im


class StandaloneNowPlayingWidget:
    """
    Thẻ Now Playing độc lập (352 x 96 px) cho mục duy nhất '🎵 Âm Nhạc':
      - Ảnh bìa bo tròn 10px (64x64) từ SMTC
      - Marquee cuộn tên bài mượt
      - 7 cột sóng nhạc mini nhảy theo `pet.audio_bus` / `pet.music_visualizer`
      - 3 nút điều khiển ⏮ ⏯ ⏭ + kéo thả & lưu vị trí riêng vào `now_playing_pos.json`
    """

    WIDTH = 352
    HEIGHT = 96
    RADIUS = 18
    NUM_MINI_BARS = 7
    NUM_PULSE_FRAMES = 8
    FPS_MS = 40  # ~25 FPS nhẹ nhàng

    def __init__(self, pet_app, data_dir=None):
        self.pet = pet_app
        self.root = pet_app.root
        default_dir = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        self.data_dir = data_dir or default_dir
        self.pos_path = os.path.join(self.data_dir, "now_playing_pos.json")

        self.win = None
        self.canvas = None
        self._visible = False
        self._tick_job = None
        self._last_tick_mono = 0.0
        self._phase = 0.0

        self._dragging = False
        self._drag_off_x = 0
        self._drag_off_y = 0
        self._saved_x = None
        self._saved_y = None
        self._load_pos()

        self._bg_item = None
        self._frame_photos = []
        self._cur_frame_idx = -1

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._poll_thread = None

        self._track_title = "Ready to Play"
        self._track_artist = "Nhấn ⏯ để phát nhạc"
        self._is_playing = False
        self._thumb_bytes = None
        self._thumb_sig = None
        self._rendered_thumb_sig = None
        self._thumb_photo = None

        self._title_font = None
        self._marquee_canvas = None
        self._marquee_text_id = None
        self._marquee_text = ""
        self._marquee_width = 0.0
        self._marquee_offset = 0.0
        self._marquee_pause_t = 0.0
        self._marquee_loop_len = 0.0
        self._marquee_bg_hex = _rgb_to_hex(_blend_rgb(MUSIC_CARD_PALETTE["bg_top"], MUSIC_CARD_PALETTE["bg_bot"], 0.26))

        self._mini_bar_vals = [0.10] * self.NUM_MINI_BARS
        self._mini_bar_items = []
        self._thumb_item = None
        self._artist_item = None
        self._btn_prev = None
        self._btn_play = None
        self._btn_next = None
        self._ctx_menu = None

    def _load_pos(self):
        try:
            if os.path.isfile(self.pos_path):
                with open(self.pos_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and "x" in data and "y" in data:
                    self._saved_x = int(data["x"])
                    self._saved_y = int(data["y"])
        except Exception:
            pass

    def _save_pos(self, x, y):
        self._saved_x = int(x)
        self._saved_y = int(y)
        _atomic_write_json(self.pos_path, {"x": self._saved_x, "y": self._saved_y})

    def _get_initial_pos(self):
        sw = max(640, int(self.root.winfo_screenwidth()))
        sh = max(480, int(self.root.winfo_screenheight()))
        if self._saved_x is not None and self._saved_y is not None:
            x = max(8, min(sw - self.WIDTH - 8, int(self._saved_x)))
            y = max(8, min(sh - self.HEIGHT - 8, int(self._saved_y)))
            return x, y
        return min(184, max(12, sw - self.WIDTH - 12)), max(12, sh - 148)

    @staticmethod
    def _make_rounded_thumb(raw_bytes, size, accent_rgb):
        im = None
        if raw_bytes:
            try:
                src = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
                sw_i, sh_i = src.size
                side = min(sw_i, sh_i)
                x0 = (sw_i - side) // 2
                y0 = (sh_i - side) // 2
                src = src.crop((x0, y0, x0 + side, y0 + side))
                resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
                im = src.resize((size, size), resample)
            except Exception:
                im = None

        if im is None:
            im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            bg_c = _blend_rgb((24, 28, 46), accent_rgb, 0.28)
            d.rounded_rectangle((0, 0, size - 1, size - 1), radius=10, fill=(bg_c[0], bg_c[1], bg_c[2], 240))
            hi = _blend_rgb(accent_rgb, (255, 255, 255), 0.42)
            sc = size / 48.0
            d.ellipse((11 * sc, 29 * sc, 23 * sc, 39 * sc), fill=(hi[0], hi[1], hi[2], 255))
            d.ellipse((28 * sc, 25 * sc, 40 * sc, 35 * sc), fill=(hi[0], hi[1], hi[2], 255))
            d.rectangle((21 * sc, 13 * sc, 24 * sc, 34 * sc), fill=(hi[0], hi[1], hi[2], 255))
            d.rectangle((38 * sc, 10 * sc, 41 * sc, 30 * sc), fill=(hi[0], hi[1], hi[2], 255))
            d.polygon(
                [(21 * sc, 13 * sc), (41 * sc, 10 * sc), (41 * sc, 15 * sc), (21 * sc, 18 * sc)],
                fill=(hi[0], hi[1], hi[2], 255),
            )
            return im

        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=10, fill=255)
        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.paste(im, (0, 0), mask)
        return out

    @staticmethod
    async def _query_smtc_once():
        GSMTC = None
        DataReader = None
        try:
            from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as _G
            GSMTC = _G
            try:
                from winrt.windows.storage.streams import DataReader as _DR
                DataReader = _DR
            except Exception:
                DataReader = None
        except Exception:
            try:
                from winsdk.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as _G
                GSMTC = _G
                try:
                    from winsdk.windows.storage.streams import DataReader as _DR
                    DataReader = _DR
                except Exception:
                    DataReader = None
            except Exception:
                return None

        mgr = await GSMTC.request_async()
        sess = mgr.get_current_session()
        if sess is None:
            return {"title": "", "artist": "", "playing": False, "thumb": None}

        props = await sess.try_get_media_properties_async()
        pb = sess.get_playback_info()
        title = str(getattr(props, "title", "") or "").strip()
        artist = str(getattr(props, "artist", "") or "").strip()
        if not artist:
            app_id = str(getattr(sess, "source_app_user_model_id", "") or "").strip()
            if app_id:
                artist = app_id.split("!")[-1].replace(".exe", "").replace(".", " ").strip()[:28]
        status_val = int(getattr(pb, "playback_status", 0) or 0)
        playing = (status_val == 4)

        thumb_bytes = None
        thumb_ref = getattr(props, "thumbnail", None)
        if thumb_ref is not None and DataReader is not None:
            try:
                stream = await thumb_ref.open_read_async()
                size = int(getattr(stream, "size", 0) or 0)
                if 0 < size <= 2_500_000:
                    reader = DataReader(stream.get_input_stream_at(0))
                    await reader.load_async(size)
                    buf = bytearray(size)
                    reader.read_bytes(buf)
                    thumb_bytes = bytes(buf)
            except Exception:
                thumb_bytes = None

        return {"title": title, "artist": artist, "playing": playing, "thumb": thumb_bytes}

    def _smtc_poll_loop(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            while not self._stop_event.is_set():
                info = None
                try:
                    info = loop.run_until_complete(self._query_smtc_once())
                except Exception:
                    info = None

                bus = getattr(self.pet, "audio_bus", None)
                vis = getattr(self.pet, "music_visualizer", None)
                audio_live = False
                dev_name = ""
                if bus is not None and getattr(bus, "active", False):
                    _, _, _, _, audio_live = bus.read_snapshot()
                    dev_name = getattr(bus, "device_name", "") or ""
                if not audio_live and vis is not None and getattr(vis, "active", False):
                    audio_live = not getattr(vis, "_is_silent", True)
                    dev_name = getattr(vis, "device_name", "") or dev_name

                if info and info.get("title"):
                    title = info["title"]
                    artist = info["artist"] or "Windows Media"
                    playing = bool(info["playing"]) or audio_live
                    tb = info["thumb"]
                    sig = (title, artist, len(tb) if tb else 0)
                elif audio_live:
                    title = "System Audio Active"
                    artist = dev_name or "WASAPI Loopback"
                    playing = True
                    tb = None
                    sig = ("__AUDIO_ACTIVE__", artist, 0)
                else:
                    title = "Ready to Play"
                    artist = "Nhấn ⏯ để phát nhạc"
                    playing = False
                    tb = None
                    sig = ("__IDLE__", "", 0)

                with self._lock:
                    self._track_title = title
                    self._track_artist = artist
                    self._is_playing = playing
                    if sig != self._thumb_sig:
                        self._thumb_sig = sig
                        self._thumb_bytes = tb

                self._stop_event.wait(1.1)
        finally:
            try:
                loop.close()
            except Exception:
                pass

    def _ensure_poll_thread(self):
        if self._poll_thread is not None and self._poll_thread.is_alive():
            return
        self._stop_event.clear()
        t = threading.Thread(target=self._smtc_poll_loop, daemon=True, name="MeoStandaloneNowPlayingSMTC")
        self._poll_thread = t
        t.start()

    @staticmethod
    def _ellipsize(text, max_chars):
        s = str(text or "").strip()
        return s if len(s) <= max_chars else (s[: max_chars - 1].rstrip() + "…")

    def _read_audio_state(self):
        bus = getattr(self.pet, "audio_bus", None)
        if bus is not None and hasattr(bus, "read_snapshot"):
            bands, bass, _, _, live = bus.read_snapshot()
            if live:
                return bands, bass, True
        vis = getattr(self.pet, "music_visualizer", None)
        if vis is not None and getattr(vis, "active", False):
            try:
                with vis._lock:
                    bands = list(vis._bands)
                    bass = float(vis._bass_pulse)
                    silent = bool(getattr(vis, "_is_silent", False))
                if not silent and (max(bands) if bands else 0.0) >= 0.008:
                    return bands, bass, True
            except Exception:
                pass
        return [], 0.0, False

    def _start_drag(self, event):
        if self.win is None:
            return
        self._dragging = True
        self._drag_off_x = event.x_root - self.win.winfo_x()
        self._drag_off_y = event.y_root - self.win.winfo_y()

    def _on_drag(self, event):
        if not self._dragging or self.win is None:
            return
        sw = max(640, int(self.root.winfo_screenwidth()))
        sh = max(480, int(self.root.winfo_screenheight()))
        nx = max(4, min(sw - self.WIDTH - 4, event.x_root - self._drag_off_x))
        ny = max(4, min(sh - self.HEIGHT - 4, event.y_root - self._drag_off_y))
        self.win.geometry(f"{self.WIDTH}x{self.HEIGHT}+{nx}+{ny}")

    def _end_drag(self, _event=None):
        if not self._dragging or self.win is None:
            return
        self._dragging = False
        self._save_pos(self.win.winfo_x(), self.win.winfo_y())

    def _on_canvas_press(self, event):
        if event.y >= 56 and 92 <= event.x <= 222:
            return
        self._start_drag(event)

    def _on_media_btn(self, vk_code):
        _send_media_key(vk_code)
        if vk_code == VK_MEDIA_PLAY_PAUSE:
            with self._lock:
                self._is_playing = not self._is_playing

    def _open_context_menu(self, event):
        if self._ctx_menu is not None:
            try:
                self._ctx_menu.tk_popup(event.x_root, event.y_root)
            finally:
                try:
                    self._ctx_menu.grab_release()
                except Exception:
                    pass

    def _compute_mini_bars(self, bands, bass_pulse, audio_live, is_playing, now_m):
        if audio_live and bands:
            n_b = len(bands)
            indices = (2, 6, 12, 4, 16, 24, 34)
            out = []
            for idx in indices:
                v = bands[min(n_b - 1, idx)]
                out.append(max(0.08, min(1.0, v * 1.15)))
            return out, bass_pulse, True

        if is_playing:
            out = []
            for i in range(self.NUM_MINI_BARS):
                env = 0.45 + 0.55 * math.sin((i + 1) / float(self.NUM_MINI_BARS + 1) * math.pi)
                w = 0.5 + 0.5 * math.sin(now_m * (3.6 + 0.55 * i) + i * 1.1)
                out.append(max(0.10, min(0.85, (0.22 + 0.58 * w) * env)))
            bass = 0.35 + 0.25 * (0.5 + 0.5 * math.sin(now_m * 3.8))
            return out, bass, True

        return [0.0] * self.NUM_MINI_BARS, 0.0, False

    def _update_marquee_title(self, title, dt):
        if self._marquee_canvas is None or self._marquee_text_id is None or self._title_font is None:
            return
        view_w = 168.0
        clean = str(title or "Ready to Play").strip()
        if clean != self._marquee_text:
            self._marquee_text = clean
            self._marquee_width = float(self._title_font.measure(clean))
            self._marquee_offset = 0.0
            self._marquee_pause_t = 1.2
            if self._marquee_width > view_w - 4.0:
                sep = "    •    "
                self._marquee_loop_len = float(self._title_font.measure(clean + sep))
                self._marquee_canvas.itemconfigure(self._marquee_text_id, text=clean + sep + clean)
            else:
                self._marquee_loop_len = 0.0
                self._marquee_canvas.itemconfigure(self._marquee_text_id, text=clean)
            self._marquee_canvas.coords(self._marquee_text_id, 0, 11)
            return

        if self._marquee_loop_len <= 0.0:
            return
        if self._marquee_pause_t > 0.0:
            self._marquee_pause_t = max(0.0, self._marquee_pause_t - dt)
            return
        self._marquee_offset += 32.0 * dt
        if self._marquee_offset >= self._marquee_loop_len:
            self._marquee_offset = 0.0
            self._marquee_pause_t = 1.2
        self._marquee_canvas.coords(self._marquee_text_id, -self._marquee_offset, 11)

    def _tick(self):
        self._tick_job = None
        if not self.is_visible() or self.canvas is None:
            return
        try:
            now_m = time.monotonic()
            dt = max(0.01, min(0.08, now_m - self._last_tick_mono)) if self._last_tick_mono > 0 else 0.04
            self._last_tick_mono = now_m

            with self._lock:
                title = self._track_title
                artist = self._track_artist
                playing = self._is_playing
                tb = self._thumb_bytes
                tsig = self._thumb_sig

            self._update_marquee_title(title, dt)
            self.canvas.itemconfigure(self._artist_item, text=self._ellipsize(artist, 25))
            self.canvas.itemconfigure(self._btn_play, text="⏸" if playing else "▶")

            accent_rgb = MUSIC_CARD_PALETTE["border"]
            full_sig = (tsig, accent_rgb if tb is None else None)
            if full_sig != self._rendered_thumb_sig or self._thumb_photo is None:
                self._rendered_thumb_sig = full_sig
                thumb_im = self._make_rounded_thumb(tb, 64, accent_rgb)
                self._thumb_photo = ImageTk.PhotoImage(thumb_im)
                self.canvas.itemconfigure(self._thumb_item, image=self._thumb_photo)

            bands, bass_pulse, audio_live = self._read_audio_state()
            targets, eff_bass, is_active = self._compute_mini_bars(bands, bass_pulse, audio_live, playing, now_m)

            cy = self.HEIGHT // 2
            bar_x0 = 276
            bar_step = 9
            for i in range(self.NUM_MINI_BARS):
                tv = targets[i] if is_active else 0.08
                alpha = 0.55 if tv > self._mini_bar_vals[i] else 0.22
                nv = self._mini_bar_vals[i] + (tv - self._mini_bar_vals[i]) * alpha
                self._mini_bar_vals[i] = nv
                half_h = max(3.0, min(25.0, 3.0 + nv * 22.0))
                bx = bar_x0 + i * bar_step
                self.canvas.coords(self._mini_bar_items[i], bx, cy - half_h, bx, cy + half_h)

            if self._frame_photos:
                n = len(self._frame_photos)
                if is_active:
                    self._phase = (self._phase + dt * 0.45) % 1.0
                    breath = 0.5 + 0.5 * math.sin(self._phase * math.tau)
                    p = max(0.0, min(1.0, 0.25 * breath + 0.75 * eff_bass))
                    idx = int(round(p * (n - 1)))
                else:
                    idx = 0
                if idx != self._cur_frame_idx:
                    self._cur_frame_idx = idx
                    self.canvas.itemconfigure(self._bg_item, image=self._frame_photos[idx])
        except Exception as exc:
            print(f"[NOW-PLAYING] Tick error: {exc}", flush=True)

        if self.is_visible():
            try:
                self._tick_job = self.root.after(self.FPS_MS, self._tick)
            except Exception:
                self._tick_job = None

    def is_visible(self):
        return bool(self._visible and self.win is not None and self.win.winfo_exists())

    @property
    def active(self):
        return self.is_visible()

    def show(self):
        if self.is_visible():
            try:
                self.win.deiconify()
                self.win.lift()
            except Exception:
                pass
            return True

        bus = getattr(self.pet, "audio_bus", None)
        if bus is not None and hasattr(bus, "acquire"):
            bus.acquire("now_playing_widget")

        x, y = self._get_initial_pos()
        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.configure(bg=TRANSPARENT_KEY)
        try:
            w.attributes("-topmost", True)
        except tk.TclError:
            pass
        try:
            w.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        try:
            if sys.platform == "darwin":
                w.wm_attributes("-transparent", True)
            else:
                w.attributes("-transparentcolor", TRANSPARENT_KEY)
        except tk.TclError:
            pass
        try:
            w.attributes("-alpha", MUSIC_CARD_PALETTE["alpha"])
        except tk.TclError:
            pass
        w.geometry(f"{self.WIDTH}x{self.HEIGHT}+{x}+{y}")

        bg_key = "systemTransparent" if sys.platform == "darwin" else TRANSPARENT_KEY
        cv = tk.Canvas(w, width=self.WIDTH, height=self.HEIGHT, bg=bg_key, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)

        self._frame_photos = [
            ImageTk.PhotoImage(_render_card_bg_pil(self.WIDTH, self.HEIGHT, self.RADIUS, i / float(max(1, self.NUM_PULSE_FRAMES - 1))))
            for i in range(self.NUM_PULSE_FRAMES)
        ]
        self._cur_frame_idx = 0
        self._bg_item = cv.create_image(0, 0, anchor="nw", image=self._frame_photos[0])

        self._title_font = tkfont.Font(family="Segoe UI", size=10, weight="bold")
        self._thumb_item = cv.create_image(16, 16, anchor="nw")

        mcv = tk.Canvas(w, width=168, height=22, bg=self._marquee_bg_hex, highlightthickness=0, bd=0)
        cv.create_window(92, 15, anchor="nw", width=168, height=22, window=mcv)
        self._marquee_canvas = mcv
        self._marquee_text_id = mcv.create_text(0, 11, text="Ready to Play", anchor="w", fill="#F8FAFC", font=self._title_font)
        mcv.bind("<ButtonPress-1>", self._start_drag)
        mcv.bind("<B1-Motion>", self._on_drag)
        mcv.bind("<ButtonRelease-1>", self._end_drag)
        mcv.bind("<Button-3>", self._open_context_menu)
        if sys.platform == "darwin":
            mcv.bind("<Button-2>", self._open_context_menu)
            mcv.bind("<Control-Button-1>", self._open_context_menu)

        self._artist_item = cv.create_text(
            92, 41, text="Nhấn ⏯ để phát nhạc", anchor="nw", fill=MUSIC_CARD_PALETTE["sub_hex"], font=("Segoe UI", 9)
        )

        btn_y = 73
        self._btn_prev = cv.create_text(112, btn_y, text="⏮", fill="#E2E8F0", font=("Segoe UI Symbol", 13, "bold"), tags="np_prev")
        self._btn_play = cv.create_text(156, btn_y, text="⏯", fill=MUSIC_CARD_PALETTE["accent_hex"], font=("Segoe UI Symbol", 14, "bold"), tags="np_play")
        self._btn_next = cv.create_text(200, btn_y, text="⏭", fill="#E2E8F0", font=("Segoe UI Symbol", 13, "bold"), tags="np_next")

        for tag, vk in (("np_prev", VK_MEDIA_PREV_TRACK), ("np_play", VK_MEDIA_PLAY_PAUSE), ("np_next", VK_MEDIA_NEXT_TRACK)):
            cv.tag_bind(tag, "<Button-1>", lambda _e, _vk=vk: self._on_media_btn(_vk))
            cv.tag_bind(tag, "<Enter>", lambda _e: cv.configure(cursor="hand2"))
            cv.tag_bind(tag, "<Leave>", lambda _e: cv.configure(cursor=""))

        self._mini_bar_items = []
        bar_x0 = 276
        bar_step = 9
        cy = self.HEIGHT // 2
        for i in range(self.NUM_MINI_BARS):
            bx = bar_x0 + i * bar_step
            t = i / float(max(1, self.NUM_MINI_BARS - 1))
            col = _rgb_to_hex(_blend_rgb(MUSIC_CARD_PALETTE["border"], MUSIC_CARD_PALETTE["border2"], t))
            item_id = cv.create_line(bx, cy - 3, bx, cy + 3, width=5, capstyle=tk.ROUND, fill=col)
            self._mini_bar_items.append(item_id)

        cv.bind("<ButtonPress-1>", self._on_canvas_press)
        cv.bind("<B1-Motion>", self._on_drag)
        cv.bind("<ButtonRelease-1>", self._end_drag)
        cv.bind("<Button-3>", self._open_context_menu)
        if sys.platform == "darwin":
            cv.bind("<Button-2>", self._open_context_menu)
            cv.bind("<Control-Button-1>", self._open_context_menu)

        self._ctx_menu = tk.Menu(
            w, tearoff=0, bg="#161829", fg="#F8FAFC", activebackground="#4C1D95", activeforeground="#FFFFFF", font=("Segoe UI", 9)
        )
        self._ctx_menu.add_command(label="⏮ Bài trước", command=lambda: self._on_media_btn(VK_MEDIA_PREV_TRACK))
        self._ctx_menu.add_command(label="⏯ Phát / Dừng", command=lambda: self._on_media_btn(VK_MEDIA_PLAY_PAUSE))
        self._ctx_menu.add_command(label="⏭ Bài sau", command=lambda: self._on_media_btn(VK_MEDIA_NEXT_TRACK))
        self._ctx_menu.add_separator()
        self._ctx_menu.add_command(label="🙈 Ẩn Thẻ Now Playing", command=self.hide)

        self.win = w
        self.canvas = cv
        self._visible = True
        self._rendered_thumb_sig = None
        self._marquee_text = ""
        self._last_tick_mono = time.monotonic()
        self._ensure_poll_thread()
        self._tick()
        return True

    def hide(self):
        self._visible = False
        if self._tick_job is not None:
            try:
                self.root.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None
        bus = getattr(self.pet, "audio_bus", None)
        if bus is not None and hasattr(bus, "release"):
            bus.release("now_playing_widget")
        if self.win is not None:
            try:
                self._save_pos(self.win.winfo_x(), self.win.winfo_y())
            except Exception:
                pass
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None
            self.canvas = None
            self._marquee_canvas = None
            self._marquee_text_id = None
            self._frame_photos = []
            self._bg_item = None
            self._cur_frame_idx = -1
            self._ctx_menu = None
        if hasattr(self.pet, "_refresh_music_menu_labels"):
            try:
                self.pet._refresh_music_menu_labels()
            except Exception:
                pass

    def toggle(self):
        if self.is_visible():
            self.hide()
            return False
        return self.show()

    def destroy(self):
        self._stop_event.set()
        self.hide()
        t = self._poll_thread
        self._poll_thread = None
        if t is not None and t.is_alive():
            try:
                t.join(timeout=1.0)
            except Exception:
                pass
