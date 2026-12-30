"""Standalone Quiz Helper module (Blooket & Wayground) for Con Mèo Assist.

- Independent module under modules/quiz/quiz_helper.py (no cross-module globals).
- Triggered by global hotkey Alt+A (works even when cat is hidden via Ctrl+Alt+H).
- Captures the active browser window (falls back to work area / full screen).
- Calls google-genai free-tier model with thinking_level='minimal' (~1s latency).
- Displays a non-intrusive rounded pill (WS_EX_NOACTIVATE, takefocus=0) auto-hiding after 3.5s.
"""

from __future__ import annotations

import ctypes
import io
import os
import re
import sys
import threading
import time
import tkinter as tk

if sys.platform == "win32":
    from ctypes import wintypes
else:
    wintypes = None

try:
    from PIL import Image, ImageGrab
except Exception:  # pragma: no cover
    Image = None
    ImageGrab = None

try:
    from google import genai
    from google.genai import types
    HAS_GENAI = True
except Exception:  # pragma: no cover
    genai = None
    types = None
    HAS_GENAI = False


QUIZ_MODES = ("off", "blooket", "wayground")

QUIZ_PROMPTS = {
    "blooket": (
        "Nhìn ảnh câu hỏi Blooket này. Chỉ trả về đúng 1 dòng theo mẫu: "
        "[Vị trí ô: Trên-Trái / Trên-Phải / Dưới-Trái / Dưới-Phải] ([Màu ô]) — [Từ khóa đáp án đúng]. "
        "Không giải thích thêm."
    ),
    "wayground": (
        "Nhìn ảnh câu hỏi Wayground này. Chỉ trả về đúng 1 dòng theo mẫu: "
        "[Ô số 1/2/3/4 từ trái sang hoặc trên xuống] ([Màu]) — [Từ khóa đáp án đúng] "
        "(nếu là câu chọn nhiều đáp án thì liệt kê các ô đúng cách nhau bởi dấu +). "
        "Không giải thích thêm."
    ),
}

# Win32 constants for non-activating overlay & window rect
_GWL_EXSTYLE = -20
_WS_EX_NOACTIVATE = 0x08000000
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_TOPMOST = 0x00000008
_SW_SHOWNOACTIVATE = 4
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_HWND_TOPMOST = -1
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_SPI_GETWORKAREA = 48

# Pill visual styling (per spec)
_PILL_BG = "#161822"
_PILL_BORDER = "#7C5CFF"
_PILL_FG = "#F8FAFC"
_PILL_CHROMA = "#ff00ff"
_PILL_AUTO_HIDE_MS = 3500


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


def _get_work_area_rect():
    """Return (left, top, right, bottom) of the primary monitor work area (excluding taskbar)."""
    if os.name == "nt":
        try:
            rect = _RECT()
            if ctypes.windll.user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
                if rect.right > rect.left and rect.bottom > rect.top:
                    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        except Exception:
            pass
    return None


def _get_active_window_rect(exclude_hwnds=None):
    """Return (left, top, right, bottom) of the active foreground window (prioritizing browser),
    or None if no valid large window is focused."""
    if os.name != "nt":
        return None
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        if exclude_hwnds and int(hwnd) in exclude_hwnds:
            return None

        rect = _RECT()
        got_rect = False
        try:
            dwmapi = ctypes.windll.dwmapi
            hr = dwmapi.DwmGetWindowAttribute(
                wintypes.HWND(hwnd),
                wintypes.DWORD(_DWMWA_EXTENDED_FRAME_BOUNDS),
                ctypes.byref(rect),
                ctypes.sizeof(rect),
            )
            got_rect = (hr == 0)
        except Exception:
            got_rect = False

        if not got_rect:
            got_rect = bool(user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)))

        if not got_rect:
            return None

        w = rect.right - rect.left
        h = rect.bottom - rect.top
        # Skip tiny popups, taskbar, or minimized windows
        if w < 320 or h < 220:
            return None

        # Clamp within work area to exclude taskbar overlap
        work = _get_work_area_rect()
        left, top, right, bottom = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
        if work is not None:
            wl, wt, wr, wb = work
            c_left = max(left, wl)
            c_top = max(top, wt)
            c_right = min(right, wr)
            c_bottom = min(bottom, wb)
            if (c_right - c_left) >= 300 and (c_bottom - c_top) >= 200:
                return (c_left, c_top, c_right, c_bottom)
        return (max(0, left), max(0, top), right, bottom)
    except Exception:
        return None


