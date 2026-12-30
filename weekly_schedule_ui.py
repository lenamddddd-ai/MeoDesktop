import sys
# -*- coding: utf-8 -*-
"""
================================================================================
📅 THỜI KHÓA BIỂU — Module Độc Lập Theo Dõi Checklist Tự Điền & Tổng Kết Cuối Ngày
  - Bám sát bố cục bảng 7 ngày (Thứ 2 -> Chủ Nhật) x 4 khung giờ:
      + SÁNG (07:00-11:30)      : 4 dòng checklist tự điền
      + CHIỀU (13:30-17:30)     : 4 dòng checklist tự điền
      + TỐI (19:00-21:30)       : 4 dòng checklist tự điền
      + TỔNG KẾT (21:30-22:00)  : 3 dòng checklist tự điền (khung vàng ấm)
  - Tựa đề chỉ ghi đúng: "THỜI KHÓA BIỂU".
  - Tự động đọc/ghi 2 chiều vào `weekly_schedule.md` (atomic save) & ghi nối tiếp
    vào `daily_log.md` theo đúng mẫu Spec khi bấm "TỔNG KẾT".
  - Không tự ý vẽ kế hoạch hay tự sửa lịch khi người dùng chưa duyệt.
================================================================================
"""

from datetime import datetime
import os
import re
import tkinter as tk


DAYS = (
    ("THỨ 2", "Thứ 2"),
    ("THỨ 3", "Thứ 3"),
    ("THỨ 4", "Thứ 4"),
    ("THỨ 5", "Thứ 5"),
    ("THỨ 6", "Thứ 6"),
    ("THỨ 7", "Thứ 7"),
    ("CHỦ NHẬT", "Chủ Nhật"),
)

SLOTS = (
    {"key": "SANG", "label": "SÁNG", "time": "07:00-11:30", "header": "SÁNG (07:00-11:30)", "rows": 4, "is_summary": False},
    {"key": "CHIEU", "label": "CHIỀU", "time": "13:30-17:30", "header": "CHIỀU (13:30-17:30)", "rows": 4, "is_summary": False},
    {"key": "TOI", "label": "TỐI", "time": "19:00-21:30", "header": "TỐI (19:00-21:30)", "rows": 4, "is_summary": False},
    {"key": "TONGKET", "label": "TỔNG KẾT", "time": "21:30-22:00", "header": "TỔNG KẾT (21:30-22:00)", "rows": 3, "is_summary": True},
)

SLOT_BY_HEADER = {s["header"].upper(): s["key"] for s in SLOTS}
SLOT_BY_KEY = {s["key"]: s for s in SLOTS}
DAY_INDEX_BY_HEADER = {d[0].upper(): i for i, d in enumerate(DAYS)}

# Bảng màu bám sát ảnh mẫu Dark Glass (xanh đêm + cyan dịu + hàng Tổng Kết vàng hổ phách)
COLORS = {
    "bg": "#091018",
    "header_bg": "#111A26",
    "header_border": "#264659",
    "cell_bg": "#0F1824",
    "cell_border": "#213E50",
    "cell_today_border": "#2FD3E8",
    "time_fg": "#36C5DF",
    "text_fg": "#E6EEF8",
    "text_done_fg": "#64748B",
    "check_bg": "#0F1824",
    "check_fg": "#7EA3B8",
    "check_done_fg": "#38BDF8",
    "line_dot": "#26384B",
    "sum_bg": "#241C12",
    "sum_border": "#966B2B",
    "sum_fg": "#F0B954",
    "sum_time_fg": "#D99B38",
    "sum_line": "#4F3B20",
    "btn_bg": "#152333",
    "btn_hover": "#1D3247",
    "btn_fg": "#E2E8F0",
    "btn_accent_bg": "#2B2012",
    "btn_accent_fg": "#F5C469",
}


def resolve_schedule_dir(base_dir=None):
    """Ưu tiên thư mục cạnh file .exe khi frozen; ở dev ưu tiên thư mục gốc workspace."""
    if getattr(sys, "frozen", False):
        return os.path.abspath(base_dir or os.path.dirname(os.path.abspath(sys.executable)))
    here = os.path.abspath(base_dir or os.path.dirname(os.path.abspath(__file__)))
    parent = os.path.dirname(here)
    if os.path.isfile(os.path.join(here, "weekly_schedule.md")):
        return here
    if parent and os.path.isfile(os.path.join(parent, "weekly_schedule.md")):
        return parent
    if parent and os.path.isdir(os.path.join(parent, ".agent")):
        return parent
    return here


