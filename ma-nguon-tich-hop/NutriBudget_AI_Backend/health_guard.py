"""[TV4] Người dùng nói mình có bệnh lý hoặc đang mang thai.

Engine chỉ ràng buộc tiền, năng lượng, đạm, tinh bột, chất béo; không có giới hạn đường huyết, muối, purin...
Vì vậy app không được lập thực đơn như bình thường mà không nói gì: câu đầu tiên thì giải thích và không lập thực đơn,
các thực đơn sau trong cùng phiên luôn kèm lời nhắc.
"""
import re
from typing import Any, Dict, List

import nutribudget_engine as engine

# (tên hiển thị, mẫu so trên câu đã bỏ dấu)
_CONDITIONS = [
    ("tiểu đường", r"tieu duong|dai thao duong"),
    ("huyết áp", r"(?:cao|tang|tut|ha) huyet ap|huyet ap (?:cao|thap)|benh huyet ap"),
    ("gút", r"\bgout\b|benh gut\b|bi gut\b"),
    ("bệnh thận", r"(?:benh|suy|soi|viem|chay) (?:cau )?than\b"),
    ("bệnh tim mạch", r"benh tim\b|tim mach|suy tim\b|mach vanh"),
    ("mỡ máu", r"mo mau|mau nhiem mo|mo trong mau|cholesterol cao"),
    ("bệnh gan", r"gan nhiem mo|(?:benh|viem|xo|suy) gan\b"),
    ("bệnh dạ dày", r"(?:dau|viem|loet|benh) da day|trao nguoc"),
    ("ung thư", r"ung thu"),
]
# "bầu", "thai" bỏ dấu dễ nhầm với món canh bầu, món Thái nên chỉ nhận cụm rõ nghĩa
_PREGNANT = r"\b(?:mang thai|có thai|có bầu|bà bầu|mang bầu|đang bầu|cho con bú)\b"
_NEGATED = r"\b(?:khong|chua|ko|hong|chang)(?: he| co| bi| mac| phai)*(?: benh)?\s*$"


def extract(text: str) -> Dict[str, List[str]]:
    """Trả {'found': [...], 'removed': [...]}; 'mình không bị tiểu đường' nằm ở removed."""
    t = engine.normalize_vi(text)
    found, removed = [], []
    for label, pattern in _CONDITIONS:
        m = re.search(pattern, t)
        if m:
            (removed if re.search(_NEGATED, t[: m.start()]) else found).append(label)
    low = text.lower()
    m = re.search(_PREGNANT, low) or re.search(r"\bmang thai\b", t)
    if m:
        before = engine.normalize_vi(low[: m.start()])
        (removed if re.search(_NEGATED, before) else found).append("thai kỳ")
    return {"found": found, "removed": removed}


def update_state(state: Dict[str, Any], text: str) -> List[str]:
    """Ghi vào phiên, trả danh sách vừa được nhắc tới trong câu này."""
    said = extract(text)
    known = [c for c in (state.get("health_conditions") or []) if c not in said["removed"]]
    state["health_conditions"] = known + [c for c in said["found"] if c not in known]
    return said["found"]


def reply(found: List[str]) -> str:
    names = ", ".join(found)
    return (
        f"Bạn có nhắc tới {names}, nên mình chưa lập thực đơn ngay. Mình chỉ tính được chi phí, năng lượng, đạm, "
        "tinh bột và chất béo, chưa kiểm tra được đường huyết, lượng muối hay các yêu cầu riêng của từng tình trạng sức khỏe. "
        "Bạn nên hỏi bác sĩ hoặc chuyên gia dinh dưỡng về mức ăn phù hợp trước. "
        "Nếu vẫn muốn xem thực đơn thông thường để tham khảo, bạn nhắn \"Lên thực đơn hôm nay 80k\" nhé."
    )


def menu_note(state: Dict[str, Any], has_menu: bool) -> str:
    known = state.get("health_conditions") or []
    if not has_menu or not known:
        return ""
    return (
        f" Lưu ý: thực đơn này chưa được điều chỉnh cho {', '.join(known)}, chỉ để tham khảo, "
        "bạn nên hỏi bác sĩ trước khi áp dụng."
    )