def capture_quiz_screenshot(exclude_hwnds=None):
    """Capture active browser window (or work area fallback) as compact JPEG bytes in RAM."""
    if ImageGrab is None:
        raise RuntimeError("Thiếu PIL.ImageGrab để chụp màn hình")

    bbox = _get_active_window_rect(exclude_hwnds=exclude_hwnds)
    if bbox is None:
        bbox = _get_work_area_rect()

    img = None
    if bbox is not None:
        try:
            img = ImageGrab.grab(bbox=bbox, all_screens=True)
        except Exception:
            img = None
    if img is None:
        img = ImageGrab.grab()

    if img.mode != "RGB":
        img = img.convert("RGB")
    if img.width > 1440 or img.height > 900:
        img.thumbnail((1440, 900), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=82)
    return buf.getvalue()


def _sanitize_short_answer(raw_text):
    """Ensure answer is a single clean line without markdown or verbose filler."""
    if not raw_text:
        return ""
    s = str(raw_text).replace("\r\n", "\n").replace("\r", "\n").strip()
    # Keep first non-empty line
    lines = [ln.strip() for ln in s.split("\n") if ln.strip()]
    line = lines[0] if lines else ""
    line = line.replace("**", "").replace("`", "").strip()
    line = re.sub(r"^\s*[-*•]\s+", "", line)
    line = re.sub(r"\s{2,}", " ", line).strip()
    return line


def _apply_noactivate_win32(toplevel):
    """Apply WS_EX_NOACTIVATE + WS_EX_TOOLWINDOW + WS_EX_TOPMOST so the pill never steals focus."""
    if os.name != "nt":
        return
    try:
        toplevel.update_idletasks()
        hwnd = toplevel.winfo_id()
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        # For Tk Toplevel on Windows, parent handle of winfo_id() is the real top-level HWND
        parent_hwnd = user32.GetParent(wintypes.HWND(hwnd))
        target_hwnd = parent_hwnd if parent_hwnd else hwnd
        style = user32.GetWindowLongW(wintypes.HWND(target_hwnd), _GWL_EXSTYLE)
        new_style = style | _WS_EX_NOACTIVATE | _WS_EX_TOOLWINDOW | _WS_EX_TOPMOST
        user32.SetWindowLongW(wintypes.HWND(target_hwnd), _GWL_EXSTYLE, new_style)
        user32.SetWindowPos(
            wintypes.HWND(target_hwnd),
            wintypes.HWND(_HWND_TOPMOST),
            0, 0, 0, 0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
        )
    except Exception:
        pass


def _show_noactivate_win32(toplevel):
    """Reveal Tk Toplevel without activating or stealing keyboard/mouse focus."""
    if os.name == "nt":
        try:
            toplevel.update_idletasks()
            hwnd = toplevel.winfo_id()
            user32 = ctypes.windll.user32
            parent_hwnd = user32.GetParent(wintypes.HWND(hwnd))
            target_hwnd = parent_hwnd if parent_hwnd else hwnd
            user32.ShowWindow(wintypes.HWND(target_hwnd), _SW_SHOWNOACTIVATE)
            user32.SetWindowPos(
                wintypes.HWND(target_hwnd),
                wintypes.HWND(_HWND_TOPMOST),
                0, 0, 0, 0,
                _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
            )
            return
        except Exception:
            pass
    try:
        toplevel.deiconify()
    except Exception:
        pass


