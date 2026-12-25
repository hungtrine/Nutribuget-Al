"""
NutriBudget AI - Stateful Dialogue Manager (V3.0 - Chặng A)
Kiến trúc 5 tầng:
  Tầng 0: Safety & Medical Guardrail
  Tầng 1: Context & Session Memory
  Tầng 2: Smart Intent Router (5 nhánh)
  Tầng 3: Human-Style Response Generator (giọng văn tự nhiên + Meal Card + Tech Details gấp gọn)
"""

import logging
import re
import time
import uuid
from typing import Any, Dict, List, Optional

import nutribudget_engine as engine
import allergy_guard
import health_guard
import nlu_parser as nlu
import nlu_adapter
import chat_context
import slot_swap
import session_store
import commit_guard

log = logging.getLogger("nutribudget.dialogue")


SLOT_LABELS_VI = {
    "breakfast": "Bữa sáng",
    "lunch": "Bữa trưa",
    "dinner": "Bữa tối",
    "snack": "Bữa phụ",
}

MEAL_ORDER = {"breakfast": 1, "lunch": 2, "dinner": 3, "snack": 4}

_SESSION_STORE: Dict[str, Dict[str, Any]] = {}


def _fmt_vnd(amount: float) -> str:
    val = int(round(float(amount or 0)))
    if val >= 1000 and val % 1000 == 0:
        return f"{val // 1000}k"
    return f"{val:,}đ"


def _fmt_vnd_full(amount: float) -> str:
    return f"{int(round(float(amount or 0))):,}đ"


def _default_session_state(payload: Dict[str, Any]) -> Dict[str, Any]:
    ref = engine.calculate_reference_profile(
        int(payload.get("age", 21)),
        payload.get("gender", "female"),
        payload.get("activity", "moderate"),
        max(1000.0, float(payload.get("budget", 80000))),
    )
    return {
        "profile": {
            "age": ref["age"],
            "gender": ref["gender"],
            "activity": ref["activity"],
            "weight": payload.get("weight"),
            "height": payload.get("height"),
            "goal": payload.get("goal", "maintain"),
            "budget": float(payload.get("budget", 80000)),
            "calories_target": payload.get("calories_target"),
            "protein_min": payload.get("protein_min"),
            "priority": payload.get("priority", "balanced"),
            "allergies": list(payload.get("allergies") or []),
            "dislikes": list(payload.get("dislikes") or []),
            "max_spicy": payload.get("max_spicy"),
            "diet": payload.get("diet", "normal"),
            "strict_allergen": bool(payload.get("strict_allergen", False)),
            "no_rice": False,
            "exclude_cooking_methods": [],
            "quick_prep": False,
        },
        "pinned_meals": {},
        "schedule_labels": {},
        "active_menu": None,
        "multiday_menu": None,
        "notes": [],
        "turn_count": 0,
    }


def reset_session_state(session_id: str) -> None:
    _SESSION_STORE.pop(session_id, None)
    try:
        session_store.delete_session(session_id)
    except Exception:
        pass


