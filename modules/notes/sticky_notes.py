# -*- coding: utf-8 -*-
"""
================================================================================
📝 DESKTOP STICKY NOTES — Module Ghi Chú Nổi Độc Lập Cho Con Mèo
  - Kích thước chuẩn: 240 x 210 px, bo góc mượt 12px, nền #161822 (~94% opacity),
    viền 1px #7C5CFF (sáng thành #9D84FF khi hover / đang gõ).
  - Thanh tiêu đề 30px kéo thả: chấm tròn 6px #7C5CFF + giờ tạo (#8E95B3) bên trái,
    nút × tối giản (#A0A6C0 -> hover #EF4444) bên phải.
  - Vùng nhập đa dòng hòa nền thẻ (#ECEFF4, Segoe UI 13px, word wrap, hỗ trợ tiếng Việt).
  - Sinh note nằm cạnh nhau (Side-by-Side Spawn):
      x_new = x_last + 240 + 14, giữ nguyên y_last; tràn màn hình tự xuống hàng mới.
  - Khóa xóa an toàn: chặn Esc, Alt+F4 (WM_CLOSE), click ngoài; CHỈ nút × mới xóa
    cửa sổ và xóa dữ liệu khỏi `data/sticky_notes.json`.
  - Tự lưu real-time nội dung + tọa độ vào `data/sticky_notes.json` và tự khôi phục
    toàn bộ note khi khởi động lại Con Mèo.
================================================================================
"""

from datetime import datetime
import json
import os
import sys
import tkinter as tk
import uuid
from PIL import Image, ImageDraw, ImageTk


TRANSPARENT_KEY = "#010203"

CARD_W = 240
CARD_H = 210
CARD_RADIUS = 12
CARD_GAP = 14
HEADER_H = 30
CARD_ALPHA = 0.94

COLOR_BG = "#161822"
COLOR_BG_RGB = (22, 24, 34)
COLOR_BORDER_IDLE = (124, 92, 255)      # #7C5CFF
COLOR_BORDER_ACTIVE = (157, 132, 255)   # #9D84FF
COLOR_DIVIDER = (43, 47, 66)            # Đường kẻ mảnh 1px dưới thanh tiêu đề
COLOR_DOT_HEX = "#7C5CFF"
COLOR_TIME_HEX = "#8E95B3"
COLOR_CLOSE_IDLE = "#A0A6C0"
COLOR_CLOSE_HOVER = "#EF4444"
COLOR_TEXT_FG = "#ECEFF4"


def _atomic_write_json(path, payload):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _render_card_bg_pil(width, height, radius, border_rgb):
    """Render nền thẻ bo góc 12px sắc nét (2x supersampling) với viền mảnh 1px và đường phân cách header 30px."""
    w, h, r = int(width), int(height), int(radius)
    s = 2
    im2 = Image.new("RGB", (w * s, h * s), (1, 2, 3))
    dr = ImageDraw.Draw(im2)
    # Nền thẻ bo góc #161822 + viền mảnh 1px (2px ở 2x scale)
    dr.rounded_rectangle(
        (1, 1, w * s - 2, h * s - 2),
        radius=r * s,
        fill=COLOR_BG_RGB,
        outline=border_rgb,
        width=s,
    )
    # Đường phân cách thanh tiêu đề 30px mảnh tinh tế
    div_y = HEADER_H * s
    dr.line((s * 2, div_y, w * s - s * 2 - 1, div_y), fill=COLOR_DIVIDER, width=s)
    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
    return im2.resize((w, h), resample)


