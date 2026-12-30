# -*- coding: utf-8 -*-
"""
================================================================================
🔮 TAROT V2 ENGINE — Kiến Trúc AI 2 Pha (Evaluator Gate + Deep Psychological Reader)
  - Thu thập ngữ cảnh ngắn với placeholder động theo từng chủ đề.
  - Hỗ trợ bốc bổ sung đa lượt (3 / 6 / 9 lá, tối đa 3 lượt — ở Lượt 3 ép READY).
  - Pha 1 (Evaluator Gate): trả JSON chuẩn {"status": "READY"|"NEED_MORE", "reason": "..."},
    tự bóc markdown fence và fallback an toàn sang READY nếu lỗi parse.
  - Pha 2 (Deep Psychological Reader): luận đa chiều sắc gọn 180–250 từ theo đúng 3 mục:
      1. Đọc vị nút thắt hiện tại
      2. Góc nhìn đa chiều (Từ phía bạn / Từ thực tế-phía đối diện / Điểm mù dễ lệch hướng)
      3. Kết luận & Hướng mở (kèm 1 câu hỏi phản chiếu ngắn)
================================================================================
"""

import json
import random
import re


MAX_CLARIFIER_ROUNDS = 3
CARDS_PER_ROUND = 3

TOPIC_PLACEHOLDERS = {
    "tình duyên": "Tình trạng hiện tại (độc thân / mập mờ / đang yêu) và 1 điều khiến bạn lấn cấn nhất lúc này?",
    "người yêu tương lai": "Bạn đang mong tìm kiểu kết nối nào và điều gì khiến bạn còn dè dặt khi mở lòng?",
    "học tập / sự nghiệp": "Bạn đang đứng trước lựa chọn, mục tiêu hay áp lực cụ thể nào trong học tập/công việc?",
    "tài lộc": "Bạn đang phân vân về khoản thu/chi, kế hoạch tài chính hay quyết định đầu tư nào?",
    "tình bạn": "Có mối quan hệ bạn bè hay tình huống giao tiếp cụ thể nào đang làm bạn suy nghĩ?",
    "gia đình": "Điều gì trong không khí gia đình hoặc kỳ vọng từ người thân đang khiến bạn bận tâm?",
    "tổng quan": "Bối cảnh hiện tại của bạn ra sao và 1 điều bạn muốn nhìn rõ nhất lúc này là gì?",
}


def get_topic_placeholder(topic):
    """Trả về gợi ý placeholder động theo từng chủ đề Tarot."""
    clean = str(topic or "").replace("🤝", "").strip().lower()
    for key, hint in TOPIC_PLACEHOLDERS.items():
        if key in clean or clean in key:
            return hint
    return TOPIC_PLACEHOLDERS["tổng quan"]


def draw_round_cards(deck, already_drawn_names=None, count=CARDS_PER_ROUND):
    """Rút `count` lá mới từ bộ bài (random.SystemRandom), đảm bảo không trùng các lá đã bốc ở lượt trước."""
    sys_rng = random.SystemRandom()
    used = set(already_drawn_names or ())
    pool = [c for c in deck if c[0] not in used]
    if len(pool) < count:
        pool = list(deck)
    picked = sys_rng.sample(pool, min(count, len(pool)))
    drawn = []
    for name, kw_up, kw_rev in picked:
        orient = sys_rng.choice(("Xuôi", "Ngược"))
        kw = kw_up if orient == "Xuôi" else kw_rev
        drawn.append({"name": name, "orientation": orient, "keywords": kw})
    return drawn


def format_rounds_cards_summary(rounds_cards):
    """Định dạng danh sách bài đã bốc theo từng lượt (Lượt 1 / Lượt 2 / Lượt 3) gọn gàng."""
    lines = []
    for r_idx, cards in enumerate(rounds_cards, start=1):
        tag = f"Lượt {r_idx}" if r_idx == 1 else f"Lượt {r_idx} (bổ trợ)"
        c_str = ", ".join(f"{c['name']} ({c['orientation']})" for c in cards)
        lines.append(f"{tag}: {c_str}")
    return "\n".join(lines)