def _atomic_write_text(path, content):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    os.replace(tmp, path)


# ==============================================================================
# 1. BACKEND — ĐỌC/GHI MARKDOWN `weekly_schedule.md` & TỔNG KẾT `daily_log.md`
# ==============================================================================
class WeeklyScheduleStore:
    """Tách hoàn toàn logic dữ liệu khỏi lớp hiển thị UI."""

    def __init__(self, root_dir=None):
        self.root_dir = resolve_schedule_dir(root_dir)
        self.schedule_path = os.path.join(self.root_dir, "weekly_schedule.md")
        self.daily_log_path = os.path.join(self.root_dir, "daily_log.md")

    @staticmethod
    def empty_data():
        data = {}
        for d_idx in range(len(DAYS)):
            data[d_idx] = {}
            for slot in SLOTS:
                data[d_idx][slot["key"]] = [{"done": False, "text": ""} for _ in range(slot["rows"])]
        return data

    TABLE_ROW_LABELS = {
        "SANG": "**Sáng**<br>*(07:00 – 11:30)*",
        "CHIEU": "**Chiều**<br>*(13:30 – 17:30)*",
        "TOI": "**Tối**<br>*(19:00 – 21:30)*",
        "TONGKET": "**Tổng Kết**<br>*(21:30 – 22:00)*",
    }

    @staticmethod
    def _detect_slot_from_cell(col0):
        c = str(col0 or "").upper()
        if "SÁNG" in c or "07:00" in c:
            return "SANG"
        if "CHIỀU" in c or "13:30" in c:
            return "CHIEU"
        if "TỐI" in c or "19:00" in c:
            return "TOI"
        if "TỔNG KẾT" in c or "21:30" in c:
            return "TONGKET"
        return None

    def load(self):
        data = self.empty_data()
        if not os.path.isfile(self.schedule_path):
            self.save(data)
            return data

        try:
            with open(self.schedule_path, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()
        except Exception as exc:
            print(f"[SCHEDULE] Failed to read {self.schedule_path}: {exc}", flush=True)
            return data

        chk_re = re.compile(r"^\s*(?:-\s*)?\[([ xX])\]\s?(.*)$")

        # Ưu tiên đọc định dạng bảng Markdown 7 cột (| Khung Giờ | Thứ 2 | ... | Chủ Nhật |)
        parsed_table = False
        for raw in lines:
            st = raw.strip()
            if not (st.startswith("|") and st.endswith("|")):
                continue
            parts = [p.strip() for p in st.strip("|").split("|")]
            if len(parts) < 8:
                continue
            sk = self._detect_slot_from_cell(parts[0])
            if sk is None:
                continue
            parsed_table = True
            max_rows = SLOT_BY_KEY[sk]["rows"]
            for d_idx in range(7):
                cell = parts[d_idx + 1]
                segs = re.split(r"<br\s*/?>", cell, flags=re.IGNORECASE)
                r_cur = 0
                for seg in segs:
                    if r_cur >= max_rows:
                        break
                    s_clean = seg.strip()
                    m = chk_re.match(s_clean)
                    if m:
                        data[d_idx][sk][r_cur] = {"done": (m.group(1).lower() == "x"), "text": m.group(2).strip()}
                        r_cur += 1
                    elif s_clean and s_clean not in ("Chốt ngày", "Chốt tuần"):
                        data[d_idx][sk][r_cur] = {"done": False, "text": s_clean}
                        r_cur += 1

        if parsed_table:
            return data

        # Fallback đọc định dạng heading cũ (## THỨ 2 / ### SÁNG)
        cur_day = None
        cur_slot = None
        row_cursor = 0
        for raw in lines:
            st = raw.strip()
            if st.startswith("## "):
                h = st[3:].strip().upper()
                cur_day = DAY_INDEX_BY_HEADER.get(h)
                cur_slot = None
                row_cursor = 0
                continue
            if st.startswith("### "):
                h = st[4:].strip().upper()
                cur_slot = SLOT_BY_HEADER.get(h)
                row_cursor = 0
                continue
            if cur_day is not None and cur_slot is not None:
                m = chk_re.match(raw)
                if m:
                    max_rows = SLOT_BY_KEY[cur_slot]["rows"]
                    if row_cursor < max_rows:
                        data[cur_day][cur_slot][row_cursor] = {
                            "done": (m.group(1).lower() == "x"),
                            "text": m.group(2).rstrip(),
                        }
                        row_cursor += 1
        return data

    def save(self, data):
        out = [
            "# THỜI KHÓA BIỂU TUẦN (THỨ 2 – CHỦ NHẬT)",
            "> Tự điền lịch cố định 1 lần vào bảng dưới. Đánh dấu `[x]` khi xong, giữ `[ ]` nếu chưa xong.",
            "",
            "| Khung Giờ | Thứ 2 | Thứ 3 | Thứ 4 | Thứ 5 | Thứ 6 | Thứ 7 | Chủ Nhật |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for slot in SLOTS:
            sk = slot["key"]
            row_cells = [self.TABLE_ROW_LABELS[sk]]
            for d_idx in range(7):
                items = data.get(d_idx, {}).get(sk, [])
                filled = []
                for it in items:
                    txt = str(it.get("text", "") or "").replace("|", "/").replace("\r", " ").replace("\n", " ").strip()
                    done = bool(it.get("done", False))
                    if txt or done:
                        filled.append(f"[{'x' if done else ' '}] {txt}".rstrip())
                if sk == "TONGKET":
                    if filled:
                        cell_str = "<br>".join(filled)
                    else:
                        cell_str = "Chốt tuần" if d_idx == 6 else "Chốt ngày"
                else:
                    while len(filled) < 2:
                        filled.append("[ ] ")
                    cell_str = "<br>".join(filled)
                row_cells.append(cell_str)
            out.append("| " + " | ".join(row_cells) + " |")
        _atomic_write_text(self.schedule_path, "\n".join(out) + "\n")
        return True

    def find_nearest_empty_slot(self, data, from_day_idx, count_needed=1):
        """Tìm 1 khung giờ trống gần nhất (SÁNG/CHIỀU/TỐI) bắt đầu từ ngày tiếp theo trong tuần."""
        work_slots = ("SANG", "CHIEU", "TOI")
        best = None
        for offset in range(1, 8):
            cand_day = (from_day_idx + offset) % 7
            for sk in work_slots:
                rows = data.get(cand_day, {}).get(sk, [])
                empties = [i for i, it in enumerate(rows) if not str(it.get("text", "")).strip()]
                if len(empties) >= count_needed:
                    return (cand_day, sk, empties)
                if empties and best is None:
                    best = (cand_day, sk, empties)
        return best

    def summarize_day(self, data, day_idx):
        """Thống kê các việc tự điền trong ngày (SÁNG/CHIỀU/TỐI) + 1 đề xuất khung trống gần nhất."""
        done_items = []
        pending_items = []
        notes = []

        day_map = data.get(day_idx, {})
        for sk in ("SANG", "CHIEU", "TOI"):
            for it in day_map.get(sk, []):
                txt = str(it.get("text", "") or "").strip()
                if not txt:
                    continue
                if it.get("done"):
                    done_items.append(txt)
                else:
                    pending_items.append(txt)

        for it in day_map.get("TONGKET", []):
            txt = str(it.get("text", "") or "").strip()
            if txt:
                notes.append(txt)

        total = len(done_items) + len(pending_items)
        pct = int(round((len(done_items) * 100.0) / total)) if total > 0 else 0
        suggestion = self.find_nearest_empty_slot(data, day_idx, count_needed=max(1, len(pending_items))) if pending_items else None

        return {
            "day_idx": day_idx,
            "day_label": DAYS[day_idx][1],
            "done": done_items,
            "pending": pending_items,
            "notes": notes,
            "done_count": len(done_items),
            "total_count": total,
            "pct": pct,
            "suggestion": suggestion,
        }

    def apply_rollover(self, data, pending_items, target_day_idx, target_slot_key):
        """Chỉ gọi khi người dùng duyệt: dồn việc tồn vào các ô trống của khung đích."""
        rows = data.get(target_day_idx, {}).get(target_slot_key, [])
        moved = 0
        for task in pending_items:
            placed = False
            for it in rows:
                if not str(it.get("text", "")).strip():
                    it["done"] = False
                    it["text"] = task
                    moved += 1
                    placed = True
                    break
            if not placed:
                break
        if moved > 0:
            self.save(data)
        return moved

    def append_daily_log(self, summary, dt_obj=None):
        """Ghi nối tiếp 1 dòng chuẩn mẫu Spec vào `daily_log.md`."""
        now = dt_obj or datetime.now()
        date_s = now.strftime("%d/%m/%Y")
        day_name = summary["day_label"]
        done_c = summary["done_count"]
        tot_c = summary["total_count"]
        pending_s = ", ".join(summary["pending"]) if summary["pending"] else "Không"
        note_s = "; ".join(summary["notes"]) if summary["notes"] else "—"
        line = f"- **[{date_s} - {day_name}]** | Xong: {done_c}/{tot_c} | Tồn: {pending_s} | Ghi chú: {note_s}\n"

        if not os.path.isfile(self.daily_log_path):
            header = "# NHẬT KÝ TỔNG KẾT NGÀY (DAILY LOG)\n> Tự động cập nhật lúc 21:30 mỗi tối khi chạy lệnh `TỔNG KẾT`.\n\n---\n"
            _atomic_write_text(self.daily_log_path, header + line)
        else:
            with open(self.daily_log_path, "a", encoding="utf-8", newline="\n") as f:
                f.write(line)
        return line.strip()


# ==============================================================================
# 2. UI — CỬA SỔ "THỜI KHÓA BIỂU" BÁM SÁT 100% LAYOUT ẢNH MẪU
# ==============================================================================
class WeeklyScheduleWindow:
    """Cửa sổ bảng Thời Khóa Biểu 7 cột x 4 hàng mở từ menu Con Mèo (tách module độc lập)."""

    def __init__(self, pet_app=None, root_dir=None):
        self.pet = pet_app
        self.parent_root = getattr(pet_app, "root", None)
        self.store = WeeklyScheduleStore(root_dir=root_dir)
        self.data = self.store.load()

        self.win = None
        self._save_job = None
        self._cell_widgets = {}  # (day_idx, slot_key, row_idx) -> (btn_chk, entry, var_text)
        self._summary_win = None

    def is_open(self):
        return bool(self.win is not None and self.win.winfo_exists())

    def open(self):
        if self.is_open():
            try:
                self.win.deiconify()
                self.win.lift()
                self.win.focus_force()
            except Exception:
                pass
            return True

        self.data = self.store.load()
        w = tk.Toplevel(self.parent_root) if self.parent_root is not None else tk.Tk()
        w.title("THỜI KHÓA BIỂU")
        w.configure(bg=COLORS["bg"])
        w.minsize(1060, 580)

        sw = max(1080, int(w.winfo_screenwidth()))
        sh = max(620, int(w.winfo_screenheight()))
        ww = min(1240, sw - 60)
        wh = min(690, sh - 80)
        wx = max(16, (sw - ww) // 2)
        wy = max(16, (sh - wh) // 2)
        w.geometry(f"{ww}x{wh}+{wx}+{wy}")
        w.protocol("WM_DELETE_WINDOW", self.close)

        self.win = w
        self._cell_widgets.clear()
        self._build_layout()
        return True

    def _build_layout(self):
        w = self.win
        today_idx = datetime.now().weekday()  # 0=Thứ 2 .. 6=Chủ Nhật

        # Thanh tiêu đề: CHỈ ghi đúng "THỜI KHÓA BIỂU" + nút gọn "TỔNG KẾT" ở góc phải
        top = tk.Frame(w, bg=COLORS["bg"], padx=20, pady=14)
        top.pack(fill=tk.X)

        top.grid_columnconfigure(0, weight=1)
        top.grid_columnconfigure(1, weight=2)
        top.grid_columnconfigure(2, weight=1)

        tk.Label(
            top,
            text="THỜI KHÓA BIỂU",
            bg=COLORS["bg"],
            fg="#F8FAFC",
            font=("Segoe UI", 20, "bold"),
        ).grid(row=0, column=1)

        btn_sum = tk.Button(
            top,
            text="TỔNG KẾT",
            command=self.open_summary_dialog,
            bg=COLORS["btn_accent_bg"],
            fg=COLORS["btn_accent_fg"],
            activebackground="#3D2E1A",
            activeforeground="#FDE68A",
            relief=tk.FLAT,
            bd=0,
            highlightthickness=1,
            highlightbackground=COLORS["sum_border"],
            font=("Segoe UI", 9, "bold"),
            padx=14,
            pady=5,
            cursor="hand2",
        )
        btn_sum.grid(row=0, column=2, sticky="e")

        # Lưới chính: 1 cột khung giờ + 7 cột thứ (Thứ 2 -> Chủ Nhật)
        grid = tk.Frame(w, bg=COLORS["bg"], padx=18, pady=4)
        grid.pack(fill=tk.BOTH, expand=True)

        grid.grid_columnconfigure(0, weight=0, minsize=108)
        for d_idx in range(7):
            grid.grid_columnconfigure(d_idx + 1, weight=1, uniform="daycol")

        # Hàng 0: Tiêu đề 7 ngày
        for d_idx, (day_upper, _day_nice) in enumerate(DAYS):
            bd_col = COLORS["cell_today_border"] if d_idx == today_idx else COLORS["header_border"]
            hdr = tk.Frame(
                grid,
                bg=COLORS["header_bg"],
                highlightthickness=1,
                highlightbackground=bd_col,
                padx=6,
                pady=7,
            )
            hdr.grid(row=0, column=d_idx + 1, sticky="ew", padx=4, pady=(0, 8))
            tk.Label(
                hdr,
                text=day_upper,
                bg=COLORS["header_bg"],
                fg="#F8FAFC",
                font=("Segoe UI", 10, "bold"),
            ).pack()

        # Hàng 1..4: SÁNG, CHIỀU, TỐI, TỔNG KẾT
        for s_row_idx, slot in enumerate(SLOTS, start=1):
            is_sum = slot["is_summary"]
            grid.grid_rowconfigure(s_row_idx, weight=3 if is_sum else 4)

            card_bg = COLORS["sum_bg"] if is_sum else COLORS["cell_bg"]
            card_bd = COLORS["sum_border"] if is_sum else COLORS["cell_border"]
            lbl_fg = COLORS["sum_fg"] if is_sum else "#F8FAFC"
            time_fg = COLORS["sum_time_fg"] if is_sum else COLORS["time_fg"]

            # Ô tên buổi bên trái
            left_card = tk.Frame(
                grid,
                bg=card_bg,
                highlightthickness=1,
                highlightbackground=card_bd,
                padx=8,
                pady=10,
            )
            left_card.grid(row=s_row_idx, column=0, sticky="nsew", padx=(0, 6), pady=5)
            inner_left = tk.Frame(left_card, bg=card_bg)
            inner_left.place(relx=0.5, rely=0.5, anchor="center")
            tk.Label(
                inner_left,
                text=slot["label"],
                bg=card_bg,
                fg=lbl_fg,
                font=("Segoe UI", 10, "bold"),
            ).pack()
            tk.Label(
                inner_left,
                text=slot["time"],
                bg=card_bg,
                fg=time_fg,
                font=("Segoe UI", 8, "bold"),
            ).pack(pady=(2, 0))

            # 7 ô checklist cho 7 ngày
            for d_idx in range(7):
                cell_bd = (
                    COLORS["sum_border"]
                    if is_sum
                    else (COLORS["cell_today_border"] if d_idx == today_idx else COLORS["cell_border"])
                )
                cell = tk.Frame(
                    grid,
                    bg=card_bg,
                    highlightthickness=1,
                    highlightbackground=cell_bd,
                    padx=7,
                    pady=6,
                )
                cell.grid(row=s_row_idx, column=d_idx + 1, sticky="nsew", padx=4, pady=5)

                items = self.data[d_idx][slot["key"]]
                for r_idx in range(slot["rows"]):
                    item = items[r_idx]
                    row_fr = tk.Frame(cell, bg=card_bg)
                    row_fr.pack(fill=tk.X, expand=True, pady=2)

                    done = bool(item.get("done", False))
                    chk_fg = (COLORS["sum_fg"] if is_sum else COLORS["check_done_fg"]) if done else (COLORS["sum_fg"] if is_sum else COLORS["check_fg"])
                    btn_chk = tk.Label(
                        row_fr,
                        text="☑" if done else "☐",
                        bg=card_bg,
                        fg=chk_fg,
                        font=("Segoe UI Symbol", 10),
                        cursor="hand2",
                        width=2,
                    )
                    btn_chk.pack(side=tk.LEFT, padx=(0, 3))

                    entry_wrap = tk.Frame(row_fr, bg=card_bg)
                    entry_wrap.pack(side=tk.LEFT, fill=tk.X, expand=True)

                    var = tk.StringVar(value=item.get("text", ""))
                    ent_fg = COLORS["text_done_fg"] if done else (COLORS["sum_fg"] if is_sum else COLORS["text_fg"])
                    ent = tk.Entry(
                        entry_wrap,
                        textvariable=var,
                        bg=card_bg,
                        fg=ent_fg,
                        insertbackground="#38BDF8" if not is_sum else COLORS["sum_fg"],
                        relief=tk.FLAT,
                        bd=0,
                        highlightthickness=0,
                        font=("Segoe UI", 9, "overstrike" if done else "normal"),
                    )
                    ent.pack(fill=tk.X)

                    tk.Frame(
                        entry_wrap,
                        bg=COLORS["sum_line"] if is_sum else COLORS["line_dot"],
                        height=1,
                    ).pack(fill=tk.X, pady=(1, 0))

                    key = (d_idx, slot["key"], r_idx)
                    self._cell_widgets[key] = (btn_chk, ent, var, is_sum)
                    btn_chk.bind("<Button-1>", lambda _e, k=key: self._toggle_check(k))
                    var.trace_add("write", lambda *_a, k=key: self._on_text_change(k))

    def _toggle_check(self, key):
        d_idx, sk, r_idx = key
        item = self.data[d_idx][sk][r_idx]
        item["done"] = not bool(item.get("done", False))
        done = item["done"]

        btn_chk, ent, _var, is_sum = self._cell_widgets[key]
        chk_fg = (COLORS["sum_fg"] if is_sum else COLORS["check_done_fg"]) if done else (COLORS["sum_fg"] if is_sum else COLORS["check_fg"])
        ent_fg = COLORS["text_done_fg"] if done else (COLORS["sum_fg"] if is_sum else COLORS["text_fg"])
        btn_chk.configure(text="☑" if done else "☐", fg=chk_fg)
        ent.configure(fg=ent_fg, font=("Segoe UI", 9, "overstrike" if done else "normal"))
        self._schedule_save()

    def _on_text_change(self, key):
        d_idx, sk, r_idx = key
        _btn, _ent, var, _is_sum = self._cell_widgets[key]
        self.data[d_idx][sk][r_idx]["text"] = var.get()
        self._schedule_save()

    def _schedule_save(self):
        if self._save_job is not None and self.win is not None:
            try:
                self.win.after_cancel(self._save_job)
            except Exception:
                pass
        if self.win is not None and self.win.winfo_exists():
            self._save_job = self.win.after(350, self._flush_save)

    def _flush_save(self):
        self._save_job = None
        try:
            self.store.save(self.data)
        except Exception as exc:
            print(f"[SCHEDULE] Auto-save error: {exc}", flush=True)

    def open_summary_dialog(self):
        """Thống kê nhanh tối đa 6 dòng cho hôm nay, ghi `daily_log.md` và đề xuất 1 phương án dồn việc tồn (chờ duyệt)."""
        self._flush_save()
        day_idx = datetime.now().weekday()
        summary = self.store.summarize_day(self.data, day_idx)
        log_line = self.store.append_daily_log(summary)

        if self._summary_win is not None and self._summary_win.winfo_exists():
            try:
                self._summary_win.destroy()
            except Exception:
                pass

        dlg = tk.Toplevel(self.win)
        dlg.title("TỔNG KẾT")
        dlg.configure(bg=COLORS["bg"])
        dlg.resizable(False, False)
        dlg.transient(self.win)
        self._summary_win = dlg

        fr = tk.Frame(dlg, bg=COLORS["bg"], padx=18, pady=14)
        fr.pack(fill=tk.BOTH, expand=True)

        done_txt = ", ".join(summary["done"]) if summary["done"] else "Chưa có"
        pend_txt = ", ".join(summary["pending"]) if summary["pending"] else "Không có"

        lines = [
            f"Tỷ lệ hoàn thành ({summary['day_label']}): {summary['done_count']}/{summary['total_count']} ({summary['pct']}%)",
            f"Việc đã xong: {done_txt}",
            f"Việc chưa xong: {pend_txt}",
        ]
        sug = summary["suggestion"]
        if sug is not None:
            t_day, t_slot, _empties = sug
            lines.append(f"Đề xuất dồn việc tồn: {DAYS[t_day][1]} — {SLOT_BY_KEY[t_slot]['header']}")
        else:
            lines.append("Đề xuất dồn việc tồn: Không cần dồn" if not summary["pending"] else "Đề xuất dồn việc tồn: Chưa còn ô trống trong tuần")
        lines.append(f"Đã lưu daily_log.md: {log_line}")

        tk.Label(
            fr,
            text="\n".join(lines[:6]),
            bg=COLORS["bg"],
            fg=COLORS["text_fg"],
            justify=tk.LEFT,
            wraplength=520,
            font=("Segoe UI", 10),
        ).pack(anchor="w")

        btn_row = tk.Frame(fr, bg=COLORS["bg"])
        btn_row.pack(fill=tk.X, pady=(12, 0))

        if sug is not None and summary["pending"]:
            t_day, t_slot, _empties = sug

            def _approve_move():
                moved = self.store.apply_rollover(self.data, summary["pending"], t_day, t_slot)
                if moved > 0:
                    self._refresh_cells_from_data()
                dlg.destroy()

            tk.Button(
                btn_row,
                text="Duyệt dồn việc tồn",
                command=_approve_move,
                bg=COLORS["btn_accent_bg"],
                fg=COLORS["btn_accent_fg"],
                relief=tk.FLAT,
                highlightthickness=1,
                highlightbackground=COLORS["sum_border"],
                font=("Segoe UI", 9, "bold"),
                padx=12,
                pady=4,
                cursor="hand2",
            ).pack(side=tk.LEFT)

        tk.Button(
            btn_row,
            text="Đóng",
            command=dlg.destroy,
            bg=COLORS["btn_bg"],
            fg=COLORS["btn_fg"],
            relief=tk.FLAT,
            font=("Segoe UI", 9),
            padx=12,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        dlg.update_idletasks()
        if self.win is not None:
            px = self.win.winfo_x() + max(20, (self.win.winfo_width() - dlg.winfo_reqwidth()) // 2)
            py = self.win.winfo_y() + max(20, (self.win.winfo_height() - dlg.winfo_reqheight()) // 2)
            dlg.geometry(f"+{px}+{py}")

    def _refresh_cells_from_data(self):
        for key, (btn_chk, ent, var, is_sum) in self._cell_widgets.items():
            d_idx, sk, r_idx = key
            item = self.data[d_idx][sk][r_idx]
            done = bool(item.get("done", False))
            if var.get() != item.get("text", ""):
                var.set(item.get("text", ""))
            chk_fg = (COLORS["sum_fg"] if is_sum else COLORS["check_done_fg"]) if done else (COLORS["sum_fg"] if is_sum else COLORS["check_fg"])
            ent_fg = COLORS["text_done_fg"] if done else (COLORS["sum_fg"] if is_sum else COLORS["text_fg"])
            btn_chk.configure(text="☑" if done else "☐", fg=chk_fg)
            ent.configure(fg=ent_fg, font=("Segoe UI", 9, "overstrike" if done else "normal"))

    def close(self):
        self._flush_save()
        if self._summary_win is not None:
            try:
                self._summary_win.destroy()
            except Exception:
                pass
            self._summary_win = None
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None
        self._cell_widgets.clear()

    def destroy(self):
        self.close()