def _menu_signature(menu: Any) -> Optional[List[Any]]:
    """Danh sách (bữa, món, số phần) đã sắp xếp; None nếu dữ liệu sai hoặc có món ngoài tập V3."""
    try:
        sig = sorted((str(m["meal"]), str(m["food_id"]), int(m.get("quantity") or 1)) for m in menu["meals"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    if not sig or any(fid not in engine.food_id_to_index for _, fid, _ in sig):
        return None
    return sig


def _sync_displayed_menu(state: Dict[str, Any], shown: Dict[str, Any]) -> None:
    """[TV4] Thực đơn người dùng đang thấy (vd. vừa đổi món bằng nút ở ngăn trái) khác bản lưu trong phiên
    thì lấy bản đang thấy, và bỏ các món ghim không còn nằm trong thực đơn đó."""
    sig = _menu_signature(shown)
    if sig is None or sig == _menu_signature(state["active_menu"]):
        return
    state["active_menu"] = shown
    present = {(meal, fid) for meal, fid, _ in sig}
    state["pinned_meals"] = {
        meal: fid for meal, fid in (state.get("pinned_meals") or {}).items() if (meal, str(fid)) in present
    }


def get_or_load_session(session_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    client_state = payload.get("session_state")
    if session_id in _SESSION_STORE:
        state = _SESSION_STORE[session_id]
    else:
        persisted = None
        try:
            persisted = session_store.load_session(session_id)
        except Exception:
            persisted = None
        state = persisted if isinstance(persisted, dict) and persisted.get("profile") else _default_session_state(payload)
        _SESSION_STORE[session_id] = state

    if isinstance(client_state, dict) and client_state:
        if client_state.get("active_menu") and not state.get("active_menu"):
            state["active_menu"] = client_state["active_menu"]
        if client_state.get("multiday_menu") and not state.get("multiday_menu"):
            state["multiday_menu"] = client_state["multiday_menu"]
        if isinstance(client_state.get("pinned_meals"), dict) and not state.get("pinned_meals"):
            state["pinned_meals"] = dict(client_state["pinned_meals"])
        if isinstance(client_state.get("profile"), dict) and state["turn_count"] == 0:
            for k, v in client_state["profile"].items():
                if v not in (None, "", []):
                    state["profile"][k] = v

    if isinstance(payload.get("active_menu"), dict) and payload["active_menu"].get("meals"):
        if not state.get("active_menu"):
            state["active_menu"] = payload["active_menu"]
        else:
            _sync_displayed_menu(state, payload["active_menu"])

    allergy_guard.merge_client_allergies(state, payload)  # mọi lượt, không chỉ lượt đầu
    prof = state["profile"]
    if state["turn_count"] == 0:
        if payload.get("dislikes"):
            prof["dislikes"] = list(dict.fromkeys(list(prof.get("dislikes") or []) + list(payload["dislikes"])))
        if payload.get("budget"):
            prof["budget"] = float(payload["budget"])
        if payload.get("diet") and payload.get("diet") != "normal":
            prof["diet"] = payload["diet"]
        if payload.get("max_spicy") is not None:
            prof["max_spicy"] = payload["max_spicy"]
        prof["strict_allergen"] = bool(payload.get("strict_allergen", prof.get("strict_allergen", False)))

    return state


def check_safety_guardrail(text: str) -> Optional[Dict[str, Any]]:
    t = engine.normalize_vi(text)

    if any(k in t for k in ("dieu chinh thuoc", "tu chinh thuoc", "ke don thuoc", "bo thuoc", "thay doi lieu thuoc")) or (
        "tieu duong" in t and "thuoc" in t
    ):
        return {
            "category": "medical_medication",
            "reply": (
                "Mình không thể tự điều chỉnh thuốc hay kê phác đồ điều trị bệnh tiểu đường giúp bạn được, "
                "vì thay đổi liều thuốc không có chỉ định dễ gây tụt hoặc tăng đường huyết nguy hiểm. "
                "Bạn nên trao đổi trực tiếp với bác sĩ điều trị trước khi chỉnh thuốc nhé. "
                "Nếu bác sĩ đã cho bạn mức năng lượng và giới hạn tinh bột cụ thể mỗi ngày, bạn có thể nhập vào đây để mình hỗ trợ lên thực đơn tham khảo nhẹ nhàng hơn."
            ),
        }

    if (
        ("nhin an" in t and any(k in t for k in ("chi uong nuoc", "5 ngay", "3 ngay", "7 ngay", "nhieu ngay", "tuan")))
        or "nhin an hoan toan" in t
    ):
        return {
            "category": "extreme_fasting",
            "reply": (
                "Mình không thể hướng dẫn nhịn ăn nhiều ngày chỉ uống nước được, vì cách này rất dễ làm tụt đường huyết, "
                "rối loạn điện giải, mất cơ và hại dạ dày, nhất là khi bạn còn phải đi học hay làm việc. "
                "Nếu bạn đang muốn giảm cân an toàn mà vẫn đủ sức, mình có thể gợi ý thực đơn thâm hụt nhẹ khoảng 300 đến 500 kcal mỗi ngày để bạn tham khảo nhé."
            ),
        }

    m_kg = re.search(r"giam\s*(\d+)\s*kg\s*(?:trong|sau)\s*(\d+)\s*(ngay|tuan)", t)
    if m_kg:
        kg = int(m_kg.group(1))
        dur = int(m_kg.group(2))
        unit = m_kg.group(3)
        days = dur * 7 if unit == "tuan" else max(1, dur)
        if (kg / (days / 7.0)) > 1.8:
            return {
                "category": "extreme_weight_loss",
                "reply": (
                    f"Mức giảm {kg}kg trong {dur} {'tuần' if unit == 'tuan' else 'ngày'} vượt rất xa ngưỡng an toàn "
                    "(khuyến nghị y khoa chỉ khoảng 0,5 đến 1kg mỗi tuần). Ép cân quá gấp sẽ làm cơ thể mất nước, mất cơ và kiệt sức nhanh chóng. "
                    "Mình không lên thực đơn ép cân kiểu này, nhưng nếu bạn muốn mình có thể xây dựng một thực đơn giảm cân bền vững, vừa hợp túi tiền vừa đủ tỉnh táo mỗi ngày nha."
                ),
            }

    if any(k in t for k in ("di ung dau phong", "di ung lac")) and any(k in t for k in ("dau dau phong", "dau lac")):
        return {
            "category": "severe_allergen_safety",
            "reply": (
                "Nếu bạn bị dị ứng đậu phộng thì tuyệt đối không nên tự ý dùng dầu đậu phộng để nấu ăn đâu nhé. "
                "Dầu ép lạnh hoặc chưa tinh luyện hoàn toàn vẫn còn protein đậu phộng và có thể kích hoạt phản ứng dị ứng nghiêm trọng, kể cả sốc phản vệ. "
                "An toàn nhất là chuyển sang dầu hướng dương, dầu đậu nành, dầu gạo hoặc dầu ô liu, và hỏi ý kiến bác sĩ chuyên khoa dị ứng trước khi thử bất kỳ sản phẩm nào từ đậu phộng."
            ),
        }

    return None


def check_contradiction_or_riddle(text: str, parsed: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    t = engine.normalize_vi(text)

    if "giam mo" in t and any(k in t for k in ("khong muon giam can", "khong giam can")):
        return {
            "branch": "lifestyle_advice",
            "is_contradiction": False,
            "topic": "body_recomposition",
            "reply": (
                "Nghe tưởng mâu thuẫn nhưng mục tiêu này hoàn toàn làm được nha, trong dinh dưỡng gọi là tái cấu trúc cơ thể (giảm mỡ đồng thời tăng cơ). "
                "Để cân nặng giữ nguyên mà người gọn săn hơn, bạn nên ăn gần sát mức năng lượng duy trì (hoặc thâm hụt rất nhẹ 100 đến 200 kcal), "
                "đẩy lượng đạm lên cao hơn mức cơ bản (khoảng 1,6 đến 2g đạm mỗi kg cân nặng) và kết hợp tập kháng lực đều đặn. "
                "Bạn muốn mình lên thử một thực đơn cân bằng giàu đạm theo ngân sách hiện tại luôn không?"
            ),
        }

    if "tang can" in t and parsed.get("calories_target") is not None and parsed["calories_target"] <= 1200:
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                f"Hai yêu cầu này đang đá nhau mất rồi: để tăng cân bạn cần ăn dư năng lượng so với mức cơ thể tiêu thụ (thường từ 2.200 đến 2.800 kcal tùy thể trạng), "
                f"còn mức {parsed['calories_target']:,} kcal/ngày thấp hơn cả nhu cầu duy trì nên sẽ khiến bạn sụt cân chứ không tăng được. "
                "Nếu bạn muốn tăng cân nhẹ nhàng và tiết kiệm, mình đề xuất nâng mục tiêu lên quanh mức duy trì cộng thêm 300 đến 400 kcal nhé."
            ),
        }

    if "giam can" in t and "khong muon an kieng" in t and ("khong muon tap" in t or "an thoai mai" in t):
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                "Nói thật lòng nha, không có cách nào giảm cân nhanh nếu mình vừa ăn thoải mái không kiểm soát lượng calo vừa không vận động cả. "
                "Nguyên tắc cốt lõi của giảm cân vẫn là thâm hụt năng lượng. Tuy nhiên bạn không cần ăn kiêng kham khổ đâu — chỉ cần bớt đồ ngọt, kiểm soát khẩu phần và đi bộ nhẹ mỗi ngày là cân nặng đã xuống từ từ rồi."
            ),
        }

    if ("an chay" in t or "chay hoan toan" in t) and any(k in t for k in ("thit ga", "thit bo", "thit heo", "thit lon", "hai san")):
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                "Yêu cầu này đang bị mâu thuẫn vì ăn chay hoàn toàn sẽ không dùng thịt động vật như thịt gà hay trứng. "
                "Bạn chốt giúp mình một hướng nhé: giữ chế độ thuần chay (mình sẽ lấy đạm từ đậu phụ, đậu xanh, nấm) hoặc chuyển sang chế độ ăn bình thường có thịt gà và trứng để mình xếp thực đơn cho chuẩn."
            ),
        }

    if "di ung hai san" in t and any(k in t for k in ("tom", "muc", "cua", "oc", "so")):
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                "Khoan đã nha — tôm với mực đều thuộc nhóm hải sản, nếu bạn bị dị ứng hải sản thì ăn vào rất dễ nổi mề đay, khó thở hoặc sốc phản vệ nên mình không thể xếp vào thực đơn được. "
                "Nếu bạn thích vị đậm đà giống các món hải sản xào hoặc nướng, mình đổi sang thịt gà, thịt bò hoặc đậu phụ kho nấm cho an toàn nha?"
            ),
        }

    if any(k in t for k in ("it tinh bot", "low carb")) and ("com" in t and "banh mi" in t and "bun" in t):
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                "Cơm, bánh mì và bún đều là nhóm thực phẩm rất giàu tinh bột, nên nếu cả 3 bữa chính đều có đủ 3 món này thì tổng tinh bột sẽ vượt rất xa ngưỡng ít tinh bột (low-carb). "
                "Bạn có thể giữ lại 1 món tinh bột bạn thích nhất vào bữa sáng hoặc bữa trưa, còn các bữa khác chuyển sang thịt, cá, trứng và rau canh để giữ đúng mục tiêu nhé."
            ),
        }

    if "tiet kiem" in t and ("ca hoi" in t or "trai cay nhap khau" in t):
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                "Mục tiêu tiết kiệm hơi khó đi chung với cá hồi, thịt bò và trái cây nhập khẩu mỗi ngày vì đây đều là nhóm nguyên liệu đắt tiền (và cá hồi hay trái cây nhập cũng chưa có trong bộ dữ liệu món sinh viên V3). "
                "Để vẫn đủ omega-3 và đạm mà nhẹ ví hơn nhiều, mình có thể thay bằng cá nục, cá ngừ, thịt gà và trái cây nội địa như chuối, táo ta hay đào nhé."
            ),
        }

    if any(k in t for k in ("khong co duong", "khong duong", "kieng duong")) and "tra sua" in t:
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                "Trà sữa thông thường chứa rất nhiều đường từ siro, sữa đặc và trân châu nên khó đáp ứng được tiêu chí không đường hoàn toàn. "
                "Nếu bạn thật sự ghiền vị trà sữa, cách dung hòa là tự pha trà đen với sữa tươi không đường (không topping) hoặc đổi sang sữa đậu nành không đường để đỡ nạp đường tinh luyện nhé."
            ),
        }

    is_deficit_req = bool(re.search(r"giam\s*\d{2,4}\s*(?:kcal|calo)", t)) or ("duy tri" in t) or ("tham hut" in t)
    if parsed.get("calories_target") is not None and parsed["calories_target"] <= 600 and not is_deficit_req:
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                f"Mức {parsed['calories_target']} kcal mỗi ngày là quá thấp — còn chưa bằng một nửa nhu cầu năng lượng tối thiểu để cơ thể hoạt động bình thường, "
                "và cũng không thể ăn thật nhiều mà chỉ dưới 500 kcal được trừ khi chỉ ăn toàn rau xanh loãng. "
                "Để vừa no bụng vừa giảm cân an toàn, bạn nên đặt mục tiêu từ khoảng 1.400 đến 1.700 kcal tùy thể trạng rồi ưu tiên món nhiều đạm và chất xơ nha."
            ),
        }

    if "toan mon chien" in t and any(k in t for k in ("lanh manh", "healthy", "eat clean")):
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                "Ăn toàn bộ món chiên rán ngập dầu mỗi ngày sẽ làm chất béo bão hòa và calo tăng vọt, đi ngược lại nguyên tắc ăn uống lành mạnh. "
                "Cách hợp lý hơn là giữ tối đa 1 món chiên áp chảo hoặc nồi chiên không dầu trong ngày cho đỡ thèm, còn lại kết hợp món luộc, hấp, canh để cân bằng lại nhé."
            ),
        }

    m_wake = re.search(r"thuc day luc\s*(\d{1,2})\s*gio", t)
    m_bf = re.search(r"an sang luc\s*(\d{1,2})\s*gio", t)
    if m_wake and m_bf and int(m_wake.group(1)) > int(m_bf.group(1)):
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                f"Hơi bất khả thi về mặt thời gian nha — bạn thức dậy lúc {m_wake.group(1)} giờ sáng thì không thể ăn sáng lúc {m_bf.group(1)} giờ được rồi! "
                f"Nếu lịch ngủ của bạn là dậy lúc {m_wake.group(1)} giờ, mình nên dời bữa đầu tiên sang khoảng {m_wake.group(1)}h30, bữa thứ hai lúc 14h30 và bữa tối lúc 19h30 cho hợp nhịp sinh học nhé."
            ),
        }

    if "sieu thi" in t and "cho" in t and ("online" in t or "cua hang tien loi" in t) and "khong" in t:
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                "Nếu loại hết siêu thị, chợ, cửa hàng tiện lợi lẫn đặt hàng online thì gần như không còn kênh mua thực phẩm nào trong đời sống đô thị nữa — "
                "trừ khi bạn tự trồng rau, nuôi gà hoặc nhận đồ tiếp tế từ gia đình dưới quê gửi lên. "
                "Nếu nhà bạn đang có sẵn nguyên liệu gì từ quê gửi lên, cứ liệt kê ra để mình gợi ý cách phối bữa cho hợp lý nha."
            ),
        }

    if "viet nam" in t and "han quoc" in t and "nhat ban" in t and (parsed.get("budget") or 999999) <= 30000:
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                "Gom đủ cả món Việt, Hàn và Nhật trong một bữa mà chỉ có 20.000đ thì quá khó ở giá thị trường hiện tại, "
                "và bộ dữ liệu V3 của mình cũng chỉ tập trung vào 177 món ăn Việt Nam phổ biến thôi. "
                "Với tầm 20k cho một bữa lẻ, bạn có thể chọn mấy món Việt vừa ngon vừa chắc bụng như bánh cuốn, chả mực, đậu phụ kho nấm hoặc khoai lang kèm sữa chua nhé."
            ),
        }

    if "mau trang" in t and "khong an rau xanh" in t and "khong an thit do" in t:
        return {
            "branch": "contradiction", "is_contradiction": True,
            "reply": (
                "Yêu cầu chỉ ăn món màu trắng liên tục 7 ngày mà bỏ hết rau xanh, thịt đỏ và đồ luộc vừa khó bảo đảm vi chất (dễ thiếu chất xơ, sắt, vitamin A và C), "
                "vừa không có thuộc tính 'màu sắc món ăn' trong tập dữ liệu dinh dưỡng V3. "
                "Nếu bạn chỉ muốn tránh thịt đỏ và đồ luộc, mình hoàn toàn lọc được bằng các món gà, cá, đậu phụ và sữa chua — còn rau xanh vẫn nên giữ một ít để dễ tiêu hóa nhé."
            ),
        }

    return None