def build_phase1_evaluator_prompt(topic, user_context, round_num, rounds_cards):
    """
    Pha 1 — Evaluator Gate:
    Trả về (system_instruction, user_prompt) yêu cầu AI trả JSON chuẩn `{"status": "READY"|"NEED_MORE", "reason": "..."}`.
    """
    sys_inst = (
        "Bạn là bộ thẩm định tín hiệu Tarot (Evaluator Gate). Nhiệm vụ DUY NHẤT của bạn là đánh giá xem cụm bài đã bốc "
        "đã đủ dữ kiện để luận ra nút thắt chính và hướng giải quyết hay chưa.\n"
        "QUY TẮC BẮT BUỘC:\n"
        "- CHỈ trả về DUY NHẤT 1 đối tượng JSON hợp lệ, KHÔNG kèm giải thích ngoài JSON:\n"
        '  {"status": "READY", "reason": ""}\n'
        "  HOẶC\n"
        '  {"status": "NEED_MORE", "reason": "<1 câu tiếng Việt ngắn dưới 25 từ nêu rõ điểm mâu thuẫn/thiếu dữ kiện cần bốc thêm 3 lá>"}\n'
        "- Nếu round >= 3: BẮT BUỘC trả {\"status\": \"READY\", \"reason\": \"\"}.\n"
        "- KHÔNG spam NEED_MORE cho mọi lượt bốc. Ưu tiên trả READY nếu 3 lá (hoặc 6 lá) đã đủ mạch lạc để chỉ ra nút thắt và hướng mở.\n"
        "- Chỉ trả NEED_MORE khi rơi vào trường hợp đặc biệt thực sự: ngữ cảnh người dùng bỏ trống/quá mơ hồ KẾT HỢP 3 lá tạo thế giằng co/mâu thuẫn mạnh chưa rõ nguyên nhân hay kết quả, hoặc toàn lá mang tính ẩn/ngược cần thêm 3 lá làm rõ."
    )

    flat_cards = []
    for r_idx, cards in enumerate(rounds_cards, start=1):
        for c in cards:
            flat_cards.append({
                "round": r_idx,
                "name": c["name"],
                "orientation": c["orientation"],
                "keywords": c.get("keywords", ""),
            })

    payload = {
        "topic": str(topic or "Tổng quan").strip(),
        "user_context": str(user_context or "").strip() or "(Người dùng bỏ qua, ít dữ kiện)",
        "round": int(round_num),
        "max_rounds": MAX_CLARIFIER_ROUNDS,
        "cards_drawn": flat_cards,
    }
    user_prompt = (
        "Hãy thẩm định dữ liệu trải bài sau và trả về đúng 1 JSON object theo quy định:\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    return sys_inst, user_prompt


def parse_evaluator_json(raw_text, round_num=1):
    """
    Làm sạch markdown fence (```json ... ```) và parse kết quả Pha 1.
    An toàn tuyệt đối: nếu round_num >= 3 hoặc lỗi parse -> fallback ngay sang READY để không bao giờ treo UI.
    """
    if int(round_num) >= MAX_CLARIFIER_ROUNDS:
        return {"status": "READY", "reason": ""}

    txt = str(raw_text or "").strip()
    if not txt:
        return {"status": "READY", "reason": ""}

    # Gỡ markdown code fence nếu AI vô tình bọc ```json ... ```
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.IGNORECASE | re.DOTALL)
    if fence:
        candidate = fence.group(1).strip()
    else:
        m_obj = re.search(r"\{.*\}", txt, flags=re.DOTALL)
        candidate = m_obj.group(0).strip() if m_obj else txt

    try:
        obj = json.loads(candidate)
        if not isinstance(obj, dict):
            return {"status": "READY", "reason": ""}
        status = str(obj.get("status", "READY") or "READY").strip().upper()
        reason = str(obj.get("reason", "") or "").strip()
        if status == "NEED_MORE":
            # Giữ câu lý do gọn dưới ~25 từ
            words = reason.split()
            if len(words) > 28:
                reason = " ".join(words[:25]).rstrip(".,;:") + "."
            if not reason:
                reason = "Tín hiệu bài đang giằng co, cần bốc thêm 3 lá để làm rõ nút thắt."
            return {"status": "NEED_MORE", "reason": reason}
        return {"status": "READY", "reason": ""}
    except Exception:
        return {"status": "READY", "reason": ""}