# ==============================================================================
# 1. BACKEND — LƯU TRỮ `data/sticky_notes.json` & TÍNH TOÁN SIDE-BY-SIDE SPAWN
# ==============================================================================
class StickyNotesStore:
    """Tách biệt hoàn toàn logic lưu trữ JSON và tính toán tọa độ khỏi UI."""

    def __init__(self, data_path):
        self.data_path = os.path.abspath(data_path)

    def load_all(self):
        if not os.path.isfile(self.data_path):
            return []
        try:
            with open(self.data_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            notes = raw.get("notes", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            out = []
            for it in notes:
                if not isinstance(it, dict):
                    continue
                nid = str(it.get("id") or uuid.uuid4().hex[:10])
                out.append({
                    "id": nid,
                    "x": int(it.get("x", 120)),
                    "y": int(it.get("y", 120)),
                    "created_time": str(it.get("created_time") or datetime.now().strftime("%H:%M")),
                    "text": str(it.get("text") or ""),
                })
            return out
        except Exception as exc:
            print(f"[STICKY-NOTES] Failed to load {self.data_path}: {exc}", flush=True)
            return []

    def save_all(self, notes_list):
        payload = {"notes": list(notes_list)}
        try:
            _atomic_write_json(self.data_path, payload)
            return True
        except Exception as exc:
            print(f"[STICKY-NOTES] Failed to save {self.data_path}: {exc}", flush=True)
            return False

    @staticmethod
    def compute_next_spawn_pos(existing_notes, screen_w, screen_h, anchor_xy=None):
        """
        Tính tọa độ tạo thẻ mới:
          - Chưa có note nào: đặt gọn bên cạnh Con Mèo (hoặc vùng trống trên/giữa màn hình).
          - Đã có note: lấy (x_last, y_last) của note vừa tạo gần nhất -> đặt ngay bên phải
            (x_new = x_last + 240 + 14, y_new = y_last).
          - Nếu x_new + 240 vượt chiều rộng màn hình -> tự xuống hàng dưới:
            (x_new = x_first, y_new = y_last + 210 + 14).
        """
        sw = max(640, int(screen_w))
        sh = max(480, int(screen_h))
        margin = 16

        if not existing_notes:
            if anchor_xy is not None:
                ax, ay = int(anchor_xy[0]), int(anchor_xy[1])
                x0 = ax + 140
                y0 = max(64, min(sh - CARD_H - 64, ay - 80))
                if x0 + CARD_W + margin > sw:
                    x0 = max(margin, ax - CARD_W - 24)
                return max(margin, min(sw - CARD_W - margin, x0)), max(margin, min(sh - CARD_H - margin, y0))
            x0 = max(margin, (sw - (CARD_W * 3 + CARD_GAP * 2)) // 2)
            y0 = max(64, int(sh * 0.16))
            return x0, y0

        first = existing_notes[0]
        last = existing_notes[-1]
        x_first = int(first["x"])
        x_last = int(last["x"])
        y_last = int(last["y"])

        x_new = x_last + CARD_W + CARD_GAP
        y_new = y_last
        if x_new + CARD_W > sw - margin:
            x_new = max(margin, min(sw - CARD_W - margin, x_first))
            y_new = y_last + CARD_H + CARD_GAP
            if y_new + CARD_H > sh - margin:
                y_new = max(margin, int(sh * 0.14))
        return int(x_new), int(y_new)


# ==============================================================================
# 2. UI — THẺ STICKY NOTE ĐƠN LẺ (240x210, BO GÓC 12PX, KHÓA XÓA CHỈ QUA NÚT ×)
# ==============================================================================
class StickyNoteCard:
    """Một thẻ ghi chú nổi độc lập với khung bo góc 12px, kéo thả thanh tiêu đề, auto-save và khóa đóng."""

    def __init__(self, manager, note_data, auto_focus=False):
        self.mgr = manager
        self.root = manager.root
        self.note_id = str(note_data["id"])
        self.x = int(note_data["x"])
        self.y = int(note_data["y"])
        self.created_time = str(note_data.get("created_time") or datetime.now().strftime("%H:%M"))
        self._text = str(note_data.get("text") or "")

        self.win = None
        self.canvas = None
        self._bg_item = None
        self._text_widget = None
        self._close_lbl = None
        self._save_job = None

        self._dragging = False
        self._drag_off_x = 0
        self._drag_off_y = 0
        self._hovered = False
        self._focused = False
        self._drop_over_cat = False

        self._build(auto_focus=auto_focus)

    def _build(self, auto_focus=False):
        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        bg_key = "systemTransparent" if sys.platform == "darwin" else TRANSPARENT_KEY
        w.configure(bg=bg_key)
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
            w.attributes("-alpha", CARD_ALPHA)
        except tk.TclError:
            pass
        w.geometry(f"{CARD_W}x{CARD_H}+{self.x}+{self.y}")

        # KHÓA XÓA AN TOÀN: Chặn đóng bằng WM_CLOSE (Alt+F4) và Esc
        w.protocol("WM_DELETE_WINDOW", lambda: None)
        w.bind("<Escape>", lambda _e: "break")
        w.bind("<Alt-F4>", lambda _e: "break")
        w.bind("<Alt-KeyPress-F4>", lambda _e: "break")

        cv = tk.Canvas(w, width=CARD_W, height=CARD_H, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        cv.pack(fill=tk.BOTH, expand=True)

        bg_idle = self.mgr.get_bg_photo(active=False)
        self._bg_item = cv.create_image(0, 0, anchor="nw", image=bg_idle)

        # Thanh tiêu đề 30px: chấm tròn 6px #7C5CFF + giờ tạo #8E95B3 bên trái
        dot_cx, dot_cy, dot_r = 16, HEADER_H // 2, 3
        cv.create_oval(
            dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r,
            fill=COLOR_DOT_HEX, outline="", tags="hdr_drag",
        )
        cv.create_text(
            27, dot_cy,
            text=self.created_time,
            anchor="w",
            fill=COLOR_TIME_HEX,
            font=("Segoe UI", 8),
            tags="hdr_drag",
        )
        # Vùng kéo thả trong suốt phủ thanh tiêu đề (trừ vùng nút × góc phải)
        cv.create_rectangle(
            2, 2, CARD_W - 30, HEADER_H,
            fill="", outline="", tags="hdr_drag",
        )
        cv.tag_bind("hdr_drag", "<ButtonPress-1>", self._start_drag)
        cv.tag_bind("hdr_drag", "<B1-Motion>", self._on_drag)
        cv.tag_bind("hdr_drag", "<ButtonRelease-1>", self._end_drag)
        cv.tag_bind("hdr_drag", "<Enter>", lambda _e: cv.configure(cursor="fleur"))
        cv.tag_bind("hdr_drag", "<Leave>", lambda _e: cv.configure(cursor=""))

        # Góc phải thanh tiêu đề: nút × tối giản (#A0A6C0 -> hover đỏ dịu #EF4444)
        close_lbl = tk.Label(
            w,
            text="×",
            bg=COLOR_BG,
            fg=COLOR_CLOSE_IDLE,
            font=("Segoe UI", 11, "bold"),
            cursor="hand2",
            width=2,
            bd=0,
            highlightthickness=0,
        )
        cv.create_window(CARD_W - 17, HEADER_H // 2, anchor="center", width=22, height=20, window=close_lbl)
        close_lbl.bind("<Enter>", self._on_close_enter)
        close_lbl.bind("<Leave>", self._on_close_leave)
        close_lbl.bind("<Button-1>", self._on_explicit_close_click)
        self._close_lbl = close_lbl

        # Vùng nhập nội dung đa dòng (Segoe UI 13px, word wrap, hòa nền thẻ, gõ tiếng Việt mượt)
        txt = tk.Text(
            w,
            bg=COLOR_BG,
            fg=COLOR_TEXT_FG,
            insertbackground="#9D84FF",
            selectbackground="#3B2F63",
            selectforeground="#FFFFFF",
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            wrap=tk.WORD,
            font=("Segoe UI", -13),
            spacing1=2,
            spacing2=3,
            spacing3=2,
            undo=True,
            padx=2,
            pady=2,
        )
        cv.create_window(
            12, HEADER_H + 8,
            anchor="nw",
            width=CARD_W - 24,
            height=CARD_H - HEADER_H - 18,
            window=txt,
        )
        if self._text:
            txt.insert("1.0", self._text)
        txt.edit_modified(False)
        txt.bind("<<Modified>>", self._on_text_modified)
        txt.bind("<FocusIn>", self._on_focus_in)
        txt.bind("<FocusOut>", self._on_focus_out)
        txt.bind("<Escape>", lambda _e: "break")
        txt.bind("<Alt-F4>", lambda _e: "break")
        txt.bind("<Alt-KeyPress-F4>", lambda _e: "break")
        self._text_widget = txt

        # Hiệu ứng viền sáng hơn (#9D84FF) khi hover hoặc đang gõ
        w.bind("<Enter>", self._on_card_enter)
        w.bind("<Leave>", self._on_card_leave)

        self.win = w
        self.canvas = cv

        if auto_focus:
            try:
                w.lift()
                w.focus_force()
                txt.focus_set()
                txt.mark_set(tk.INSERT, tk.END)
            except Exception:
                pass

    def _refresh_border(self):
        if self.canvas is None or self._bg_item is None:
            return
        active = bool(self._hovered or self._focused or self._drop_over_cat)
        try:
            self.canvas.itemconfigure(self._bg_item, image=self.mgr.get_bg_photo(active=active))
        except Exception:
            pass

    def _intersects_cat(self):
        """Kiểm tra vùng thẻ Sticky Note có giao với bounding box của Con Mèo (khi Mèo đang hiện) hay không."""
        pet = getattr(self.mgr, "pet", None)
        if pet is None:
            return False
        if getattr(pet, "cat_hidden_lite", False):
            return False
        fc = getattr(pet, "focus_clock", None)
        if fc is not None and getattr(fc, "active", False):
            return False
        try:
            if not pet.root.winfo_exists():
                return False
            if str(pet.root.state()) == "withdrawn":
                return False
        except Exception:
            pass
        px = int(getattr(pet, "x", 0) or 0)
        py = int(getattr(pet, "y", 0) or 0)
        pw = int(getattr(pet, "W", 120) or 120)
        ph = int(getattr(pet, "H", 120) or 120)
        return not (
            (self.x + CARD_W) < px
            or self.x > (px + pw)
            or (self.y + CARD_H) < py
            or self.y > (py + ph)
        )

    def _on_card_enter(self, _event=None):
        self._hovered = True
        self._refresh_border()

    def _on_card_leave(self, _event=None):
        self._hovered = False
        self._refresh_border()

    def _on_focus_in(self, _event=None):
        self._focused = True
        self._refresh_border()

    def _on_focus_out(self, _event=None):
        self._focused = False
        self._refresh_border()
        self._flush_text_save()

    def _on_close_enter(self, _event=None):
        if self._close_lbl is not None:
            self._close_lbl.configure(fg="#FFFFFF", bg=COLOR_CLOSE_HOVER)

    def _on_close_leave(self, _event=None):
        if self._close_lbl is not None:
            self._close_lbl.configure(fg=COLOR_CLOSE_IDLE, bg=COLOR_BG)

    def _on_explicit_close_click(self, _event=None):
        """CHỈ xóa thẻ và dữ liệu khi người dùng chủ động click chuột trái vào nút ×."""
        self.mgr.delete_note(self.note_id)
        return "break"

    def _start_drag(self, event):
        if self.win is None:
            return
        self._dragging = True
        self._drag_off_x = event.x_root - self.win.winfo_x()
        self._drag_off_y = event.y_root - self.win.winfo_y()
        try:
            self.win.lift()
        except Exception:
            pass

    def _on_drag(self, event):
        if not self._dragging or self.win is None:
            return
        sw = max(640, int(self.root.winfo_screenwidth()))
        sh = max(480, int(self.root.winfo_screenheight()))
        nx = max(4, min(sw - CARD_W - 4, event.x_root - self._drag_off_x))
        ny = max(4, min(sh - CARD_H - 4, event.y_root - self._drag_off_y))
        self.x, self.y = int(nx), int(ny)
        self.win.geometry(f"{CARD_W}x{CARD_H}+{self.x}+{self.y}")
        over_cat = self._intersects_cat()
        if over_cat != self._drop_over_cat:
            self._drop_over_cat = over_cat
            self._refresh_border()

    def _end_drag(self, _event=None):
        if not self._dragging or self.win is None:
            return
        self._dragging = False
        self._drop_over_cat = False
        self.x = int(self.win.winfo_x())
        self.y = int(self.win.winfo_y())
        # Cơ chế "Quăng Note Vào Con Mèo": giao bounding box Con Mèo + có text -> lưu Sổ Ghi Chú & xóa thẻ
        if self._intersects_cat():
            txt = self.get_text().strip()
            if txt and self.mgr.drop_note_to_notebook(self.note_id, txt):
                return
        self._refresh_border()
        self.mgr.update_note_state(self.note_id, x=self.x, y=self.y)

    def _on_text_modified(self, _event=None):
        if self._text_widget is None:
            return
        try:
            if not self._text_widget.edit_modified():
                return
            self._text_widget.edit_modified(False)
            self._text = self._text_widget.get("1.0", "end-1c")
        except Exception:
            return
        self._schedule_text_save()

    def _schedule_text_save(self):
        if self._save_job is not None and self.win is not None:
            try:
                self.win.after_cancel(self._save_job)
            except Exception:
                pass
        if self.win is not None and self.win.winfo_exists():
            self._save_job = self.win.after(220, self._flush_text_save)

    def _flush_text_save(self):
        self._save_job = None
        if self._text_widget is not None:
            try:
                if self.win is not None and self.win.winfo_exists():
                    self._text = self._text_widget.get("1.0", "end-1c")
            except Exception:
                pass
        self.mgr.update_note_state(self.note_id, text=self._text)

    def get_text(self):
        if self._text_widget is not None and self.win is not None:
            try:
                if self.win.winfo_exists():
                    self._text = self._text_widget.get("1.0", "end-1c")
            except Exception:
                pass
        return self._text

    def destroy_window_only(self):
        """Đóng cửa sổ UI khi thoát app mà KHÔNG xóa dữ liệu khỏi `data/sticky_notes.json`."""
        self._flush_text_save()
        if self._save_job is not None and self.win is not None:
            try:
                self.win.after_cancel(self._save_job)
            except Exception:
                pass
            self._save_job = None
        if self.win is not None:
            try:
                if self.win.winfo_exists():
                    self.win.destroy()
            except Exception:
                pass
            self.win = None
        self.canvas = None
        self._text_widget = None
        self._close_lbl = None


# ==============================================================================
# 3. MANAGER — ĐIỀU PHỐI TẠO MỚI, KHÔI PHỤC, AUTO-SAVE & XÓA THEO ID
# ==============================================================================
class StickyNotesManager:
    """Quản lý toàn bộ thẻ Sticky Notes độc lập cho Con Mèo."""

    def __init__(self, pet_app, data_path=None):
        self.pet = pet_app
        self.root = pet_app.root
        if data_path is None:
            # Ưu tiên data/sticky_notes.json tại thư mục gốc dự án
            mod_dir = os.path.dirname(os.path.abspath(__file__))   # .../modules/notes
            proj_dir = os.path.dirname(os.path.dirname(mod_dir))   # .../<project>
            data_path = os.path.join(proj_dir, "data", "sticky_notes.json")
        self.store = StickyNotesStore(data_path)

        self._notes_order = []   # list[dict] giữ đúng thứ tự tạo để side-by-side spawn chính xác
        self._cards = {}         # note_id -> StickyNoteCard
        self._bg_idle_photo = None
        self._bg_active_photo = None

    def get_bg_photo(self, active=False):
        if self._bg_idle_photo is None:
            self._bg_idle_photo = ImageTk.PhotoImage(_render_card_bg_pil(CARD_W, CARD_H, CARD_RADIUS, COLOR_BORDER_IDLE))
        if self._bg_active_photo is None:
            self._bg_active_photo = ImageTk.PhotoImage(_render_card_bg_pil(CARD_W, CARD_H, CARD_RADIUS, COLOR_BORDER_ACTIVE))
        return self._bg_active_photo if active else self._bg_idle_photo

    def restore_saved_notes(self):
        """Khôi phục toàn bộ các thẻ note còn lưu trong `data/sticky_notes.json` khi khởi động Con Mèo."""
        saved = self.store.load_all()
        self._notes_order = saved
        for item in saved:
            nid = item["id"]
            if nid not in self._cards:
                self._cards[nid] = StickyNoteCard(self, item, auto_focus=False)
        return len(self._cards)

    def create_new_note(self):
        """Tạo 1 thẻ Note mới xếp ngay bên phải note vừa tạo gần nhất (Ctrl+Alt+N hoặc menu Con Mèo)."""
        sw = max(640, int(self.root.winfo_screenwidth()))
        sh = max(480, int(self.root.winfo_screenheight()))
        anchor = None
        if hasattr(self.pet, "x") and hasattr(self.pet, "y"):
            anchor = (int(self.pet.x), int(self.pet.y))

        nx, ny = self.store.compute_next_spawn_pos(self._notes_order, sw, sh, anchor_xy=anchor)
        note_data = {
            "id": uuid.uuid4().hex[:10],
            "x": int(nx),
            "y": int(ny),
            "created_time": datetime.now().strftime("%H:%M"),
            "text": "",
        }
        self._notes_order.append(note_data)
        card = StickyNoteCard(self, note_data, auto_focus=True)
        self._cards[note_data["id"]] = card
        self.store.save_all(self._notes_order)
        return card

    def update_note_state(self, note_id, x=None, y=None, text=None):
        changed = False
        for it in self._notes_order:
            if it["id"] == note_id:
                if x is not None and it["x"] != int(x):
                    it["x"] = int(x)
                    changed = True
                if y is not None and it["y"] != int(y):
                    it["y"] = int(y)
                    changed = True
                if text is not None and it["text"] != str(text):
                    it["text"] = str(text)
                    changed = True
                break
        if changed:
            self.store.save_all(self._notes_order)

    def drop_note_to_notebook(self, note_id, text):
        """Lưu nội dung thẻ note vào Sổ Ghi Chú (notes.md) rồi xóa thẻ khỏi màn hình & data/sticky_notes.json."""
        clean = str(text or "").strip()
        if not clean:
            return False
        saved = False
        if hasattr(self.pet, "save_note_to_notebook"):
            try:
                saved = bool(self.pet.save_note_to_notebook(clean))
            except Exception as exc:
                print(f"[STICKY-NOTES] Drop to notebook error: {exc}", flush=True)
                saved = False
        if saved:
            self.delete_note(note_id)
            return True
        return False

    def delete_note(self, note_id):
        """Xóa duy nhất thẻ được bấm nút × khỏi màn hình và khỏi `data/sticky_notes.json`."""
        card = self._cards.pop(note_id, None)
        if card is not None:
            if card._save_job is not None and card.win is not None:
                try:
                    card.win.after_cancel(card._save_job)
                except Exception:
                    pass
                card._save_job = None
            if card.win is not None:
                try:
                    if card.win.winfo_exists():
                        card.win.destroy()
                except Exception:
                    pass
                card.win = None
        self._notes_order = [it for it in self._notes_order if it["id"] != note_id]
        self.store.save_all(self._notes_order)
        return True

    def close_all(self):
        """Lưu và đóng các cửa sổ UI khi thoát Con Mèo (GIỮ NGUYÊN dữ liệu trong `data/sticky_notes.json`)."""
        for nid, card in list(self._cards.items()):
            txt = card.get_text()
            for it in self._notes_order:
                if it["id"] == nid:
                    it["x"] = int(card.x)
                    it["y"] = int(card.y)
                    it["text"] = txt
                    break
            card.destroy_window_only()
        self._cards.clear()
        self.store.save_all(self._notes_order)
