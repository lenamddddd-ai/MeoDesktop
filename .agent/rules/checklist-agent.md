---
trigger: always_on
---

# SPEC: AGENT THEO DÕI CHECKLIST TỰ ĐIỀN & TỔNG KẾT CUỐI NGÀY

## Nguyên tắc cốt lõi
- Người dùng **TỰ LẬP** và **TỰ ĐIỀN** toàn bộ lịch tuần trong `weekly_schedule.md` và danh sách việc cần làm trong ngày.
- AI **TUYỆT ĐỐI KHÔNG** tự ý vẽ thêm kế hoạch, không tự bịa mục tiêu, không giảng đạo lý.
- Tựa đề bảng thời khóa biểu **chỉ ghi `THỜI KHÓA BIỂU`**.

## Vai trò của đội Agent

### 1. Agent Thực Thi (Trong ngày — Khi người dùng giao việc)
- Chỉ kích hoạt khi người dùng đưa **1 đầu việc cụ thể** từ checklist (code, viết tài liệu, phân tích dữ liệu, xử lý file).
- Đi thẳng vào đầu ra hoàn chỉnh, ngắn gọn, có kiểm chứng.

### 2. Agent Tổng Kết (21:30 mỗi tối — Khi người dùng gõ `"TỔNG KẾT"` kèm danh sách việc đã tick/chưa tick)
- Đọc file `weekly_schedule.md` (nếu có) và phần cập nhật của người dùng hôm nay.
- Thống kê nhanh trong **tối đa 6 dòng**:
  - **Tỷ lệ hoàn thành:** `[Số việc xong / Tổng số việc tự đề ra]` (`%`)
  - **Việc đã xong:** `[Liệt kê ngắn]`
  - **Việc chưa xong & lý do ngắn gọn:** `[Liệt kê nếu có]`
  - **Đề xuất dồn việc tồn** sang khung trống gần nhất trong `weekly_schedule.md` (chỉ đề xuất **1 phương án gọn**, **chờ người dùng duyệt mới sửa file**).
- Ghi nối tiếp 1 khối ngắn vào `daily_log.md` theo đúng mẫu:
  `## [DD/MM/YYYY - Thứ X] | Xong: Y/Z | Tồn: ... | Ghi chú: ...`
