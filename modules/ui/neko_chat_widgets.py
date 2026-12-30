# -*- coding: utf-8 -*-
"""
================================================================================
🎀 NEKO CHAT CUSTOM UI WIDGETS (modules/ui/neko_chat_widgets.py)
  1. NekoCustomScrollbar:
       - Thanh trượt dọc tùy chỉnh bo tròn capsule (6px–8px) kèm 2 nút mũi tên gọn 2 đầu.
       - Hỗ trợ đầy đủ click mũi tên, click track, kéo thả mượt (<Button-1>/<B1-Motion>)
         cho cả chuột lẫn touchpad / màn hình cảm ứng.
       - Tùy biến màu cho Khung Chat (track #1b1e2c, thumb #f472b6, hover #fb7185)
         và Thẻ Note ngắn (track #f4ebd0, thumb #f472b6, hover #fca5a5).
  2. NekoPinnedNoteCard:
       - Thẻ Note màu kem (#FFF9E6) đặt trên cùng khung Neko Chat.
       - Tiêu đề "📌 Ghi chú (Giới hạn: 5 dòng)" + nhãn đếm dòng "(X/5 dòng)" góc phải.
       - Khóa cứng tối đa 5 dòng (chặn phím Enter ở dòng 5, hiện thông báo
         "Đã đạt giới hạn 5 dòng", tự cắt gọn nếu paste vượt 5 dòng).
       - Thanh trượt ngắn (~72px) tích hợp gọn bên trong thẻ Note, tự lưu nội dung.
================================================================================
"""

import os
import tkinter as tk


def enforce_five_line_limit(text, max_lines=5):
    """Chuẩn hóa xuống dòng và giới hạn tối đa `max_lines` (mặc định 5 dòng)."""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    exceeded = len(lines) > max_lines
    if exceeded:
        lines = lines[:max_lines]
    return "\n".join(lines), len(lines), exceeded


def count_note_lines(text):
    """Đếm số dòng hiện tại trong Note (1..5; trả về 0 nếu hoàn toàn trống)."""
    clean = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not clean.strip():
        return 0
    return len(clean.split("\n"))