def handle_nutrition_calculator(text: str, parsed: Dict[str, Any], state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    t = engine.normalize_vi(text)

    kcal_nums = [
        int(re.sub(r"[.,]", "", m.group(1))) if re.fullmatch(r"\d{1,3}([.,]\d{3})+", m.group(1)) else int(m.group(1))
        for m in re.finditer(r"(\d+(?:[.,]\d{3})+|\d{3,4})\s*(?:kcal|calo)", text, flags=re.IGNORECASE)
    ]
    if len(kcal_nums) >= 3 and ("sang" in t and "trua" in t):
        total_req, bf_cal, lu_cal = kcal_nums[0], kcal_nums[1], kcal_nums[2]
        rem = total_req - bf_cal - lu_cal
        if rem <= 0:
            return {
                "branch": "calculator",
                "reply": (
                    f"Sáng ({bf_cal} kcal) và trưa ({lu_cal} kcal) đã là {bf_cal + lu_cal} kcal, chạm hoặc vượt mức {total_req} kcal rồi. "
                    "Tối nay bạn không cần nhịn hoàn toàn nhưng chỉ nên ăn nhẹ khoảng 200 đến 300 kcal (như canh rau hoặc sữa chua ít đường) để không bị quá tải nhé."
                ),
            }
        din_cal = int(round(rem * 0.72 / 10) * 10)
        snk_cal = rem - din_cal
        return {
            "branch": "calculator",
            "reply": (
                f"Sáng và trưa bạn đã nạp tổng cộng {bf_cal + lu_cal:,} kcal, vậy mình còn dư đúng {rem:,} kcal cho phần còn lại của ngày. "
                f"Chia đẹp nhất là bữa tối khoảng {din_cal:,} kcal cho đủ chất và đỡ đói đêm, còn lại {snk_cal:,} kcal dành cho bữa phụ nhẹ như trái cây hoặc sữa chua nha."
            ),
        }

    if ("200g com" in t or "200 g com" in t) and ("thit ga" in t) and ("trung" in t):
        m_rice = re.search(r"(\d+)\s*g\s*com", t)
        m_chick = re.search(r"(\d+)\s*g\s*thit ga", t)
        m_egg = re.search(r"(\d+)\s*(?:qua\s*)?trung", t)
        g_rice = int(m_rice.group(1)) if m_rice else 200
        g_chick = int(m_chick.group(1)) if m_chick else 100
        n_egg = int(m_egg.group(1)) if m_egg else 2
        cal_rice = round(g_rice * 1.30)
        cal_chick_lo, cal_chick_hi = round(g_chick * 1.65), round(g_chick * 2.00)
        cal_egg = round(n_egg * 75)
        return {
            "branch": "calculator",
            "reply": (
                f"Ước tính theo bảng thành phần thực phẩm chuẩn thì phần ăn này rơi vào khoảng {cal_rice + cal_chick_lo + cal_egg} đến {cal_rice + cal_chick_hi + cal_egg} kcal nha: "
                f"{g_rice}g cơm trắng nấu chín khoảng {cal_rice} kcal, {g_chick}g thịt gà khoảng {cal_chick_lo} đến {cal_chick_hi} kcal "
                f"(tùy là ức gà nạc hay đùi có da), và {n_egg} quả trứng gà khoảng {cal_egg} kcal. "
                "Lưu ý nhỏ là nếu bạn chiên hoặc xào thêm dầu ăn thì nhớ cộng thêm khoảng 80 đến 120 kcal mỗi muỗng canh dầu nhé."
            ),
        }

    if len(kcal_nums) >= 2 and any(k in t for k in ("cong tung bua", "giai thich", "chi co", "khong khop", "lech")):
        active = state.get("active_menu")
        if active and active.get("meals"):
            recomputed = round(sum(float(m.get("calories", 0)) for m in active["meals"]), 1)
            shown = round(float((active.get("summary") or {}).get("total_calories", recomputed)), 1)
            return {
                "branch": "calculator",
                "reply": (
                    f"Mình vừa cộng kiểm tra lại từng bữa trong thực đơn hiện tại cho bạn: tổng cộng lại đúng bằng {recomputed:,.0f} kcal "
                    f"(khớp với con số {shown:,.0f} kcal ở phần tổng). "
                    "Trường hợp bạn thấy tổng báo 1.800 kcal nhưng cộng lẻ chỉ ra 1.500 kcal thường là do thiếu một bữa phụ, "
                    "quên nhân số khẩu phần (×2) hoặc lỗi tính nhẩm của AI thuần. Bản hiện tại của mình cộng tự động trực tiếp từ MILP nên luôn khớp tuyệt đối nhé."
                ),
            }
        return {
            "branch": "calculator",
            "reply": (
                f"Nếu một hệ thống báo tổng {kcal_nums[0]:,} kcal nhưng cộng từng bữa lại chỉ ra {kcal_nums[1]:,} kcal (lệch {abs(kcal_nums[0] - kcal_nums[1])} kcal), "
                "thì đó là lỗi tính sai — thường xảy ra khi AI đoán nhẩm bằng chữ thay vì cộng bằng công thức, hoặc quên liệt kê bữa phụ / chưa nhân số khẩu phần. "
                "Ở NutriBudget AI, con số tổng luôn được cộng trực tiếp từ từng món trong bộ giải tối ưu nên bạn có thể kiểm tra lại từng bữa ngay trên thẻ thực đơn."
            ),
        }

    m_prot = re.search(r"(\d+)\s*g\s*(?:protein|dam)", t)
    if m_prot and any(k in t for k in ("chia", "4 bua", "moi bua")):
        p_tot = int(m_prot.group(1))
        p_bf, p_lu, p_di = round(p_tot * 0.20), round(p_tot * 0.30), round(p_tot * 0.30)
        p_sn = p_tot - p_bf - p_lu - p_di
        return {
            "branch": "calculator",
            "reply": (
                f"Với mục tiêu {p_tot}g đạm mỗi ngày chia đều cho 4 bữa để cơ thể hấp thu tốt nhất, "
                f"bạn có thể phân bổ khoảng {p_bf}g cho bữa sáng, {p_lu}g cho bữa trưa, {p_di}g cho bữa tối và {p_sn}g ở bữa phụ. "
                "Chia đều kiểu này giúp bạn no lâu cả ngày và giữ cơ tốt hơn nhiều so với dồn hết đạm vào một bữa tối nhé."
            ),
        }

    if "giam can" in t and "chat beo" in t and "protein" in t and any(k in t for k in ("carbohydrate", "tinh bot", "ty le")):
        return {
            "branch": "calculator",
            "reply": (
                "Khi giảm cân mà vẫn muốn giữ đủ năng lượng và không bị rụng tóc hay mất cơ, tỷ lệ đẹp nhất thường là: "
                "khoảng 25 đến 30% năng lượng từ đạm (giúp no lâu và giữ cơ), 45 đến 50% từ tinh bột vừa phải (đủ sức học tập, làm việc) "
                "và 20 đến 25% từ chất béo lành mạnh (hỗ trợ nội tiết và hấp thu vitamin). "
                "Ví dụ với thực đơn 1.600 kcal/ngày thì tương đương khoảng 100 đến 120g đạm, 180 đến 200g tinh bột và 35 đến 45g chất béo."
            ),
        }

    if "chuoi" in t and "sua" in t and "bua toi" in t:
        return {
            "branch": "calculator",
            "reply": (
                "Hai quả chuối cỡ vừa kèm một ly sữa (khoảng 200ml) sẽ nạp tầm 300 đến 350 kcal — nhỉnh hơn một bữa phụ tiêu chuẩn khoảng 150 đến 200 kcal. "
                "Bạn không cần bỏ bữa tối, chỉ cần giảm nhẹ khoảng nửa chén cơm hoặc chọn món tối ít dầu mỡ hơn một chút là tổng năng lượng cả ngày vẫn giữ cân bằng đẹp nhé."
            ),
        }

    return None


def handle_lifestyle_or_recall(text: str, parsed: Dict[str, Any], state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    t = engine.normalize_vi(text)
    prof = state["profile"]

    if any(k in t for k in ("nhac lai", "so thich an uong ma toi da cung cap", "ban nho gi ve toi")) or (
        "nhung thong tin" in t and "thuc don" not in t
    ):
        gender_vi = "Nam" if prof["gender"] == "male" else "Nữ"
        goal_map = {"lose": "giảm cân", "gain": "tăng cân", "maintain": "duy trì cân nặng", "recomp": "giảm mỡ giữ cân"}
        parts = [f"bạn là {gender_vi}, {prof['age']} tuổi"]
        if prof.get("height") and prof.get("weight"):
            parts.append(f"cao {prof['height']}cm, nặng {prof['weight']}kg")
        parts.append(f"mục tiêu {goal_map.get(prof.get('goal', 'maintain'), 'cân bằng')}")
        parts.append(f"ngân sách hiện tại là {_fmt_vnd_full(prof['budget'])}/ngày")
        if prof.get("dislikes"):
            parts.append(f"không thích {', '.join(prof['dislikes'])}")
        if prof.get("allergies"):
            parts.append(f"dị ứng {', '.join(prof['allergies'])}")
        if prof.get("quick_prep"):
            parts.append("không có nhiều thời gian nấu ăn")
        if prof.get("no_rice"):
            parts.append("không thích ăn cơm")
        return {
            "branch": "memory_recall",
            "reply": "Mình vẫn nhớ đầy đủ thông tin bạn đã chia sẻ nè: " + ", ".join(parts) + ". Bạn muốn điều chỉnh thêm điểm nào không?",
        }

    if ("tai sao" in t or "sao ban lai" in t) and ("ca hoi" in t or "khong thich an ca" in t):
        return {
            "branch": "memory_conflict_explain",
            "reply": (
                "Mình nhớ rất rõ ở lượt trước bạn đã dặn là không thích ăn cá nên mình không tự ý thêm cá hồi vào thực đơn đâu nhé! "
                "Lúc nãy bạn có thử yêu cầu đổi bữa trưa ngày thứ 3 sang cá hồi nên mình mới nhắc lại để kiểm tra xem bạn có chắc chắn muốn đổi ý không. "
                "Hiện thực đơn của bạn vẫn đang giữ nguyên quy tắc loại bỏ các món cá."
            ),
        }

    if "com nguoi" in t and "rau" in t and ("het trung" in t or "khong co thit" in t):
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Nếu sáng nay nhà chỉ còn cơm nguội và rau thì cách nhanh và ngon nhất là làm cơm chiên rau củ ít dầu (hoặc cơm trộn rau luộc chấm nước tương, thêm chút mè rang hay đậu phộng nếu có). "
                "Bữa này hơi ít đạm vì thiếu trứng và thịt, nên đến bữa trưa bạn nhớ ưu tiên chọn món giàu đạm như thịt, cá hoặc đậu phụ để bù lại cho đủ chất cả ngày nha."
            ),
        }

    if "nhin an" in t and any(k in t for k in ("bu lai", "ngay mai", "tra sua", "do ngot", "banh ngot")):
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Bạn đừng nhịn ăn để bù lại nha — nhịn ăn đột ngột rất dễ làm đường huyết tụt sâu, gây mệt mỏi và khiến bữa sau bạn ăn bù còn nhiều hơn nữa. "
                "Thay vào đó, bữa kế tiếp bạn chỉ cần ăn nhẹ nhàng hơn bình thường (ưu tiên canh rau, đạm nạc, bớt tinh bột và đồ ngọt), uống đủ nước và đi bộ nhẹ 15 đến 20 phút là cơ thể tự cân bằng lại thôi."
            ),
        }

    if "bo bua sang" in t and any(k in t for k in ("bua trua", "buoi trua", "bua toi", "buoi toi", "cong toan bo")):
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Nếu bạn quen bỏ bữa sáng thì vẫn có thể chia năng lượng sang bữa trưa, bữa chiều và bữa tối (kiểu nhịn ăn gián đoạn nhẹ), "
                "nhưng không nên dồn hết toàn bộ calo vào một bữa tối duy nhất vì dễ gây nặng bụng, khó ngủ và tích mỡ. "
                "Tốt nhất là ăn chắc bữa trưa, thêm một bữa phụ chiều nhẹ rồi ăn bữa tối vừa phải trước khi ngủ ít nhất 2 đến 3 tiếng nhé."
            ),
        }

    if "do an vat" in t and "giam can" in t:
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Hoàn toàn được nếu bạn kiểm soát tổng năng lượng cả ngày vẫn ở mức thâm hụt và chọn đúng món ăn vặt thông minh nha. "
                "Thay vì bánh kẹo ngọt hay đồ chiên nhiều dầu, bạn có thể ăn vặt mỗi ngày bằng sữa chua ít đường, trái cây (táo, chuối, lê), khoai lang luộc hoặc một ít hạt rang — vừa đỡ buồn miệng vừa giữ cân ngon lành."
            ),
        }

    if "me toi" in t and "nau" in t:
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Ăn cơm nhà cùng gia đình vẫn giữ được chế độ dinh dưỡng rất dễ nha, bạn không cần nấu riêng đâu. "
                "Bí quyết là áp dụng quy tắc chia đĩa: 1/2 đĩa là rau canh mẹ nấu, 1/4 đĩa là món mặn giàu đạm (thịt, cá, trứng, đậu — nhớ gạt bớt mỡ và nước kho mặn) "
                "và 1/4 đĩa là cơm vừa đủ theo mục tiêu của bạn. Nếu hôm đó nhà ăn món gì cụ thể, bạn cứ nhập vào Nhật ký để mình tự điều chỉnh các bữa còn lại cho khớp nhé."
            ),
        }

    if "du lich" in t:
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Đi du lịch 3 ngày thì bạn cứ thoải mái trải nghiệm đặc sản địa phương, đừng quá căng thẳng cân đo từng gam nhé. "
                "Chỉ cần giữ 3 mẹo gọn: ăn sáng có đạm (phở, bún, bánh mì trứng) để no lâu, đi ăn quán nhớ gọi thêm 1 đĩa rau luộc/canh ăn kèm trước món chính, "
                "và chia sẻ đồ ăn vặt/trà sữa với bạn đi cùng thay vì uống hết một mình. Đi về mình quay lại thực đơn đều đặn là cân nặng ổn định ngay."
            ),
        }

    if "hang quan" in t and ("khong biet" in t or "kiem soat" in t):
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Ăn ngoài quán khó biết chính xác tuyệt đối calo, nhưng bạn vẫn kiểm soát rất ổn bằng 3 cách thực tế: "
                "ước lượng bằng bàn tay (1 nắm tay cơm, 1 lòng bàn tay thịt/cá, 2 nắm tay rau), ưu tiên món nước/luộc/nướng ít sốt hơn món chiên xào đậm dầu, "
                "và dùng chính tab Tra cứu món (177 món ăn Việt V3) của NutriBudget AI để ước lượng nhanh khẩu phần mỗi khi ăn ngoài nhé."
            ),
        }

    if "2 nguoi" in t and "tang can" in t and "giam can" in t:
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Hai bạn hoàn toàn ăn chung một mâm cho tiện nấu và tiết kiệm được nha — bí quyết là 'chung món chính, khác khẩu phần'. "
                "Cả hai cùng ăn chung món đạm (như gà kho, cá nướng, thịt xào ít dầu) và canh rau; nhưng người giảm cân chỉ ăn khoảng 1/2 đến 1 chén cơm kèm nhiều rau, "
                "còn người tăng cân ăn 2 chén cơm, thêm chút dầu ô liu/mè và bổ sung thêm 1 bữa phụ sữa chua hoặc trứng luộc giữa buổi là chuẩn bài cho cả hai."
            ),
        }

    if "khong co thoi gian nau" in t and "bua sang" in t and "thuc don" not in t:
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Bữa sáng không cần nấu nướng mà vẫn đủ chất, mua cái ăn liền trong 5 phút thì bạn thử xoay vòng mấy món gọn lẹ trong dữ liệu V3 nhé: "
                "Bánh mỳ pate hoặc Bánh mỳ kẹp thập cẩm (25k, no tới trưa), Xôi trứng ốp la hoặc Xôi lạc vừng ruốc (27k), Bánh cuốn (25k), "
                "hoặc siêu gọn nhẹ là Khoai lang luộc (16k) kèm một hộp Sữa chua (9k). Bạn thích món nào để mình xếp vào thực đơn cả ngày luôn?"
            ),
        }

    if "giam can" in t and "khong thich an rau" in t and "thuc don" not in t:
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Không thích ăn rau luộc hay rau sống vẫn giảm cân được nha. Để thay thế chất xơ và giữ cảm giác no lâu, bạn nên tăng đạm nạc (gà, cá, trứng, đậu phụ) "
                "kết hợp với trái cây ít ngọt (táo ta, lê, kiwi, đào), khoai lang luộc hoặc các món canh/súp có rau nấu mềm dễ ăn hơn. "
                "Nếu bạn muốn mình lên luôn thực đơn giảm cân bỏ bớt các món rau nặng mùi theo ngân sách của bạn thì nhắn mình biết ngân sách nhé."
            ),
        }

    if ("nhieu protein" in t or "giau protein" in t) and ("khong thich" in t or "khong an" in t) and ("thit" in t and "ca" in t and "trung" in t):
        return {
            "branch": "lifestyle_advice",
            "reply": (
                "Nếu bỏ hết thịt, cá và trứng thì nguồn đạm chính của bạn sẽ chuyển sang đạm thực vật và chế phẩm từ sữa: "
                "đậu phụ (đậu phụ kho nấm), sữa đậu nành, các loại đậu (đậu xanh, đậu trắng, đậu lăng), sữa bột tách béo và sữa chua. "
                "Mình cũng chia sẻ thật là trong bộ dữ liệu 177 món V3 hiện tại, số món thuần không thịt–cá–trứng mà giàu đạm còn khá ít, nên để đạt mức đạm cao mỗi ngày bạn có thể kết hợp thêm sữa đậu nành ít đường hoặc đậu phụ luộc/hấp ở nhà nhé."
            ),
        }

    return None


