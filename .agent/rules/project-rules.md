---
trigger: always_on
---

# CON MÈO — PROJECT SPEC & AI OPERATING RULES

> **CHỈ THỊ BẮT BUỘC CHO MỌI AI AGENT:** Đọc và tuân thủ toàn bộ quy tắc dưới đây trước khi phân tích, sửa đổi hoặc tạo mới bất kỳ dòng code nào. Mọi đầu ra vi phạm mục **TUYỆT ĐỐI TRÁNH** sẽ bị từ chối.

---

## 1. Mục Tiêu & Phạm Vi Dự Án
- **Bản chất:** Trợ lý desktop chạy nền bằng Python (`UpdateLayeredWindow`), ưu tiên tuyệt đối **tốc độ, gọn nhẹ và hiệu quả thực thi**.
- **Thành phần cốt lõi được phép tồn tại:**
  1. **Core Assistant & Agent Hub:** Lõi nhân vật Con Mèo (1 giao diện mặc định duy nhất), kéo thả, lưu vị trí, điều phối tác vụ AI chạy nền.
  2. **Standalone Music Module (`🎵 Âm Nhạc`):** Module giải trí độc lập duy nhất, không phụ thuộc theme.
- **Phạm vi đã loại bỏ vĩnh viễn:** Không xây dựng lại hệ thống Theme, Study Widgets, Dark Mode Web hay các thành phần trang trí thừa.

---

## 2. NHỮNG VIỆC AI BẮT BUỘC PHẢI LÀM (DO'S)

### 2.1. Làm đúng bản thiết kế có sẵn (Blueprint-First)
- Chỉ triển khai **đúng 100%** theo Spec, cấu trúc, hoặc ảnh mẫu do người dùng cung cấp.
- Khi cần tài nguyên hình ảnh, icon, GIF hoặc layout: **chỉ nạp từ file có sẵn trong `assets/` hoặc file người dùng đưa**. Nếu file chưa tồn tại, tạo đúng đường dẫn chờ (placeholder tối giản) và báo rõ tên file + kích thước cần bỏ vào.

### 2.2. Lập kế hoạch trước khi sửa code (Plan-Before-Edit)
- Với mọi tác vụ chạm từ **2 file trở lên** hoặc đổi kiến trúc, bắt buộc in kế hoạch ngắn gọn gồm:
  1. Danh sách file sẽ sửa/tạo.
  2. Logic thay đổi chính.
  3. Rủi ro ảnh hưởng đến module khác.
- Chốt gọn rồi mới thực thi, sửa đúng đoạn cần sửa (surgical edit).

### 2.3. Tách module độc lập (Clean & Modular)
- Tách riêng phần xử lý logic/AI (backend/worker) khỏi phần hiển thị overlay (UI).
- Không dùng biến toàn cục dính chéo giữa các module. Xóa hoặc tắt một module không được làm crash phần còn lại.

### 2.4. Tự nghiệm thu trước khi báo xong (Definition of Done)
Trước khi kết thúc bất kỳ lượt làm việc nào, AI **phải tự kiểm tra**:
- Chạy `python -m py_compile` cho toàn bộ file `.py` liên quan (bắt buộc 0 lỗi cú pháp).
- Kiểm tra không còn import chết, biến rác hoặc key config thừa.
- Báo cáo kết quả ngắn gọn dưới 5 dòng + 1 dòng log xác nhận `[QA ...]`.

---

## 3. NHỮNG VIỆC AI TUYỆT ĐỐI TRÁNH (DON'TS)

- **CẤM TỰ VẼ / TỰ CHẾ HÌNH ẢNH & UI:** Tuyệt đối không tự dùng PIL/Canvas/SVG vẽ nhân vật, icon, hiệu ứng rườm rà hay tự bịa bố cục giao diện khi không được yêu cầu rõ. Mọi đồ họa phải bám sát bản mẫu hoặc dùng asset có sẵn.
- **CẤM "TIỆN TAY LÀM THÊM" (No Scope Creep):** Không tự ý thêm tính năng phụ, nút bấm mới, phím tắt mới, popup thông báo hay màu mè ngoài bản Spec.
- **CẤM TỰ Ý REFACTOR CODE ĐANG CHẠY ỔN:** Không viết lại cả file, không đổi tên hàm/file/config cũ nếu tác vụ hiện tại không yêu cầu.
- **CẤM ĐOÁN MÒ KHI THIẾU THÔNG TIN:** Nếu thiếu file mẫu, thiếu thông số, hoặc thấy Spec mâu thuẫn với code hiện tại → **dừng lại và hỏi tối đa 1–2 câu trực diện**, không tự bịa giải pháp rồi sửa bừa.
- **CẤM CÀI THƯ VIỆN NẶNG TÙY TIỆN:** Không tự ý thêm dependency nặng (PyQt, Electron, framework lớn...) khi chưa được người dùng duyệt.
- **CẤM TRẢ LỜI DÀI DÒNG / VĂN MẪU:** Không giải thích lý thuyết dài lê thê, không tự khen code, chỉ tập trung vào kết quả thực thi và kiểm chứng.

---

## 4. Quy Trình Phối Hợp "Đội Quân AI"
Mỗi tính năng mới đi theo đúng 3 khâu tách biệt:
1. **Architect (Lên Spec):** Chốt rõ Input → Output → Ràng buộc → Tiêu chí nghiệm thu (không viết code vội).
2. **Executor (Antigravity / Coding Agent):** Đọc bộ luật này + bản Spec → Thực thi chính xác từng gạch đầu dòng → Chạy kiểm chứng.
3. **Critic / QA (Rà lỗi):** Đối chiếu code thực tế với Spec, bóc lỗi logic/hiệu năng/vi phạm luật ở Mục 3 rồi ép sửa dứt điểm.

---

## 5. Quy Trình Tổng Kết Cuối Ngày
- **Trigger:** Khi người dùng nhắn `TỔNG KẾT` (kèm danh sách việc đã làm/chưa làm trong ngày, hoặc sau khi người dùng đã tick `[x]` trong `weekly_schedule.md`).
- **Quy tắc bắt buộc:**
  - Không tự lập kế hoạch thay người dùng; chỉ đối chiếu dựa trên `weekly_schedule.md` và cập nhật thực tế của ngày hôm đó.
  - Trả lời tối đa 6 dòng gồm: Tỷ lệ hoàn thành (`X/Y`), Việc đã xong, Việc tồn & lý do ngắn gọn, và 1 gợi ý dồn việc tồn sang ô trống gần nhất trong `weekly_schedule.md` (chỉ sửa `weekly_schedule.md` khi người dùng đồng ý).
  - Ghi nối tiếp 1 dòng vào cuối `daily_log.md` theo định dạng:
    `- **[DD/MM/YYYY - Thứ X]** | Xong: Y/Z | Tồn: [tên việc hoặc Không] | Ghi chú: [ngắn gọn]`
