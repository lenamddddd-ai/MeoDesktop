import sys
# -*- coding: utf-8 -*-
"""
================================================================================
📓 SỔ GHI CHÚ — Module Độc Lập Thay Thế Nhật Ký Neko & Nhận Sticky Note Kéo Thả
  - Đồng bộ lưu trữ 2 chiều vào `notes.md` (ghi atomic, định dạng Markdown sạch:
    `## [DD/MM/YYYY HH:MM]\\n<nội dung>\\n\\n---`).
  - Giao diện tối giản đồng bộ app (`#161822` / `#7C5CFF` / `#ECEFF4`):
      + Danh sách ghi chú kèm ngày giờ
      + Tìm kiếm nhanh
      + Xem chi tiết, Sao chép và Xóa từng mục
  - Tự động làm mới danh sách khi người dùng kéo thả Sticky Note vào Con Mèo.
================================================================================
"""

from datetime import datetime
import os
import re
import tkinter as tk


COLORS = {
    "bg": "#11131C",
    "panel": "#161822",
    "panel_alt": "#1C1F2E",
    "border": "#2E3248",
    "accent": "#7C5CFF",
    "accent_hi": "#9D84FF",
    "text": "#ECEFF4",
    "sub": "#8E95B3",
    "danger": "#EF4444",
}

_HEADER_RE = re.compile(r"^##\s+\[(\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2})\]\s*$")


def resolve_notes_md_path(base_dir=None):
    """Ưu tiên lưu `notes.md` cạnh file .exe khi frozen; ở dev lưu tại thư mục gốc workspace."""
    if getattr(sys, "frozen", False):
        exe_dir = os.path.abspath(base_dir or os.path.dirname(os.path.abspath(sys.executable)))
        return os.path.join(exe_dir, "notes.md")
    here = os.path.abspath(base_dir or os.path.dirname(os.path.abspath(__file__)))
    # Nếu đang nằm trong .../modules/notes -> đi lên 2 cấp
    if os.path.basename(here).lower() == "notes" and os.path.basename(os.path.dirname(here)).lower() == "modules":
        here = os.path.dirname(os.path.dirname(here))
    parent = os.path.dirname(here)
    if os.path.isfile(os.path.join(here, "notes.md")):
        return os.path.join(here, "notes.md")
    if parent and (os.path.isfile(os.path.join(parent, "notes.md")) or os.path.isdir(os.path.join(parent, ".agent"))):
        return os.path.join(parent, "notes.md")
    return os.path.join(here, "notes.md")


def _atomic_write_text(path, content):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    os.replace(tmp, path)