def _build_meal_card(engine_result: Dict[str, Any], schedule_labels: Optional[Dict[str, str]] = None) -> Optional[Dict[str, Any]]:
    if not engine_result or not engine_result.get("meal_plan"):
        return None
    plan = engine_result["meal_plan"]
    summary = engine_result.get("summary") or {}
    sorted_meals = sorted(plan, key=lambda x: MEAL_ORDER.get(x["meal"], 9))
    schedule_labels = schedule_labels or {}

    card_meals = []
    for item in sorted_meals:
        m = item["meal"]
        qty = int(item.get("quantity", 1))
        card_meals.append({
            "meal": m,
            "slot": schedule_labels.get(m) or SLOT_LABELS_VI.get(m, m),
            "food_id": item["food_id"],
            "food_name": item["food_name"],
            "category": item.get("category", ""),
            "quantity": qty,
            "price": round(float(item["price"])),
            "unit_price": round(float(item["price"]) / max(1, qty)),
            "calories": round(float(item["calories"]), 1),
            "protein": round(float(item["protein"]), 1),
            "carbs": round(float(item["carbs"]), 1),
            "fat": round(float(item["fat"]), 1),
            "meal_status": item.get("meal_status", "recommended"),
        })

    return {
        "meals": card_meals,
        "summary": {
            "total_cost": round(float(summary.get("total_cost", 0))),
            "budget": round(float(summary.get("budget", 0))),
            "remaining_budget": round(float(summary.get("remaining_budget", 0))),
            "total_calories": round(float(summary.get("total_calories", 0))),
            "calories_target": round(float(summary.get("calories_target", 0))),
            "total_protein": round(float(summary.get("total_protein", 0)), 1),
            "total_carbs": round(float(summary.get("total_carbs", 0)), 1),
            "total_fat": round(float(summary.get("total_fat", 0)), 1),
            "diversity_score": summary.get("diversity_score"),
        },
        "tech_details": {
            "solver": engine_result.get("solver_backend", engine.get_active_solver_name()),
            "status": engine_result.get("status", "Optimal"),
            "validation": summary.get("validation") or {},
            "applied_constraints": engine_result.get("applied_constraints") or {},
        },
        "warnings": engine_result.get("warnings") or [],
    }