class QuizAnswerPill:
    """Minimalist non-intrusive rounded pill overlay (#161822, #7C5CFF border, #F8FAFC 13px bold)."""

    def __init__(self, root):
        self.root = root
        self.win = None
        self.canvas = None
        self._hide_after_id = None

    def _ensure_window(self):
        if self.win is not None:
            try:
                if self.win.winfo_exists():
                    return True
            except Exception:
                self.win = None

        try:
            win = tk.Toplevel(self.root, takefocus=0)
            win.withdraw()
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            bg_key = "systemTransparent" if sys.platform == "darwin" else _PILL_CHROMA
            win.configure(bg=bg_key, takefocus=0)
            try:
                if sys.platform == "darwin":
                    win.wm_attributes("-transparent", True)
                else:
                    win.attributes("-transparentcolor", _PILL_CHROMA)
            except Exception:
                pass
            cv = tk.Canvas(
                win,
                bg=bg_key,
                highlightthickness=0,
                bd=0,
                takefocus=0,
            )
            cv.pack(fill=tk.BOTH, expand=True)
            self.win = win
            self.canvas = cv
            _apply_noactivate_win32(win)
            return True
        except Exception:
            self.win = None
            self.canvas = None
            return False

    def _draw_rounded_rect(self, cv, x1, y1, x2, y2, r, **kwargs):
        pts = [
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
        ]
        return cv.create_polygon(pts, smooth=True, splinesteps=24, **kwargs)

    def show(self, text, duration_ms=_PILL_AUTO_HIDE_MS):
        """Show pill with text without stealing focus. Resets auto-hide timer."""
        if not self._ensure_window():
            return
        self.cancel_hide_timer()

        msg = str(text or "").strip()
        if not msg:
            self.hide()
            return

        cv = self.canvas
        cv.delete("all")

        # 13px bold font (in Tk, negative font size specifies pixels directly!)
        font_spec = ("Segoe UI", -13, "bold")
        tmp_id = cv.create_text(0, 0, text=msg, font=font_spec, anchor="nw")
        bbox = cv.bbox(tmp_id) or (0, 0, 120, 18)
        cv.delete(tmp_id)

        text_w = max(40, bbox[2] - bbox[0])
        text_h = max(18, bbox[3] - bbox[1])

        pad_x = 18
        pad_y = 10
        pill_w = min(max(140, text_w + pad_x * 2), 680)
        pill_h = max(38, text_h + pad_y * 2)
        radius = min(16, pill_h // 2)

        cv.configure(width=pill_w, height=pill_h)
        self._draw_rounded_rect(
            cv,
            1, 1, pill_w - 2, pill_h - 2,
            radius,
            fill=_PILL_BG,
            outline=_PILL_BORDER,
            width=1.5,
        )
        cv.create_text(
            pill_w // 2,
            pill_h // 2,
            text=msg,
            fill=_PILL_FG,
            font=font_spec,
            anchor="center",
            width=pill_w - pad_x * 2 + 4,
        )

        # Position cleanly at bottom-center above taskbar (works even when cat is hidden)
        work = _get_work_area_rect()
        if work is not None:
            wl, wt, wr, wb = work
            x = wl + ((wr - wl) - pill_w) // 2
            y = wb - pill_h - 18
        else:
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            x = (sw - pill_w) // 2
            y = sh - pill_h - 62

        self.win.geometry(f"{pill_w}x{pill_h}+{int(x)}+{int(y)}")
        _apply_noactivate_win32(self.win)
        _show_noactivate_win32(self.win)

        if duration_ms and duration_ms > 0:
            try:
                self._hide_after_id = self.root.after(int(duration_ms), self.hide)
            except Exception:
                self._hide_after_id = None

    def cancel_hide_timer(self):
        if self._hide_after_id is not None:
            try:
                self.root.after_cancel(self._hide_after_id)
            except Exception:
                pass
            self._hide_after_id = None

    def hide(self):
        self.cancel_hide_timer()
        if self.win is not None:
            try:
                if self.win.winfo_exists():
                    self.win.withdraw()
            except Exception:
                pass

    def close(self):
        self.cancel_hide_timer()
        if self.win is not None:
            try:
                if self.win.winfo_exists():
                    self.win.destroy()
            except Exception:
                pass
            self.win = None
            self.canvas = None


class QuizHelperManager:
    """Manages Quiz Helper mode state (off / blooket / wayground), Alt+A fast AI solve, and non-focus pill."""

    def __init__(
        self,
        pet_app,
        api_key_provider,
        model_candidates_provider=None,
        primary_model="gemini-3.5-flash-lite",
        initial_mode="off",
        on_mode_changed=None,
    ):
        self.pet = pet_app
        self._api_key_provider = api_key_provider
        self._model_candidates_provider = model_candidates_provider
        self.primary_model = str(primary_model or "gemini-3.5-flash-lite")
        self.mode = initial_mode if initial_mode in QUIZ_MODES else "off"
        self._on_mode_changed = on_mode_changed
        self.pill = QuizAnswerPill(pet_app.root)
        self._req_seq = 0
        self._lock = threading.Lock()

    def get_mode(self):
        return self.mode

    def set_mode(self, new_mode, save=True):
        m = str(new_mode or "off").strip().lower()
        if m not in QUIZ_MODES:
            m = "off"
        self.mode = m
        if m == "off":
            self.pill.hide()
        if save and callable(self._on_mode_changed):
            try:
                self._on_mode_changed(m)
            except Exception:
                pass
        return self.mode

    def is_enabled(self):
        return self.mode in ("blooket", "wayground")

    def _post_ui(self, fn):
        try:
            self.pet.root.after(0, fn)
        except Exception:
            if hasattr(self.pet, "ai_ui_queue"):
                try:
                    self.pet.ai_ui_queue.put(fn)
                except Exception:
                    pass

    def _call_minimal_vision(self, img_jpeg, prompt_text):
        """Call google-genai free-tier model with thinking_level='minimal' for ~1s quiz answer."""
        if not (HAS_GENAI and genai is not None and types is not None):
            raise RuntimeError("Thiếu thư viện google-genai")

        keys = list(self._api_key_provider() or [])
        if not keys:
            raise RuntimeError("Chưa cấu hình GEMINI_API_KEY")

        models = []
        if self.primary_model:
            models.append(self.primary_model)
        if callable(self._model_candidates_provider):
            try:
                for m in self._model_candidates_provider() or []:
                    if m and m not in models:
                        models.append(m)
            except Exception:
                pass
        for fallback_m in ("gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-4-hydrogen"):
            if fallback_m not in models:
                models.append(fallback_m)

        img_part = types.Part.from_bytes(data=img_jpeg, mime_type="image/jpeg")
        contents = [img_part, prompt_text]
        last_err = None

        for api_k in keys:
            client = genai.Client(api_key=api_k)
            for m_name in models:
                for lvl in ("minimal", "low", None):
                    try:
                        cfg_kwargs = {
                            "max_output_tokens": 96,
                            "temperature": 0.0,
                        }
                        if hasattr(types, "HttpOptions"):
                            cfg_kwargs["http_options"] = types.HttpOptions(timeout=15000)
                        if lvl is not None and hasattr(types, "ThinkingConfig"):
                            cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=lvl)
                        cfg = types.GenerateContentConfig(**cfg_kwargs)
                        resp = client.models.generate_content(
                            model=m_name,
                            contents=contents,
                            config=cfg,
                        )
                        txt = (getattr(resp, "text", None) or "").strip()
                        if txt:
                            return txt, m_name, (lvl or "default")
                        break
                    except Exception as e_call:
                        last_err = e_call
                        low = str(e_call).lower()
                        if lvl is not None and (("400" in low) or ("invalid_argument" in low) or ("thinking" in low)):
                            continue
                        break

        raise RuntimeError(str(last_err or "Không nhận được phản hồi từ Gemini API"))

    def trigger_quick_answer(self):
        """Triggered by global hotkey Alt+A. Does nothing if mode is 'off'."""
        if not self.is_enabled():
            return False

        active_mode = self.mode
        prompt_text = QUIZ_PROMPTS.get(active_mode)
        if not prompt_text:
            return False

        with self._lock:
            self._req_seq += 1
            my_seq = self._req_seq

        # Cancel any previous auto-hide timer and show non-focus loading pill immediately
        self.pill.show("⚡ Đang quét...", duration_ms=15000)

        exclude_hwnds = set()
        if os.name == "nt":
            try:
                user32 = ctypes.windll.user32
                for w in (self.pet.root, self.pill.win):
                    if w is not None and w.winfo_exists():
                        wid = w.winfo_id()
                        exclude_hwnds.add(int(wid))
                        ph = user32.GetParent(wintypes.HWND(wid))
                        if ph:
                            exclude_hwnds.add(int(ph))
            except Exception:
                pass

        def _worker():
            t0 = time.perf_counter()
            try:
                img_jpeg = capture_quiz_screenshot(exclude_hwnds=exclude_hwnds)
                raw_ans, used_model, used_lvl = self._call_minimal_vision(img_jpeg, prompt_text)
                short_ans = _sanitize_short_answer(raw_ans) or "Không đọc được câu hỏi"
                ms = int(round((time.perf_counter() - t0) * 1000))
                print(
                    f"[QUIZ-HELPER] mode={active_mode} | model={used_model} ({used_lvl}) | "
                    f"{ms}ms | ans={short_ans}",
                    flush=True,
                )
                result_text = short_ans
            except Exception as e_q:
                print(f"[QUIZ-HELPER] Error ({active_mode}): {e_q}", flush=True)
                result_text = "⚠️ Lỗi quét Quiz"

            def _show_result():
                if my_seq != self._req_seq:
                    return
                if not self.is_enabled():
                    self.pill.hide()
                    return
                self.pill.show(result_text, duration_ms=_PILL_AUTO_HIDE_MS)

            self._post_ui(_show_result)

        threading.Thread(target=_worker, daemon=True, name=f"QuizHelper-{my_seq}").start()
        return True

    def close(self):
        self.pill.close()