# ==============================================================================
# 1. BACKEND — ĐỌC/GHI MARKDOWN `notes.md`
# ==============================================================================
class NotebookStore:
    """Backend độc lập quản lý danh sách ghi chú trong `notes.md`."""

    def __init__(self, notes_path=None):
        self.notes_path = os.path.abspath(notes_path or resolve_notes_md_path())

    def load_all(self):
        if not os.path.isfile(self.notes_path):
            return []
        try:
            with open(self.notes_path, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()
        except Exception as exc:
            print(f"[NOTEBOOK] Failed to load {self.notes_path}: {exc}", flush=True)
            return []

        items = []
        cur_ts = None
        buf = []

        def _flush():
            nonlocal cur_ts, buf
            if cur_ts is not None:
                body = "\n".join(buf).strip()
                if body.endswith("---"):
                    body = body[:-3].rstrip()
                if body:
                    items.append({"timestamp": cur_ts, "text": body})
            cur_ts = None
            buf = []

        for raw in lines:
            m = _HEADER_RE.match(raw.strip())
            if m:
                _flush()
                cur_ts = m.group(1)
                buf = []
            elif cur_ts is not None:
                if raw.strip() == "---":
                    _flush()
                else:
                    buf.append(raw)
        _flush()
        return items

    def save_all(self, items):
        out = ["# SỔ GHI CHÚ", ""]
        for it in items:
            ts = str(it.get("timestamp") or datetime.now().strftime("%d/%m/%Y %H:%M")).strip()
            body = str(it.get("text") or "").strip()
            if not body:
                continue
            out.append(f"## [{ts}]")
            out.append(body)
            out.append("")
            out.append("---")
            out.append("")
        _atomic_write_text(self.notes_path, "\n".join(out).rstrip() + "\n")
        return True

    def append_note(self, text, dt_obj=None):
        clean = str(text or "").strip()
        if not clean:
            return None
        ts = (dt_obj or datetime.now()).strftime("%d/%m/%Y %H:%M")
        items = self.load_all()
        entry = {"timestamp": ts, "text": clean}
        items.append(entry)
        self.save_all(items)
        return entry

    def delete_at(self, index):
        items = self.load_all()
        if 0 <= index < len(items):
            removed = items.pop(index)
            self.save_all(items)
            return removed
        return None


# ==============================================================================
# 2. UI — CỬA SỔ `📓 SỔ GHI CHÚ` TỐI GIẢN ĐỒNG BỘ APP
# ==============================================================================
class NotebookWindow:
    """Cửa sổ Sổ Ghi Chú độc lập: danh sách ngày giờ, tìm kiếm, xem, sao chép, xóa từng mục."""

    def __init__(self, pet_app=None, notes_path=None):
        self.pet = pet_app
        self.parent_root = getattr(pet_app, "root", None)
        self.store = NotebookStore(notes_path=notes_path)

        self.win = None
        self._items = []           # Toàn bộ ghi chú trong notes.md
        self._filtered_idx = []    # Ánh xạ dòng trên Listbox -> index thật trong self._items
        self._selected_real_idx = None

        self._search_var = None
        self._listbox = None
        self._meta_lbl = None
        self._detail_text = None
        self._status_lbl = None

    def is_open(self):
        return bool(self.win is not None and self.win.winfo_exists())

    def append_note(self, text, dt_obj=None):
        """Lưu nối tiếp 1 ghi chú mới kèm [DD/MM/YYYY HH:MM] và tự làm mới UI nếu đang mở."""
        entry = self.store.append_note(text, dt_obj=dt_obj)
        if entry is not None and self.is_open():
            self.refresh(select_last=True)
        return entry

    def open(self):
        if self.is_open():
            try:
                self.refresh()
                self.win.deiconify()
                self.win.lift()
                self.win.focus_force()
            except Exception:
                pass
            return True

        w = tk.Toplevel(self.parent_root) if self.parent_root is not None else tk.Tk()
        w.title("📓 Sổ Ghi Chú")
        w.configure(bg=COLORS["bg"])
        w.minsize(640, 420)

        sw = max(800, int(w.winfo_screenwidth()))
        sh = max(600, int(w.winfo_screenheight()))
        ww, wh = 720, 470
        w.geometry(f"{ww}x{wh}+{(sw - ww) // 2}+{(sh - wh) // 2}")
        w.protocol("WM_DELETE_WINDOW", self.close)
        self.win = w

        self._build_ui()
        self.refresh(select_last=True)
        return True

    def _build_ui(self):
        w = self.win

        # Header + ô tìm kiếm
        top = tk.Frame(w, bg=COLORS["bg"], padx=16, pady=12)
        top.pack(fill=tk.X)

        tk.Label(
            top,
            text="📓 SỔ GHI CHÚ",
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=("Segoe UI", 13, "bold"),
        ).pack(side=tk.LEFT)

        self._search_var = tk.StringVar(value="")
        search_box = tk.Entry(
            top,
            textvariable=self._search_var,
            bg=COLORS["panel"],
            fg=COLORS["text"],
            insertbackground=COLORS["accent_hi"],
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"],
            font=("Segoe UI", 9),
            width=26,
        )
        search_box.pack(side=tk.RIGHT, ipady=4)
        tk.Label(
            top,
            text="Tìm:",
            bg=COLORS["bg"],
            fg=COLORS["sub"],
            font=("Segoe UI", 9),
        ).pack(side=tk.RIGHT, padx=(0, 6))
        self._search_var.trace_add("write", lambda *_a: self._apply_filter())

        # Thân 2 cột: Danh sách bên trái | Xem chi tiết bên phải
        body = tk.Frame(w, bg=COLORS["bg"], padx=16, pady=2)
        body.pack(fill=tk.BOTH, expand=True)

        left = tk.Frame(body, bg=COLORS["panel"], highlightthickness=1, highlightbackground=COLORS["border"], width=250)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        left.pack_propagate(False)

        lb = tk.Listbox(
            left,
            bg=COLORS["panel"],
            fg=COLORS["text"],
            selectbackground="#2E2652",
            selectforeground="#FFFFFF",
            activestyle="none",
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            font=("Segoe UI", 9),
        )
        lb.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        lb.bind("<<ListboxSelect>>", self._on_select)
        self._listbox = lb

        right = tk.Frame(body, bg=COLORS["panel"], highlightthickness=1, highlightbackground=COLORS["border"])
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        meta_bar = tk.Frame(right, bg=COLORS["panel_alt"], padx=12, pady=8)
        meta_bar.pack(fill=tk.X)

        self._meta_lbl = tk.Label(
            meta_bar,
            text="Chưa chọn ghi chú",
            bg=COLORS["panel_alt"],
            fg=COLORS["sub"],
            font=("Segoe UI", 9, "bold"),
        )
        self._meta_lbl.pack(side=tk.LEFT)

        tk.Button(
            meta_bar,
            text="Xóa",
            command=self._delete_selected,
            bg=COLORS["panel"],
            fg="#FCA5A5",
            activebackground=COLORS["danger"],
            activeforeground="#FFFFFF",
            relief=tk.FLAT,
            font=("Segoe UI", 8, "bold"),
            padx=10,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(6, 0))

        tk.Button(
            meta_bar,
            text="Sao chép",
            command=self._copy_selected,
            bg=COLORS["accent"],
            fg="#FFFFFF",
            activebackground=COLORS["accent_hi"],
            activeforeground="#FFFFFF",
            relief=tk.FLAT,
            font=("Segoe UI", 8, "bold"),
            padx=10,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        txt = tk.Text(
            right,
            bg=COLORS["panel"],
            fg=COLORS["text"],
            insertbackground=COLORS["accent_hi"],
            selectbackground="#3B2F63",
            selectforeground="#FFFFFF",
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            wrap=tk.WORD,
            font=("Segoe UI", 10),
            padx=12,
            pady=10,
        )
        txt.pack(fill=tk.BOTH, expand=True)
        txt.configure(state=tk.DISABLED)
        self._detail_text = txt

        # Thanh trạng thái gọn dưới cùng
        foot = tk.Frame(w, bg=COLORS["bg"], padx=16, pady=8)
        foot.pack(fill=tk.X)
        self._status_lbl = tk.Label(
            foot,
            text="",
            bg=COLORS["bg"],
            fg=COLORS["sub"],
            font=("Segoe UI", 8),
        )
        self._status_lbl.pack(side=tk.LEFT)

    def refresh(self, select_last=False):
        self._items = self.store.load_all()
        self._apply_filter(select_last=select_last)

    def _apply_filter(self, select_last=False):
        if self._listbox is None:
            return
        q = str(self._search_var.get() if self._search_var else "").strip().lower()
        self._listbox.delete(0, tk.END)
        self._filtered_idx = []

        # Hiển thị mới nhất lên đầu để dễ xem ngay note vừa quăng vào Mèo
        for real_idx in range(len(self._items) - 1, -1, -1):
            it = self._items[real_idx]
            ts = it["timestamp"]
            body = it["text"]
            if q and (q not in body.lower()) and (q not in ts.lower()):
                continue
            first_line = body.splitlines()[0].strip() if body else ""
            if len(first_line) > 26:
                first_line = first_line[:25].rstrip() + "…"
            self._listbox.insert(tk.END, f"[{ts}]  {first_line}")
            self._filtered_idx.append(real_idx)

        if self._status_lbl is not None:
            self._status_lbl.configure(text=f"Tổng: {len(self._items)} ghi chú • {os.path.basename(self.store.notes_path)}")

        if self._filtered_idx:
            pick = 0 if select_last else 0
            self._listbox.selection_set(pick)
            self._show_real_index(self._filtered_idx[pick])
        else:
            self._selected_real_idx = None
            self._show_real_index(None)

    def _on_select(self, _event=None):
        if self._listbox is None:
            return
        sel = self._listbox.curselection()
        if not sel:
            return
        pos = int(sel[0])
        if 0 <= pos < len(self._filtered_idx):
            self._show_real_index(self._filtered_idx[pos])

    def _show_real_index(self, real_idx):
        self._selected_real_idx = real_idx
        if self._detail_text is None or self._meta_lbl is None:
            return
        self._detail_text.configure(state=tk.NORMAL)
        self._detail_text.delete("1.0", tk.END)
        if real_idx is not None and 0 <= real_idx < len(self._items):
            it = self._items[real_idx]
            self._meta_lbl.configure(text=f"[{it['timestamp']}]")
            self._detail_text.insert("1.0", it["text"])
        else:
            self._meta_lbl.configure(text="Chưa có ghi chú nào (kéo thả Sticky Note vào Con Mèo để lưu)")
        self._detail_text.configure(state=tk.DISABLED)

    def _copy_selected(self):
        if self._selected_real_idx is None or not (0 <= self._selected_real_idx < len(self._items)):
            return
        body = self._items[self._selected_real_idx]["text"]
        try:
            self.win.clipboard_clear()
            self.win.clipboard_append(body)
            if self._status_lbl is not None:
                self._status_lbl.configure(text="Đã sao chép nội dung ghi chú vào clipboard.")
        except Exception:
            pass

    def _delete_selected(self):
        if self._selected_real_idx is None:
            return
        self.store.delete_at(self._selected_real_idx)
        self.refresh(select_last=True)

    def close(self):
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None
        self._listbox = None
        self._detail_text = None
        self._meta_lbl = None
        self._status_lbl = None

    def destroy(self):
        self.close()