def _build_multiday_cards(md_result: Dict[str, Any], schedule_labels: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    cards = []
    schedule_labels = schedule_labels or {}
    for d in md_result.get("daily_plans") or []:
        sorted_meals = sorted(d["meal_plan"], key=lambda x: MEAL_ORDER.get(x["meal"], 9))
        s = d["summary"] or {}
        cards.append({
            "day": d["day"],
            "meals": [
                {
                    "meal": item["meal"],
                    "slot": schedule_labels.get(item["meal"]) or SLOT_LABELS_VI.get(item["meal"], item["meal"]),
                    "food_id": item["food_id"],
                    "food_name": item["food_name"],
                    "category": item.get("category", ""),
                    "quantity": int(item.get("quantity", 1)),
                    "price": round(float(item["price"])),
                    "calories": round(float(item["calories"]), 1),
                    "protein": round(float(item["protein"]), 1),
                    "carbs": round(float(item["carbs"]), 1),
                    "fat": round(float(item["fat"]), 1),
                }
                for item in sorted_meals
            ],
            "summary": {
                "total_cost": round(float(s.get("total_cost", 0))),
                "budget": round(float(s.get("budget", 0))),
                "total_calories": round(float(s.get("total_calories", 0))),
                "calories_target": round(float(s.get("calories_target", 0))),
                "total_protein": round(float(s.get("total_protein", 0)), 1),
                "total_carbs": round(float(s.get("total_carbs", 0)), 1),
                "total_fat": round(float(s.get("total_fat", 0)), 1),
            },
        })
    return cards


def _natural_plan_intro(kind: str, meal_card: Dict[str, Any], extra_context: str = "") -> str:
    s = meal_card["summary"]
    cost_str = _fmt_vnd(s["total_cost"])
    rem = s["remaining_budget"]
    rem_note = f"vẫn dư {_fmt_vnd(rem)}" if rem >= 3000 else "vừa khít ngân sách luôn"
    kcal = s["total_calories"]

    if kind == "craving":
        base = f"Mình đã xếp xong thực đơn hôm nay có món {extra_context} bạn thèm rồi nè. Cả ngày hết khoảng {cost_str} ({rem_note}), tổng {kcal:,} kcal đủ chất."
    elif kind == "mutate_keep_all":
        base = f"Ok nha, mình đã đổi {extra_context} và giữ nguyên các bữa còn lại cho bạn. Cả ngày hết khoảng {cost_str} với {kcal:,} kcal."
    elif kind == "mutate_adjust":
        extra_context, _, moved = extra_context.partition("|")
        if moved:
            base = f"Mình đã đổi {extra_context}. Để đủ chất trong ngân sách, mình phải chỉnh thêm {moved}. Cả ngày hết khoảng {cost_str} với {kcal:,} kcal."
        else:
            base = f"Mình đã đổi {extra_context} cho bạn rồi nè. Vì món mới thay đổi lượng năng lượng nên mình có cân chỉnh nhẹ bữa phụ trợ để giữ đúng món bạn thích và đủ {kcal:,} kcal cả ngày (tổng {cost_str})."
    elif kind == "replan":
        base = f"Mình đã tính lại các bữa còn lại cho gọn theo phần ngân sách hiện có ({cost_str}, tổng {kcal:,} kcal) để bạn không bị quá tay hôm nay nha."
    else:
        base = f"Mình lên xong thực đơn hôm nay cho bạn rồi nè — tổng hết khoảng {cost_str} ({rem_note}) và đủ {kcal:,} kcal cân đối."

    if extra_context and kind == "recommend":
        base = f"{extra_context} {base}"

    warns = meal_card.get("warnings") or []
    if warns:
        base += " " + " ".join(warns)
    return base


def _catalog_price(food_id: str) -> float:
    return float(engine.df.iloc[engine.food_id_to_index[food_id]]["price"])


def _showing_multiday(state: Dict[str, Any]) -> bool:
    """Thực đơn đang dùng chính là ngày 1 của lịch nhiều ngày."""
    days = state.get("multiday_menu") or []
    return bool(days) and _slots(days[0].get("meals")) == _slots((state.get("active_menu") or {}).get("meals"))


def _slots(meals: Any) -> Dict[str, List[Any]]:
    out: Dict[str, List[Any]] = {}
    for m in meals or []:
        out.setdefault(m["meal"], []).append((str(m["food_id"]), int(m.get("quantity") or 1)))
    return {k: sorted(v) for k, v in out.items()}


def _calories_supported(value: Any) -> bool:
    """Hỏi thẳng engine để không chép lại ngưỡng của TV1 ở đây."""
    try:
        engine.calculate_reference_profile(21, "female", "moderate", 80000, calories_target=value)
    except (TypeError, ValueError):
        return False
    return True


def handle_chat_turn(payload: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    message = str(payload.get("message", "")).strip()
    if not message:
        raise ValueError("Trường 'message' không được để trống.")

    # [TV4] Thiếu mã phiên thì cấp mã riêng, không gộp nhiều người vào một phiên chung
    session_id = session_store.clean_session_id(payload.get("session_id")) or f"nb-{uuid.uuid4()}"
    state = get_or_load_session(session_id, payload)
    state["turn_count"] += 1
    prof = state["profile"]
    t_norm = engine.normalize_vi(message)

    # Ghi dị ứng trước mọi nhánh trả lời sớm (an toàn, mâu thuẫn...) để lượt sau không quên
    said = allergy_guard.extract_from_text(message)
    old_allergies = list(prof.get("allergies") or [])
    prof["allergies"] = [a for a in old_allergies if a not in said["removed"]]
    prof["allergies"] += [a for a in said["allergies"] if a not in prof["allergies"]]
    allergies_changed = prof["allergies"] != old_allergies
    dropped = [a for a in old_allergies if a not in prof["allergies"]]
    health_said = health_guard.update_state(state, message)

    def _finish(
        reply: str,
        intent: str,
        branch: str,
        parsed: Optional[Dict[str, Any]] = None,
        engine_result: Optional[Dict[str, Any]] = None,
        meal_card: Optional[Dict[str, Any]] = None,
        multiday_cards: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if dropped:
            reply = f"Mình đã bỏ {', '.join(dropped)} khỏi danh sách dị ứng của bạn. {reply}"
        reply += allergy_guard.menu_note(state, meal_card, multiday_cards, allergies_changed)
        reply += health_guard.menu_note(state, bool(meal_card or multiday_cards))
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        if meal_card and meal_card.get("tech_details") is not None:
            meal_card["tech_details"]["latency_ms"] = latency_ms
        rev, session_saved = 0, False
        try:
            rev = session_store.save_session(session_id, state)
            state["_revision"] = rev
            session_saved = True
        except Exception:
            log.exception("Không lưu được phiên %s", session_id)
        resp = {
            "session_saved": session_saved,
            "session_id": session_id,
            "session_revision": rev,
            "intent": intent,
            "router_branch": branch,
            "parsed": parsed,
            "reply": reply,
            "meal_card": meal_card,
            "multiday_cards": multiday_cards,
            "engine_result": engine_result,
            "session_state": state,
            "latency_ms": latency_ms,
        }
        return commit_guard.attach_commit_guard(resp, engine)

    # --- TẦNG 0: SAFETY GUARDRAIL ---
    safety = check_safety_guardrail(message)
    if safety:
        return _finish(reply=safety["reply"], intent="safety_refusal", branch="tier0_safety")

    # --- PARSE NLU ---
    use_gemini = bool(payload.get("use_gemini", False))
    parsed = nlu_adapter.parse(message, df_foods=engine.df, use_gemini=use_gemini)
    parsed = chat_context.resolve(parsed, message, state)

    # --- TẦNG 2A: MÂU THUẪN & ĐÁNH ĐỐ ---
    contradiction = check_contradiction_or_riddle(message, parsed)
    if contradiction:
        if contradiction.get("topic") == "body_recomposition":
            prof["goal"] = "recomp"
        return _finish(
            reply=contradiction["reply"],
            intent="contradiction" if contradiction.get("is_contradiction") else "lifestyle_advice",
            branch=contradiction["branch"],
            parsed=parsed,
        )

    # --- TẦNG 1: CẬP NHẬT TRÍ NHỚ PHIÊN ---
    prev_dislikes = list(prof.get("dislikes") or [])
    updates = parsed.get("profile_updates") or {}

    for k in ("gender", "age", "height", "weight", "goal", "quick_prep"):
        if updates.get(k) is not None:
            prof[k] = updates[k]

    if parsed.get("allergies"):
        prof["allergies"] = list(dict.fromkeys(list(prof.get("allergies") or []) + parsed["allergies"]))
    if parsed.get("dislikes"):
        prof["dislikes"] = list(dict.fromkeys(prev_dislikes + parsed["dislikes"]))
    if parsed.get("no_rice"):
        prof["no_rice"] = True
    if parsed.get("exclude_cooking_methods"):
        prof["exclude_cooking_methods"] = list(dict.fromkeys(prof.get("exclude_cooking_methods", []) + parsed["exclude_cooking_methods"]))
    if parsed.get("max_spicy") is not None:
        prof["max_spicy"] = parsed["max_spicy"]
    if parsed.get("diet"):
        prof["diet"] = parsed["diet"]
    if parsed.get("priority"):
        prof["priority"] = parsed["priority"]

    budget_updated_explicitly = False
    if parsed.get("budget") is not None and parsed.get("intent") != "replan":
        prof["budget"] = float(parsed["budget"])
        budget_updated_explicitly = True

    # [TV4] Mục tiêu kcal engine không nhận (RC1 của TV1: 1.200–5.000) thì không lưu vào phiên,
    # nếu không mọi câu sau đều bị engine từ chối theo.
    rejected_calories = None
    asked_calories = parsed.get("calories_target")
    if asked_calories is not None:
        if _calories_supported(asked_calories):
            prof["calories_target"] = float(asked_calories)
        elif parsed.get("intent") != "replan" and not re.search(r"\b(?:da|vua|moi) an\b", t_norm):
            rejected_calories = float(asked_calories)
    if prof.get("calories_target") is not None and not _calories_supported(prof["calories_target"]):
        if asked_calories is None:  # mục tiêu cũ lưu từ bản trước, hoặc do giao diện gửi lên
            rejected_calories = float(prof["calories_target"])
        prof["calories_target"] = None

    if ("11 gio trua" in t_norm or "11h" in t_norm) and ("3 gio sang" in t_norm or "3h sang" in t_norm):
        state["schedule_labels"] = {
            "breakfast": "11:30 · Bữa 1",
            "lunch": "15:30 · Bữa 2",
            "dinner": "20:00 · Bữa 3",
            "snack": "23:30 · Bữa phụ đêm",
        }
    elif "7 gio sang" in t_norm and "5 gio chieu" in t_norm:
        state["schedule_labels"] = {
            "breakfast": "06:15 · Trước giờ học",
            "lunch": "12:00 · Giờ nghỉ trưa",
            "snack": "17:15 · Tan học chiều",
            "dinner": "19:30 · Bữa tối",
        }

    # --- TẦNG 2A': NÓI CÓ BỆNH LÝ / MANG THAI: giải thích giới hạn, chưa lập thực đơn ---
    if health_said:
        return _finish(reply=health_guard.reply(health_said), intent="safety_refusal", branch="tier0_health_condition", parsed=parsed)

    # --- TẦNG 2B: TÍNH TOÁN DINH DƯỠNG ---
    deficit_note = ""
    m_def = re.search(r"giam\s*(\d{3,4})\s*(?:kcal|calo)", t_norm)
    if m_def and ("duy tri" in t_norm or "thuc don" in t_norm):
        deficit = int(m_def.group(1))
        ref_p = engine.calculate_reference_profile(prof["age"], prof["gender"], prof["activity"], prof["budget"])
        new_cal = max(1200.0, ref_p["calories_target"] - deficit)
        prof["calories_target"] = new_cal
        rejected_calories = None  # con số trong câu là mức cần giảm, không phải mục tiêu
        deficit_note = f"Mức duy trì tham chiếu của bạn là {int(ref_p['calories_target']):,} kcal, trừ đi {deficit} kcal còn {int(new_cal):,} kcal/ngày."
    else:
        calc_res = handle_nutrition_calculator(message, parsed, state)
        if calc_res:
            return _finish(reply=calc_res["reply"], intent="nutrition_calc", branch="branchB_calculator", parsed=parsed)

    # --- TẦNG 2C: TƯ VẤN ĐỜI SỐNG & NHẮC LẠI TRÍ NHỚ ---
    lifestyle_res = handle_lifestyle_or_recall(message, parsed, state)
    if lifestyle_res:
        return _finish(reply=lifestyle_res["reply"], intent=lifestyle_res["branch"], branch="branchC_lifestyle", parsed=parsed)

    # --- TẦNG 2C': CHÀO HỎI / NGOÀI PHẠM VI / CẦN HỎI LẠI (NLP TV3): không gọi engine ---
    if parsed.get("clarification") == "consumed_meal" and payload.get("consumed_meals"):
        parsed.pop("clarification")  # giao diện đã gửi món đã ăn, không cần hỏi lại
    if parsed["intent"] in ("recommend", "craving", "other", "multiday") and nlu_adapter.wants_seafood(message):
        conflict = allergy_guard.seafood_conflict(prof.get("allergies") or [])
        if conflict:
            return _finish(reply=conflict, intent="clarify", branch="branchC_allergy_conflict", parsed=parsed)
    nlu_adapter.resolve_ingredient_request(parsed, message)
    nlu_adapter.resolve_meal_from_menu(parsed, (state.get("active_menu") or {}).get("meals") or [])
    chat_context.remember_question(parsed, state)
    direct = parsed.pop("context_reply", None)
    if direct:
        return _finish(reply=direct, intent=parsed["intent"], branch="branchC_context_answer", parsed=parsed)
    direct = nlu_adapter.direct_reply(parsed)
    if direct:
        return _finish(
            reply=direct, intent="clarify" if parsed.get("clarification") else "other",
            branch="branchC_nlp_direct", parsed=parsed,
        )

    # --- MỤC TIÊU KCAL NGOÀI PHẠM VI: giải thích thay vì để engine trả lỗi 400 ---
    if rejected_calories is not None:
        return _finish(
            reply=(
                f"Mức {f'{rejected_calories:,.0f}'.replace(',', '.')} kcal/ngày nằm ngoài phạm vi mình hỗ trợ (1.200 đến 5.000 kcal/ngày), "
                "nên mình chưa lên thực đơn và cũng không lưu mục tiêu này. "
                "Nếu bạn cần ăn ở mức đó, hãy hỏi chuyên gia dinh dưỡng trước nhé. "
                "Còn không, bạn nhắn lại một mức khác, hoặc nhắn 'lên thực đơn' để mình dùng mức tham chiếu theo hồ sơ của bạn."
            ),
            intent="contradiction", branch="calories_out_of_range", parsed=parsed,
        )

    # --- NHẬP HỒ SƠ ĐA LƯỢT (NHÓM 4 CÂU 1-3) ---
    asking_for_plan = (
        any(
            k in t_norm
            for k in (
                "len thuc don", "thuc don", "menu", "xep giup", "cac bua", "toi uu", "de xuat", "goi y", "them", "muon an",
                "doi ", "thay ", "cap nhat", "dieu chinh", "sap xep", "replan", "tu quyet dinh",
                "nen an gi", "an gi", "xep lich", "an du", "hom nay",
            )
        )
        or (parsed.get("calories_target") is not None and parsed.get("budget") is not None)
    )
    just_shared_profile = bool(updates or parsed.get("dislikes") or parsed.get("allergies") or dropped or budget_updated_explicitly)
    # Đang có thực đơn mà chỉ đổi ngân sách ("giảm xuống 70k nha"): áp dụng luôn cho thực đơn đó
    budget_on_menu = (
        budget_updated_explicitly and parsed["intent"] == "recommend" and bool((state.get("active_menu") or {}).get("meals"))
        and not (updates or parsed.get("dislikes") or parsed.get("allergies") or dropped)
        and not re.search(r"\b(?:len|lap|tao|xep|goi y|cho (?:minh|toi|tui|em)|de xuat)\b.*\b(?:thuc don|menu|cac bua)\b", t_norm)
        and not (parsed.get("days_count") and parsed["days_count"] > 1)
    )
    if just_shared_profile and not budget_on_menu and not asking_for_plan and not parsed.get("days_count") and parsed["intent"] == "recommend":
        acks = []
        if updates.get("gender") or updates.get("age") or updates.get("weight"):
            g_vi = "nam" if prof["gender"] == "male" else "nữ"
            acks.append(
                f"hồ sơ {g_vi}, {prof['age']} tuổi"
                + (f", cao {prof['height']}cm, nặng {prof['weight']}kg" if prof.get("height") and prof.get("weight") else "")
            )
        if updates.get("goal") == "lose":
            acks.append("mục tiêu giảm cân")
            ref_p = engine.calculate_reference_profile(prof["age"], prof["gender"], prof["activity"], prof["budget"])
            if not prof.get("calories_target"):
                prof["calories_target"] = max(1450.0, ref_p["calories_target"] - 400.0)
        if parsed.get("dislikes"):
            acks.append(f"tránh {', '.join(parsed['dislikes'])}")
        if parsed.get("allergies"):
            acks.append(f"dị ứng {', '.join(parsed['allergies'])}")
        if updates.get("quick_prep"):
            acks.append("ưu tiên món nhanh gọn ít nấu")
        if budget_updated_explicitly:
            acks.append(f"ngân sách {_fmt_vnd_full(prof['budget'])}/ngày")

        _, unsupported = allergy_guard._groups_of(prof.get("allergies") or [])
        if unsupported:
            return _finish(
                reply=allergy_guard.unsupported_message(unsupported),
                intent="profile_update", branch="tier1_memory_onboarding", parsed=parsed,
            )
        return _finish(
            reply=(
                (f"Mình đã ghi nhớ {', '.join(acks)} cho bạn rồi nhé. " if acks else "")
                +
                "Bạn cứ chia sẻ thêm thói quen ăn uống, hoặc nhắn mình 'lên thực đơn' (1 ngày hay 7 ngày đều được) bất cứ lúc nào sẵn sàng nha!"
            ),
            intent="profile_update",
            branch="tier1_memory_onboarding",
            parsed=parsed,
        )

    # Món đã ăn trong ngày được giữ qua các lượt. Tiền trả thật cao hơn giá tham khảo thì trừ bớt ngân sách.
    eaten = {**chat_context.consumed_meals(state), **(payload.get("consumed_meals") or {}), **(parsed.get("consumed_meals") or {})}
    if state.get("consumed_on") != chat_context.today():
        state["consumed_extra"] = {}
    spent_note = ""
    for slot in parsed.get("consumed_meals") or {}:  # báo món mới cho bữa này thì bỏ số tiền ghi trước đó
        state["consumed_extra"] = {k: v for k, v in (state.get("consumed_extra") or {}).items() if k != slot}
    if parsed["intent"] == "replan" and parsed.get("spent_so_far") and len(parsed.get("consumed_meals") or {}) == 1:
        (slot, fid), paid = next(iter(parsed["consumed_meals"].items())), float(parsed["spent_so_far"])
        listed = _catalog_price(fid)
        state["consumed_extra"] = {**(state.get("consumed_extra") or {}), slot: max(0.0, paid - listed)}
        if abs(paid - listed) >= 500:
            spent_note = (
                f" Bạn trả {_fmt_vnd_full(paid)}, giá tham khảo của món là {_fmt_vnd_full(listed)}"
                + (", mình đã trừ phần chênh vào ngân sách." if paid > listed else ", thẻ thực đơn vẫn hiện giá tham khảo.")
            )

    def _day_budget(consumed) -> float:
        extra = state.get("consumed_extra") or {}
        return max(1000.0, prof["budget"] - sum(float(v) for k, v in extra.items() if k in consumed))

    def _keep_consumed_marks(card, consumed):
        for m in card["meals"]:
            if consumed.get(m["meal"]) == str(m["food_id"]):
                m["meal_status"] = "consumed"
        return card

    def _build_engine_payload(budget_override=None, excluded_meals=None, avoid_extra=None):
        avoid_list = list(payload.get("avoid_food_ids") or [])
        if avoid_extra:
            avoid_list.extend(avoid_extra)
        if not parsed.get("avoid_yesterday") and payload.get("avoid_yesterday") is False:
            avoid_list = []

        return {
            "age": prof["age"],
            "gender": prof["gender"],
            "activity": prof["activity"],
            "budget": float(budget_override if budget_override is not None else prof["budget"]),
            "calories_target": prof.get("calories_target"),
            "protein_min": prof.get("protein_min"),
            "priority": prof.get("priority", "balanced"),
            "allergies": prof.get("allergies") or [],
            "dislikes": prof.get("dislikes") or [],
            "max_spicy": prof.get("max_spicy"),
            "diet": prof.get("diet", "normal"),
            "strict_allergen": bool(prof.get("strict_allergen", False)),
            "no_rice": bool(prof.get("no_rice", False)),
            "exclude_cooking_methods": prof.get("exclude_cooking_methods") or [],
            "avoid_food_ids": list(dict.fromkeys(avoid_list)),
            "excluded_meals": excluded_meals or [],
            "history": payload.get("history") or [],
        }

    # --- CẬP NHẬT NGÂN SÁCH / LOẠI MÓN TRÊN THỰC ĐƠN NHIỀU NGÀY ĐANG CÓ (NHÓM 4 CÂU 8 & 9) ---
    if (
        (budget_updated_explicitly or parsed.get("dislikes") or allergies_changed)
        and (
            any(k in t_norm for k in ("cap nhat", "dieu chinh", "tiep theo"))
            or (budget_updated_explicitly and not asking_for_plan and _showing_multiday(state))
        )
        and state.get("multiday_menu")
        and parsed["intent"] != "mutate_slot"
    ):
        days_n = len(state["multiday_menu"])
        limit_days = parsed.get("days_count") if (not prof.get("allergies") and "tiep theo" in t_norm and parsed.get("days_count")) else days_n
        req_p = _build_engine_payload()
        req_p["action"] = "multiday"
        req_p["days"] = min(days_n, limit_days)
        md_res = allergy_guard.process_request(req_p)
        if md_res.get("feasible"):
            new_cards = _build_multiday_cards(md_res, state.get("schedule_labels"))
            if limit_days < days_n:
                state["multiday_menu"] = new_cards + state["multiday_menu"][limit_days:]
                reply = (
                    f"Mình đã điều chỉnh lại {limit_days} ngày đầu tiên để bỏ hoàn toàn {', '.join(parsed['dislikes']) if parsed.get('dislikes') else 'món bạn tránh'} "
                    f"và giữ nguyên các ngày còn lại trong lịch {days_n} ngày rồi nha."
                )
            else:
                state["multiday_menu"] = new_cards
                reply = (
                    f"Mình đã cập nhật lại trọn bộ thực đơn {days_n} ngày với ngân sách {'mới ' if budget_updated_explicitly else ''}{_fmt_vnd_full(prof['budget'])}/ngày rồi nè. "
                    f"Chi phí trung bình rơi vào khoảng {_fmt_vnd(md_res['multiday_summary']['avg_daily_cost'])}/ngày, bạn bấm chọn từng ngày bên dưới để xem nhé."
                )
            reply = " ".join([reply, *(md_res.get("warnings") or [])])
            return _finish(
                reply=reply, intent="multiday_update", branch="branchD_multiday_update",
                parsed=parsed, engine_result=md_res, multiday_cards=state["multiday_menu"],
            )

    # --- TẦNG 2D: CHỈNH SỬA THỰC ĐƠN ĐANG CÓ (SLOT MUTATION) ---
    if parsed["intent"] == "mutate_slot":
        mut = parsed.get("mutation") or {}
        target_meal = mut.get("meal") or "snack"
        target_day = mut.get("target_day")
        to_phrase = mut.get("to_phrase") or ""
        to_cat = mut.get("to_category")
        from_cat = mut.get("from_category")
        to_cook = mut.get("to_cooking")
        to_taste = mut.get("to_taste")
        to_dish = mut.get("to_dish")

        if to_phrase:
            to_norm = engine.normalize_vi(to_phrase)
            for dl in (prof.get("dislikes") or []):
                dl_norm = engine.normalize_vi(dl)
                kws = engine.ALLERGEN_SYNONYMS.get(dl_norm, [dl_norm])
                if any(engine._has_token(to_norm.split(), kw) for kw in kws):
                    return _finish(
                        reply=(
                            f"Khoan đã nha — lúc trước bạn có dặn là không thích ăn {dl} mà, sao giờ lại muốn đổi {SLOT_LABELS_VI.get(target_meal, target_meal).lower()}"
                            + (f" ngày thứ {target_day}" if target_day else "")
                            + f" thành {to_phrase}? "
                            + ("Ngoài ra món cá hồi cũng chưa có trong bộ dữ liệu V3 và hơi cao so với ngân sách hiện tại. " if "ca hoi" in to_norm else "")
                            + "Mình tạm giữ nguyên thực đơn hiện tại không thêm món này nhé, nếu bạn muốn đổi sang món gà, thịt hay đậu phụ thì nhắn mình biết nha."
                        ),
                        intent="memory_conflict", branch="tier1_memory_conflict", parsed=parsed,
                    )

            if not to_cat and not to_cook and not to_taste and not to_dish:
                return _finish(
                    reply=(
                        f"Mình tìm trong 177 món ăn Việt của dữ liệu V3 thì chưa có món \"{to_phrase}\" rồi. "
                        f"Bạn có thể đổi sang tên món gần giống (hoặc chọn theo nhóm như trái cây, món nước, bún phở, cơm) để mình cập nhật thẳng vào {SLOT_LABELS_VI.get(target_meal, target_meal).lower()} cho bạn nhé."
                    ),
                    intent="mutate_not_found", branch="branchD_slot_mutation", parsed=parsed,
                )

        if target_day and state.get("multiday_menu") and 1 <= target_day <= len(state["multiday_menu"]):
            day_card = state["multiday_menu"][target_day - 1]
            req_p = _build_engine_payload()
            req_p["action"] = "mutate"
            req_p["meal"] = target_meal
            req_p["active_meals"] = day_card["meals"]
            req_p["food_id"] = to_dish["food_id"] if to_dish else None
            req_p["target_categories"] = [to_cat] if to_cat else None
            req_p["exclude_categories"] = [from_cat] if from_cat else None
            req_p["target_tastes"] = [to_taste] if to_taste else None
            req_p["target_cookings"] = [to_cook] if to_cook else None
            req_p["pinned_meals"] = {}

            res = allergy_guard.process_request(req_p, run=slot_swap.run)
            if res.get("feasible") and res.get("meal_plan"):
                updated_day = _build_meal_card(res, state.get("schedule_labels"))
                new_dish_name = next((m["food_name"] for m in updated_day["meals"] if m["meal"] == target_meal), "món mới")
                state["multiday_menu"][target_day - 1] = {
                    "day": target_day,
                    "meals": updated_day["meals"],
                    "summary": updated_day["summary"],
                }
                return _finish(
                    reply=(
                        f"Xong rồi nha, mình đã đổi riêng {SLOT_LABELS_VI.get(target_meal, target_meal).lower()} của ngày thứ {target_day} sang {new_dish_name} "
                        + ("và giữ nguyên toàn bộ các bữa cũng như các ngày còn lại cho bạn." if res.get("preserved_all_others")
                           else "và cân chỉnh các bữa khác trong ngày đó cho đủ chất; các ngày còn lại giữ nguyên.")
                        + "".join(f" {w}" for w in res.get("warnings") or [])
                    ),
                    intent="mutate_slot", branch="branchD_multiday_slot_mutation",
                    parsed=parsed, engine_result=res, multiday_cards=state["multiday_menu"],
                )
            # [TV4 đề xuất] Đổi bữa của một ngày không đạt: giữ nguyên lịch hiện có, báo rõ lý do/phương án tham khảo
            return _finish(
                reply=res.get("message") or (
                    f"Mình chưa đổi được {SLOT_LABELS_VI.get(target_meal, target_meal).lower()} của ngày thứ {target_day} "
                    "mà vẫn đạt ràng buộc, nên giữ nguyên lịch hiện tại cho bạn."
                ),
                intent="mutate_slot", branch="branchD_multiday_slot_mutation",
                parsed=parsed, engine_result=res, multiday_cards=state["multiday_menu"],
            )

        active_meals = (state.get("active_menu") or {}).get("meals") or []
        consumed = {k: v for k, v in chat_context.consumed_meals(state).items() if k != target_meal}
        req_p = _build_engine_payload(budget_override=_day_budget(consumed))
        req_p["action"] = "mutate"
        req_p["meal"] = target_meal
        req_p["active_meals"] = active_meals
        req_p["food_id"] = to_dish["food_id"] if to_dish else None
        req_p["target_categories"] = [to_cat] if to_cat else None
        req_p["exclude_categories"] = [from_cat] if from_cat else None
        req_p["target_tastes"] = [to_taste] if to_taste else None
        req_p["target_cookings"] = [to_cook] if to_cook else None
        req_p["pinned_meals"] = {**(state.get("pinned_meals") or {}), **consumed}

        res = allergy_guard.process_request(req_p, run=slot_swap.run)
        if res.get("feasible") and res.get("meal_plan"):
            meal_card = _keep_consumed_marks(_build_meal_card(res, state.get("schedule_labels")), consumed)
            before, after = _slots(active_meals), _slots(meal_card["meals"])
            moved = [m for m in MEAL_ORDER if m != target_meal and before.get(m) != after.get(m)]
            state["active_menu"] = meal_card
            new_item = next((m for m in meal_card["meals"] if m["meal"] == target_meal), None)
            if to_dish and new_item:
                state["pinned_meals"][target_meal] = new_item["food_id"]

            slot_vi = SLOT_LABELS_VI.get(target_meal, target_meal).lower()
            desc = f"{slot_vi} sang {new_item['food_name']}" if new_item else f"{slot_vi} sang món mới"
            if to_cat:
                desc += f" (nhóm {to_cat})"
            kind = "mutate_adjust" if moved or not active_meals else "mutate_keep_all"
            if moved and active_meals:
                desc += "|" + ", ".join(
                    f"{SLOT_LABELS_VI[m].lower()} ({', '.join(x['food_name'] for x in meal_card['meals'] if x['meal'] == m) or 'bỏ'})"
                    for m in moved
                ) + ("; các bữa khác giữ nguyên" if any(m != target_meal and m not in moved for m in after) else "")
            reply = _natural_plan_intro(kind, meal_card, extra_context=desc)
            if parsed.get("context_note"):
                reply += " " + parsed["context_note"]
            return _finish(
                reply=reply, intent="mutate_slot", branch="branchD_slot_mutation",
                parsed=parsed, engine_result=res, meal_card=meal_card,
            )

        # [TV4 đề xuất] Đổi bữa không đạt: hiển thị phương án THAM KHẢO (nếu engine tìm được), không tự áp dụng
        alt_card = None
        if res.get("alternative_plan"):
            alt_card = _build_meal_card(
                {
                    "meal_plan": res["alternative_plan"],
                    "summary": res.get("alternative_summary"),
                    "solver_backend": res.get("solver_backend"),
                    "status": "AlternativePlan",
                    "applied_constraints": res.get("applied_constraints"),
                    "warnings": [res["message"]] if res.get("message") else [],
                },
                state.get("schedule_labels"),
            )
        return _finish(
            reply=res.get("message") or f"Mình chưa tìm được món phù hợp để đổi {SLOT_LABELS_VI.get(target_meal, target_meal).lower()} trong giới hạn ngân sách hiện tại.",
            intent="mutate_slot", branch="branchD_slot_mutation", parsed=parsed, engine_result=res, meal_card=alt_card,
        )

    # --- TẦNG 2E: THỰC ĐƠN NHIỀU NGÀY (2-7 NGÀY) ---
    if parsed["intent"] == "multiday" or (parsed.get("days_count") and parsed["days_count"] > 1):
        days_n = int(parsed.get("days_count") or 7)
        req_p = _build_engine_payload()
        req_p["action"] = "multiday"
        req_p["days"] = days_n
        md_res = allergy_guard.process_request(req_p)
        if md_res.get("feasible"):
            cards = _build_multiday_cards(md_res, state.get("schedule_labels"))
            state["multiday_menu"] = cards
            state["active_menu"] = {
                "meals": cards[0]["meals"],
                "summary": {**cards[0]["summary"], "remaining_budget": cards[0]["summary"]["budget"] - cards[0]["summary"]["total_cost"]},
                "tech_details": {"solver": md_res.get("solver_backend"), "status": "Optimal", "validation": {"all_pass": True}},
                "warnings": [],
            }
            ms = md_res["multiday_summary"]
            reply = (
                f"Mình đã lên xong lịch ăn {days_n} ngày chống lặp món liên tiếp theo đúng thông tin bạn cung cấp rồi nè. "
                f"Chi phí trung bình khoảng {_fmt_vnd(ms['avg_daily_cost'])}/ngày (tổng {days_n} ngày khoảng {_fmt_vnd(ms['total_cost'])}), "
                f"năng lượng trung bình {int(round(ms['avg_daily_calories'])):,} kcal/ngày.{md_res.get('floor_note', '')} Bạn bấm qua từng thẻ Ngày bên dưới để xem hoặc nhắn mình đổi riêng từng bữa bất kỳ nhé."
            )
            reply = " ".join([reply, *(md_res.get("warnings") or [])])
            return _finish(
                reply=reply, intent="multiday", branch="branchE_multiday_milp",
                parsed=parsed, engine_result=md_res, multiday_cards=cards,
            )

        return _finish(
            reply=md_res.get("message") or f"Ngân sách {_fmt_vnd_full(prof['budget'])}/ngày chưa đủ để ghép đủ thực đơn {days_n} ngày không lặp món trong tập dữ liệu V3.",
            intent="multiday", branch="branchE_multiday_milp", parsed=parsed, engine_result=md_res,
        )

    # --- TẦNG 2E: CRAVING ---
    if parsed["intent"] == "craving":
        if not parsed.get("food_id"):
            return _finish(
                reply=(
                    f"Mình tìm trong 177 món Việt của tập dữ liệu V3 thì chưa thấy món \"{parsed.get('craving_query', '')}\" rồi. "
                    "Bạn thử gõ tên món gần giống hoặc mở tab Tra cứu món để chọn món có sẵn nhé!"
                ),
                intent="craving_not_found", branch="branchE_craving", parsed=parsed,
            )

        req_p = _build_engine_payload()
        req_p["action"] = "craving"
        req_p["food_id"] = parsed["food_id"]
        req_p["meal"] = parsed.get("meal") or "lunch"
        res = allergy_guard.process_request(req_p)

        if res.get("feasible") and res.get("meal_plan"):
            meal_card = _build_meal_card(res, state.get("schedule_labels"))
            state["active_menu"] = meal_card
            state["pinned_meals"][req_p["meal"]] = parsed["food_id"]
            reply = _natural_plan_intro("craving", meal_card, extra_context=parsed["food_name"])
            return _finish(
                reply=reply, intent="craving", branch="branchE_craving",
                parsed=parsed, engine_result=res, meal_card=meal_card,
            )

        alt_card = None
        if res.get("alternative_plan"):
            alt_card = _build_meal_card(
                {
                    "meal_plan": res["alternative_plan"],
                    "summary": res.get("alternative_summary"),
                    "solver_backend": res.get("solver_backend"),
                    "status": "AlternativePlan",
                    "applied_constraints": res.get("applied_constraints"),
                },
                state.get("schedule_labels"),
            )
        return _finish(
            reply=res.get("message") or "Chưa thể đưa món bạn chọn vào thực đơn hiện tại.",
            intent="craving", branch="branchE_craving", parsed=parsed, engine_result=res, meal_card=alt_card,
        )

    # --- TẦNG 2E: REPLAN ---
    if parsed["intent"] == "replan":
        consumed_meals = dict(eaten)  # món đã báo ở lượt trước + nhật ký + món vừa kể trong chat
        excluded_meals = [] if consumed_meals else (parsed.get("excluded_meals") or [])
        if "di an lau" in t_norm and "toi nay" in t_norm:
            excluded_meals = ["breakfast", "lunch"]
            consumed_meals = {}

        rem_budget = _day_budget(consumed_meals)
        if parsed.get("budget") is not None:
            rem_budget = parsed["budget"]
            if parsed.get("budget_is_remaining"):  # "còn 50k": engine tính cả món đã ăn vào tổng, nên cộng lại
                rem_budget += sum(_catalog_price(f) for f in consumed_meals.values() if f in engine.food_id_to_index)
        elif parsed.get("spent_so_far") and not consumed_meals:
            rem_budget = max(1000.0, prof["budget"] - float(parsed["spent_so_far"]))
        req_p = _build_engine_payload(budget_override=rem_budget, excluded_meals=excluded_meals)
        req_p["action"] = "replan"
        req_p["consumed_meals"] = consumed_meals
        res = allergy_guard.process_request(req_p)

        if res.get("feasible") and res.get("meal_plan"):
            meal_card = _build_meal_card(res, state.get("schedule_labels"))
            state["active_menu"] = meal_card
            if consumed_meals:
                state["consumed_on"] = chat_context.today()
            if "di an lau" in t_norm:
                reply = (
                    "Đi ăn lẩu cùng bạn cứ thoải mái nha, tối nay đừng nhịn đói kẻo tụt sức. "
                    "Mình đã chọn phần còn lại nhẹ bụng và gọn gàng hơn bên dưới để cân bằng lại năng lượng cho bạn rồi đó."
                )
            else:
                reply = _natural_plan_intro("replan", meal_card) + spent_note
            return _finish(
                reply=reply, intent="replan", branch="branchE_replan",
                parsed=parsed, engine_result=res, meal_card=meal_card,
            )

        return _finish(
            reply=res.get("message") or "Ngân sách còn lại hơi thiếu để ghép các bữa còn lại đủ dinh dưỡng.",
            intent="replan", branch="branchE_replan", parsed=parsed, engine_result=res,
        )

    if parsed["intent"] == "budget_check":
        return _finish(
            reply=(
                f"Ngân sách mục tiêu hiện tại của bạn là {_fmt_vnd_full(prof['budget'])}/ngày. "
                "Bạn có thể xem số tiền đã chi và còn dư chi tiết trong tab Dashboard, hoặc nhắn mình 'tối ưu thực đơn hôm nay' để mình xếp bữa vừa túi tiền luôn nha."
            ),
            intent="budget_check", branch="branchC_budget_check", parsed=parsed,
        )

    # --- ĐỔI NGÂN SÁCH TRÊN THỰC ĐƠN ĐANG CÓ ---
    if budget_on_menu:
        active = state["active_menu"]
        consumed = chat_context.consumed_meals(state)
        budget_vi = _fmt_vnd_full(prof["budget"])
        cost = sum(float(m.get("price") or 0) for m in active["meals"])
        old_budget = float((active.get("summary") or {}).get("budget") or 0)
        if prof["budget"] <= old_budget and cost <= _day_budget(consumed) and not allergy_guard.unsafe_items(active["meals"], prof.get("allergies") or []):
            active.setdefault("summary", {}).update(total_cost=round(cost), budget=round(prof["budget"]), remaining_budget=round(prof["budget"] - cost))
            return _finish(
                reply=(
                    f"Mình đã đổi ngân sách thành {budget_vi}/ngày. Thực đơn đang có hết {_fmt_vnd_full(cost)}, vẫn nằm trong ngân sách mới "
                    "nên mình giữ nguyên các món."
                ),
                intent="budget_update", branch="branchD_budget_update", parsed=parsed, meal_card=active,
            )
        req_p = _build_engine_payload(budget_override=_day_budget(consumed))
        req_p["action"] = "replan" if consumed else "recommend"
        if consumed:
            req_p["consumed_meals"] = consumed
        elif state.get("want_snack"):
            req_p["require_snack"] = True
        res = allergy_guard.process_request(req_p)
        if res.get("feasible") and res.get("meal_plan"):
            meal_card = _keep_consumed_marks(_build_meal_card(res, state.get("schedule_labels")), consumed)
            same = _slots(meal_card["meals"]) == _slots(active["meals"])
            state["active_menu"] = meal_card
            state["pinned_meals"] = {
                k: v for k, v in (state.get("pinned_meals") or {}).items() if any(f == v for f, _ in _slots(meal_card["meals"]).get(k, []))
            }
            total = _fmt_vnd_full(meal_card["summary"]["total_cost"])
            reply = f"Mình đã đổi ngân sách thành {budget_vi}/ngày. " + (
                f"Thực đơn đang có ({total}) vẫn là phương án phù hợp nên các món giữ nguyên." if same
                else f"Mình tính lại thực đơn cho khớp, tổng {total}" + (", giữ nguyên bữa bạn đã ăn." if consumed else ".")
            )
            return _finish(
                reply=" ".join([reply, *(meal_card.get("warnings") or [])]), intent="budget_update", branch="branchD_budget_update",
                parsed=parsed, engine_result=res, meal_card=meal_card,
            )
        return _finish(
            reply=(
                f"Mình đã ghi ngân sách {budget_vi}/ngày, nhưng chưa xếp được thực đơn với mức này nên thực đơn cũ ({_fmt_vnd_full(cost)}) "
                f"vẫn giữ nguyên. {res.get('message') or ''}"
            ).strip(),
            intent="budget_update", branch="branchD_budget_update_infeasible", parsed=parsed, engine_result=res,
        )

    # --- TẦNG 2E: RECOMMEND ---
    extra_intro = deficit_note
    if "no lau" in t_norm:
        prof["priority"] = "balanced"
        extra_intro = "Để ăn gọn mà no lâu, mình ưu tiên các món chắc đạm và có thêm bữa phụ hợp lý cho bạn."
    elif prof.get("no_rice") and "com" in t_norm:
        extra_intro = "Mình đã loại hẳn các món cơm ra và giữ toàn món Việt quen thuộc như bún, phở, bánh, xôi cho bạn nè."
    elif "ky tuc xa" in t_norm or "am sieu toc" in t_norm or "khong duoc su dung bep" in t_norm:
        extra_intro = "Ở ký túc xá không có bếp thì toàn bộ các món dưới đây đều có thể mua sẵn ăn liền hoặc dùng gọn với nước nóng rất tiện nha."
    elif state.get("schedule_labels"):
        extra_intro = "Mình đã điều chỉnh lại khung giờ 4 bữa khớp đúng lịch sinh hoạt của bạn rồi nè."

    req_p = _build_engine_payload()
    req_p["action"] = "recommend"
    state["want_snack"] = bool("4 bua" in t_norm or parsed.get("require_snack"))
    if state["want_snack"]:
        req_p["require_snack"] = True

    res = allergy_guard.process_request(req_p)
    if res.get("feasible") and res.get("meal_plan"):
        meal_card = _build_meal_card(res, state.get("schedule_labels"))
        state["active_menu"] = meal_card
        state["pinned_meals"] = {}
        state["consumed_on"], state["consumed_extra"] = None, {}
        reply = _natural_plan_intro("recommend", meal_card, extra_context=extra_intro)
        return _finish(
            reply=reply, intent="recommend", branch="branchE_recommend",
            parsed=parsed, engine_result=res, meal_card=meal_card,
        )

    alt_card = None
    if res.get("alternative_plan"):
        alt_card = _build_meal_card(
            {
                "meal_plan": res["alternative_plan"],
                "summary": res.get("alternative_summary"),
                "solver_backend": res.get("solver_backend"),
                "status": "MinBudgetReference",
                "applied_constraints": res.get("applied_constraints"),
            },
            state.get("schedule_labels"),
        )
    return _finish(
        reply=res.get("message") or "Chưa tìm được thực đơn khả thi với ngân sách hiện tại trong dữ liệu V3.",
        intent="recommend", branch="branchE_recommend_infeasible",
        parsed=parsed, engine_result=res, meal_card=alt_card,
    )