def build_phase2_reader_prompt(topic, user_context, rounds_cards, user_name="bạn", extra_no_latex_rule=""):
    """
    Pha 2 — Deep Psychological Reader (Luận Tinh Tế & Đa Chiều):
    - Cấm lan man & sách giáo khoa, toàn bài 180–250 từ.
    - Đúng 3 mục:
        1. Đọc vị nút thắt hiện tại
        2. Góc nhìn đa chiều (Từ phía bạn / Từ thực tế - phía đối diện / Điểm mù dễ lệch hướng)
        3. Kết luận & Hướng mở (kèm 1 câu hỏi phản chiếu ngắn)
    """
    topic_clean = str(topic or "Tổng quan").replace("🤝", "").strip()
    ctx_clean = str(user_context or "").strip()
    uname = str(user_name or "").strip() or "bạn"

    sys_inst = (
        "Bạn là một Deep Psychological Tarot Reader sắc sảo, tinh tế và thực tế.\n"
        "NGUYÊN TẮC BẮT BUỘC:\n"
        "1. CẤM LAN MAN & CẤM SÁCH GIÁO KHOA: Tuyệt đối KHÔNG giải thích định nghĩa từng lá bài theo kiểu "
        "'Lá X tượng trưng cho...', KHÔNG viết lời mở đầu khách sáo hay văn mẫu sáo rỗng.\n"
        "2. ĐỘ DÀI CHUẨN: Toàn bộ bài luận giải gói gọn trong khoảng 180–250 từ, súc tích, đánh trúng trọng tâm.\n"
        "3. ĐỌC VỊ HIỆN TẠI: Đan xen tự nhiên tên các lá bài (đặc biệt là mạch liên kết giữa Lượt 1 và các lượt bốc bổ trợ nếu có) "
        f"với đúng bối cảnh mà {uname} vừa chia sẻ để gọi tên trúng cảm xúc chưa thành lời.\n"
        "4. CẤU TRÚC ĐA CHIỀU BẮT BUỘC (chữ thuần sạch, KHÔNG dùng ###, **, --- hay LaTeX; giữ đúng 3 tiêu đề mục):\n"
        "1. Đọc vị nút thắt hiện tại\n"
        "(2–3 câu đi thẳng vào trạng thái tâm lý hoặc mâu thuẫn cốt lõi ngay lúc này.)\n\n"
        "2. Góc nhìn đa chiều\n"
        "- Từ phía bạn: (1–2 câu về động lực hoặc nỗi lo ngầm đang chi phối cách bạn phản ứng.)\n"
        "- Từ thực tế / phía đối diện: (1–2 câu về tín hiệu khách quan hoặc góc nhìn từ bên ngoài mà bài đang phản ánh.)\n"
        "- Điểm mù dễ lệch hướng: (1–2 câu về rủi ro hoặc điều bạn đang vô thức né tránh.)\n\n"
        "3. Kết luận & Hướng mở\n"
        "(2 câu chốt thực tế, không phán số mệnh tuyệt đối; khép lại bằng ĐÚNG 1 câu hỏi phản chiếu ngắn để người xem tự kiểm chứng quyết định của mình.)\n"
        + str(extra_no_latex_rule or "")
    )

    rounds_lines = []
    for r_idx, cards in enumerate(rounds_cards, start=1):
        role_note = "Lượt 1 (bức tranh chính)" if r_idx == 1 else f"Lượt {r_idx} (3 lá bốc bổ sung làm rõ)"
        rounds_lines.append(f"[{role_note}]")
        for c_i, c in enumerate(cards, start=1):
            rounds_lines.append(f"- Lá {c_i}: {c['name']} ({c['orientation']}) | Từ khóa: {c.get('keywords', '')}")

    ctx_block = ctx_clean if ctx_clean else "(Người xem bỏ qua phần mô tả bối cảnh — hãy đọc thẳng từ sự giao thoa giữa các lá bài và chủ đề.)"
    user_prompt = (
        f"Người xem: {uname}\n"
        f"Chủ đề: {topic_clean}\n"
        f"Bối cảnh người xem chia sẻ: {ctx_block}\n"
        f"Tổng số lá đã bốc ({sum(len(r) for r in rounds_cards)} lá / {len(rounds_cards)} lượt):\n"
        + "\n".join(rounds_lines)
        + "\n\nHãy viết bài luận giải đa chiều đúng 3 mục, sắc gọn 180–250 từ."
    )
    return sys_inst, user_prompt


def clean_tarot_reading_text(raw_text):
    """Làm sạch markdown thừa (###, **, ---) để hiển thị chữ thuần gọn đẹp trong cửa sổ Tarot."""
    txt = str(raw_text or "").strip()
    txt = re.sub(r"(?m)^\s*#{1,6}\s*", "", txt)
    txt = re.sub(r"(?m)^\s*-{3,}\s*$", "", txt)
    txt = txt.replace("**", "").replace("__", "")
    return re.sub(r"\n{3,}", "\n\n", txt).strip()