class NekoCustomScrollbar(tk.Canvas):
    """
    Thanh trượt dọc bo tròn capsule kèm 2 nút mũi tên nhỏ gọn ở 2 đầu.
    Tương thích chuẩn `yscrollcommand=sb.set` của Tkinter Canvas / Text.
    """

    def __init__(
        self,
        parent,
        target_widget,
        width=12,
        height=None,
        bg_outer="#1E2233",
        track_color="#1b1e2c",
        thumb_color="#f472b6",
        thumb_hover="#fb7185",
        arrow_color="#f472b6",
        thumb_thickness=7,
        arrow_zone=14,
        **kwargs,
    ):
        cfg = {
            "width": width,
            "bg": bg_outer,
            "bd": 0,
            "highlightthickness": 0,
            "cursor": "hand2",
        }
        if height is not None:
            cfg["height"] = height
        cfg.update(kwargs)
        super().__init__(parent, **cfg)

        self.target = target_widget
        self.track_color = track_color
        self.thumb_color = thumb_color
        self.thumb_hover = thumb_hover
        self.arrow_color = arrow_color
        self.thumb_thickness = max(4, int(thumb_thickness))
        self.arrow_zone = max(10, int(arrow_zone))

        self._first = 0.0
        self._last = 1.0
        self._hovered = False
        self._dragging = False
        self._drag_offset_y = 0.0
        self._thumb_y0 = 0.0
        self._thumb_y1 = 0.0

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<MouseWheel>", self._on_wheel)

    def set(self, first, last):
        try:
            self._first = max(0.0, min(1.0, float(first)))
            self._last = max(self._first, min(1.0, float(last)))
        except Exception:
            self._first, self._last = 0.0, 1.0
        self._redraw()

    def _track_bounds(self):
        h = max(36, self.winfo_height() or int(self.cget("height") or 80))
        top = self.arrow_zone + 2
        bot = max(top + 16, h - self.arrow_zone - 2)
        return h, top, bot

    def _redraw(self):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        self.delete("all")
        w = max(8, self.winfo_width() or int(self.cget("width") or 12))
        h, top, bot = self._track_bounds()
        cx = w / 2.0

        # Track bo tròn mềm
        r_trk = max(3, min(w // 2 - 1, 5))
        self.create_line(cx, 3, cx, h - 3, fill=self.track_color, width=max(6, w - 2), capstyle=tk.ROUND)

        # Nút mũi tên gọn 2 đầu (^ và v)
        arr_c = self.thumb_hover if self._hovered else self.arrow_color
        ay_top = max(5, self.arrow_zone // 2)
        self.create_line(cx - 2.5, ay_top + 2, cx, ay_top - 1.5, cx + 2.5, ay_top + 2,
                         fill=arr_c, width=1.4, capstyle=tk.ROUND, joinstyle=tk.ROUND)
        ay_bot = min(h - 5, h - self.arrow_zone // 2)
        self.create_line(cx - 2.5, ay_bot - 2, cx, ay_bot + 1.5, cx + 2.5, ay_bot - 2,
                         fill=arr_c, width=1.4, capstyle=tk.ROUND, joinstyle=tk.ROUND)

        # Thanh trượt capsule (Thumb)
        track_len = max(12.0, float(bot - top))
        frac_span = max(0.18, min(1.0, self._last - self._first))
        thumb_len = max(18.0, min(track_len, frac_span * track_len))
        avail = max(0.0, track_len - thumb_len)
        denom = max(1e-6, 1.0 - (self._last - self._first))
        ratio = 0.0 if (self._last - self._first) >= 0.999 else min(1.0, max(0.0, self._first / denom))

        y0 = top + ratio * avail
        y1 = min(bot, y0 + thumb_len)
        self._thumb_y0 = y0
        self._thumb_y1 = y1

        col = self.thumb_hover if (self._hovered or self._dragging) else self.thumb_color
        self.create_line(cx, y0 + 3, cx, max(y0 + 5, y1 - 3), fill=col, width=self.thumb_thickness, capstyle=tk.ROUND)

        # Điểm gờ/chấm vân siêu mini ở giữa nút trượt để dễ nhìn & kéo bằng touchpad
        if (y1 - y0) >= 28:
            mid_y = (y0 + y1) * 0.5
            grip_c = "#FFE4F1" if (self._hovered or self._dragging) else "#BE185D"
            for dy in (-3.0, 0.0, 3.0):
                self.create_oval(cx - 1.2, mid_y + dy - 1.0, cx + 1.2, mid_y + dy + 1.0, fill=grip_c, outline="")

    def _on_enter(self, _e=None):
        self._hovered = True
        self._redraw()

    def _on_leave(self, _e=None):
        self._hovered = False
        self._redraw()

    def _scroll_units(self, units):
        if self.target is not None:
            try:
                self.target.yview_scroll(int(units), "units")
            except Exception:
                pass

    def _moveto_from_thumb_top(self, new_y0):
        _, top, bot = self._track_bounds()
        thumb_len = max(18.0, self._thumb_y1 - self._thumb_y0)
        avail = max(1.0, (bot - top) - thumb_len)
        ratio = max(0.0, min(1.0, (new_y0 - top) / avail))
        max_first = max(0.0, 1.0 - (self._last - self._first))
        if self.target is not None:
            try:
                self.target.yview_moveto(ratio * max_first)
            except Exception:
                pass

    def _on_press(self, e):
        h, top, bot = self._track_bounds()
        if e.y <= self.arrow_zone:
            self._scroll_units(-2)
            return
        if e.y >= h - self.arrow_zone:
            self._scroll_units(2)
            return
        if self._thumb_y0 <= e.y <= self._thumb_y1:
            self._dragging = True
            self._drag_offset_y = e.y - self._thumb_y0
        else:
            # Click trên track -> nhảy mượt về vị trí click và cho phép kéo tiếp
            thumb_len = max(18.0, self._thumb_y1 - self._thumb_y0)
            self._dragging = True
            self._drag_offset_y = thumb_len * 0.5
            self._moveto_from_thumb_top(e.y - self._drag_offset_y)
        self._redraw()

    def _on_drag(self, e):
        if not self._dragging:
            return
        self._moveto_from_thumb_top(e.y - self._drag_offset_y)

    def _on_release(self, _e=None):
        self._dragging = False
        self._redraw()

    def _on_wheel(self, e):
        step = -1 if e.delta > 0 else 1
        self._scroll_units(step * 2)
        return "break"


class NekoPinnedNoteCard(tk.Frame):
    """
    Thẻ Note giấy kem (#FFF9E6) gắn trên cùng khung Neko Chat:
      - Giới hạn cứng 5 dòng (chặn phím Enter ở dòng 5 + hiện thông báo 'Đã đạt giới hạn 5 dòng').
      - Nhãn đếm dòng '(X/5 dòng)' ở góc trên phải.
      - Thanh trượt ngắn (~72px) track #f4ebd0, thumb hồng pastel #f472b6 / #fca5a5 nằm gọn trong thẻ.
    """

    MAX_LINES = 5
    BG_CREAM = "#FFF9E6"
    BORDER_CREAM = "#E6D9B8"
    TRACK_CREAM = "#f4ebd0"
    TEXT_INK = "#1F2430"

    def __init__(self, parent, save_path=None, bg_outer="#1E2233", **kwargs):
        super().__init__(parent, bg=bg_outer, bd=0, highlightthickness=0, **kwargs)
        self.save_path = save_path
        self._toast_after = None

        # Khung thẻ màu kem viền mềm
        self.card = tk.Frame(
            self,
            bg=self.BG_CREAM,
            bd=0,
            highlightthickness=1,
            highlightbackground=self.BORDER_CREAM,
            highlightcolor="#f472b6",
        )
        self.card.pack(fill=tk.X, padx=(4, 6), pady=(2, 6))

        # Thanh tiêu đề trên cùng: "📌 Ghi chú (Giới hạn: 5 dòng)" + nhãn "(0/5 dòng)"
        hdr = tk.Frame(self.card, bg=self.BG_CREAM)
        hdr.pack(fill=tk.X, padx=8, pady=(5, 2))
        tk.Label(
            hdr,
            text="📌 Ghi chú (Giới hạn: 5 dòng)",
            font=("Segoe UI", 9, "bold"),
            bg=self.BG_CREAM,
            fg="#3B2F2F",
            anchor="w",
        ).pack(side=tk.LEFT)

        self.counter_lbl = tk.Label(
            hdr,
            text="(0/5 dòng)",
            font=("Segoe UI", 8, "bold"),
            bg=self.TRACK_CREAM,
            fg="#6B5B45",
            padx=6,
            pady=1,
        )
        self.counter_lbl.pack(side=tk.RIGHT)

        # Đường kẻ mảnh ngăn tiêu đề & nội dung note
        tk.Frame(self.card, bg="#EFE3C2", height=1).pack(fill=tk.X, padx=8, pady=(1, 3))

        # Vùng nội dung Note (cao gọn ~72px) + Thanh trượt ngắn riêng bên phải
        body = tk.Frame(self.card, bg=self.BG_CREAM, height=74)
        body.pack(fill=tk.X, padx=(8, 5), pady=(0, 5))
        body.pack_propagate(False)

        self.note_text = tk.Text(
            body,
            height=4,
            wrap=tk.WORD,
            font=("Segoe UI", 9),
            bg=self.BG_CREAM,
            fg=self.TEXT_INK,
            insertbackground="#f472b6",
            selectbackground="#FBCFE8",
            selectforeground="#1F2430",
            bd=0,
            highlightthickness=0,
            relief="flat",
            spacing1=1,
            spacing2=2,
            undo=True,
        )
        self.note_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 4))

        self.note_sb = NekoCustomScrollbar(
            body,
            target_widget=self.note_text,
            width=12,
            height=70,
            bg_outer=self.BG_CREAM,
            track_color=self.TRACK_CREAM,
            thumb_color="#f472b6",
            thumb_hover="#fca5a5",
            arrow_color="#f472b6",
            thumb_thickness=6,
            arrow_zone=12,
        )
        self.note_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.note_text.configure(yscrollcommand=self.note_sb.set)

        # Dòng thông báo giới hạn 5 dòng (ẩn mặc định, chỉ hiện khi chặn dòng 6)
        self.toast_lbl = tk.Label(
            self.card,
            text="",
            font=("Segoe UI", 8, "italic"),
            bg=self.BG_CREAM,
            fg="#E11D48",
            anchor="e",
            padx=8,
        )

        # Ràng buộc khóa cứng 5 dòng & cuộn mượt bằng chuột/touchpad
        self.note_text.bind("<Return>", self._on_return)
        self.note_text.bind("<KP_Enter>", self._on_return)
        self.note_text.bind("<KeyRelease>", self._on_content_changed)
        self.note_text.bind("<<Paste>>", lambda _e: self.after(10, self._enforce_and_save))
        self.note_text.bind("<MouseWheel>", self._on_note_wheel)

        self._load_saved_note()

    def _show_limit_toast(self, msg="Đã đạt giới hạn 5 dòng"):
        try:
            if self._toast_after is not None:
                self.after_cancel(self._toast_after)
                self._toast_after = None
            self.toast_lbl.config(text=msg)
            if not self.toast_lbl.winfo_ismapped():
                self.toast_lbl.pack(fill=tk.X, pady=(0, 3))
            self._toast_after = self.after(1800, self._hide_limit_toast)
        except Exception:
            pass

    def _hide_limit_toast(self):
        self._toast_after = None
        try:
            if self.toast_lbl.winfo_exists():
                self.toast_lbl.pack_forget()
        except Exception:
            pass

    def _on_return(self, _e=None):
        raw = self.note_text.get("1.0", "end-1c")
        if len(raw.split("\n")) >= self.MAX_LINES:
            self._show_limit_toast("Đã đạt giới hạn 5 dòng")
            return "break"
        return None

    def _on_content_changed(self, _e=None):
        self._enforce_and_save()

    def _enforce_and_save(self):
        raw = self.note_text.get("1.0", "end-1c")
        clamped, _, exceeded = enforce_five_line_limit(raw, self.MAX_LINES)
        if exceeded:
            cur_idx = self.note_text.index(tk.INSERT)
            self.note_text.delete("1.0", tk.END)
            self.note_text.insert("1.0", clamped)
            try:
                self.note_text.mark_set(tk.INSERT, cur_idx)
            except Exception:
                pass
            self._show_limit_toast("Đã đạt giới hạn 5 dòng")
        n_lines = count_note_lines(clamped)
        self.counter_lbl.config(
            text=f"({n_lines}/{self.MAX_LINES} dòng)",
            fg="#E11D48" if n_lines >= self.MAX_LINES else "#6B5B45",
        )
        self._save_note(clamped)

    def _on_note_wheel(self, e):
        step = -1 if e.delta > 0 else 1
        self.note_text.yview_scroll(step, "units")
        return "break"

    def _load_saved_note(self):
        if not self.save_path or not os.path.isfile(self.save_path):
            return
        try:
            txt = open(self.save_path, "r", encoding="utf-8").read()
            clamped, _, _ = enforce_five_line_limit(txt, self.MAX_LINES)
            if clamped:
                self.note_text.insert("1.0", clamped)
            n_lines = count_note_lines(clamped)
            self.counter_lbl.config(
                text=f"({n_lines}/{self.MAX_LINES} dòng)",
                fg="#E11D48" if n_lines >= self.MAX_LINES else "#6B5B45",
            )
        except Exception:
            pass

    def _save_note(self, text):
        if not self.save_path:
            return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.save_path)), exist_ok=True)
            with open(self.save_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except Exception:
            pass

    def get_text(self):
        return self.note_text.get("1.0", "end-1c")

    def set_text(self, text):
        clamped, _, exceeded = enforce_five_line_limit(text, self.MAX_LINES)
        self.note_text.delete("1.0", tk.END)
        self.note_text.insert("1.0", clamped)
        if exceeded:
            self._show_limit_toast("Đã đạt giới hạn 5 dòng")
        self._enforce_and_save()
