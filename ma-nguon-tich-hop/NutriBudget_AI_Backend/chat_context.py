"""
Ngữ cảnh hội thoại (TV4): hiểu câu dựa trên thực đơn đang có và lượt ngay trước.

NLP (SVM, nlu_parser) chỉ nhìn một câu, nên không biết "bữa sáng ấy" là trả lời cho câu app vừa hỏi, hay
"món đó" là món vừa nhắc. resolve() sửa kết quả NLP theo phiên; dialogue_manager vẫn là nơi gọi engine.

Phiên lưu thêm (đều nằm trong session_state, chỉ có tác dụng ở lượt kế tiếp):
- focus:   bữa/món vừa được hỏi tới, để hiểu "món đó".
- pending: câu app vừa hỏi lại ("đổi bữa nào?", "đã ăn món gì, bữa nào?").
"""
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import allergy_guard
import nlu_parser as nlu
import nutribudget_engine as engine

MEAL_VI = allergy_guard.MEAL_VI
MAIN = ("breakfast", "lunch", "dinner")
_SEP = re.compile(r"[.,;!?\n]+|\b(?:còn|nhưng)\b", re.IGNORECASE)

_MEALS = {
    "breakfast": (r"\bsáng\b", r"\b(?:bua|mon|buoi|an) sang\b|\bsang (?:nay|mai|an|voi|va)\b"),
    "lunch": (r"\btrưa\b", r"\btrua\b"),
    "dinner": (r"\btối\b(?!\s*(?:ưu|đa|thiểu|giản))", r"\b(?:bua|mon|buoi|an) toi\b(?! uu| da)|\btoi (?:nay|mai)\b"),
    "snack": (r"\b(?:bữa|món|ăn) (?:phụ|xế|vặt)\b", r"\b(?:bua|mon|an) (?:phu|xe|vat)\b"),
}
_CHANGE = (
    r"\b(?:đổi|thay|sửa)\b|\bmón (?:nào |gì )?khác\b|\blàm mới\b",
    r"\b(?:doi|thay)\b|\bsua (?:rieng|lai|mon|bua|giup)\b|\bmon (?:nao |gi )?khac\b|\blam moi\b",
)
_ACT = r"(?:doi|thay|sua|tinh lai|len|lap|tao|xep|goi y|toi uu|chinh)"
_KEEP = (
    r"\bgiu (?:nguyen|lai|y|vay|nhu|cai|het|thuc don|menu|mon|bua)\b|\bde (?:vay|nguyen|y)\b|\bthoi khoi\b"
    rf"|\b(?:khong|chua|dung|khoi|khoan|ko|k) (?:can |muon |phai |co |voi |vội )*{_ACT}\b"
)
_THAT_DISH = r"\b(?:mon|cai) (?:do|nay|kia|ay|vua roi)\b|\bdoi no\b|\bno di\b"
_ASK = r"\b(?:khong|hong|hok|ko|gi|nao|sao|bao nhieu|may|the nao|nhi|a)\b"
_MONEY_SPENT = r"\b(?:mat|het|ton|tra|da chi|da tieu|gia)\s*(?:khoang |tam |co )?\d"
_DISLIKE_THEN_CHANGE = re.compile(
    r"((?:không|ko|k|khong)\s+(?:muốn\s+|muon\s+)?(?:thích|thich|ăn|an)\b[^.;!?\n]*?)[,\s]*\b(?:đổi|thay|sửa|doi|thay|sua)\b[^.;!?\n]*",
    re.IGNORECASE,
)


def _accented(raw: str) -> bool:
    return engine.normalize_vi(raw) != re.sub(r"[^\w\s]", " ", raw.lower()).strip() and bool(re.search(r"[^\x00-\x7f]", raw))


def _has(raw: str, pair) -> bool:
    """Câu có dấu thì so có dấu ("đổi" khác "đói"), câu gõ không dấu thì so không dấu."""
    return bool(re.search(pair[0], raw.lower()) if _accented(raw) else re.search(pair[1], engine.normalize_vi(raw)))


def _meals_in(part: str, accented: bool) -> List[str]:
    text = part.lower() if accented else engine.normalize_vi(part)
    return [m for m, pair in _MEALS.items() if re.search(pair[0 if accented else 1], text)]


def _dish_name(food_id: str) -> str:
    return str(engine.df.iloc[engine.food_id_to_index[food_id]]["food_name"])


def _vnd(amount: float) -> str:
    return f"{int(round(float(amount or 0))):,}đ"


def today() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=7)).date().isoformat()


def consumed_meals(state: Dict[str, Any]) -> Dict[str, str]:
    """Bữa chính đã báo là ăn rồi trong thực đơn đang có, chỉ tính trong ngày (giờ Việt Nam)."""
    if state.get("consumed_on") != today():
        return {}
    meals = (state.get("active_menu") or {}).get("meals") or []
    return {m["meal"]: str(m["food_id"]) for m in meals if m.get("meal_status") == "consumed" and m.get("meal") in MAIN}


def _clean_dislikes(parsed: Dict[str, Any], message: str) -> None:
    """"Món trưa không thích lắm, đổi sang cơm gà" không có nghĩa là ghét thịt gà."""
    if not parsed.get("dislikes") or not _DISLIKE_THEN_CHANGE.search(message):
        return
    found = nlu.extract_allergies_and_dislikes(_DISLIKE_THEN_CHANGE.sub(r"\1", message))["dislikes"]
    parsed["dislikes"] = [
        d for d in found
        if d in parsed["dislikes"] or not re.match(r"(?:lam|cho lam|may|mon|bua|cai|no)\b", engine.normalize_vi(d))
    ]
    parsed["dislikes"] = [d for d in parsed["dislikes"] if not re.match(r"(?:lam|cho lam|may|mon|bua|cai|no)\b", engine.normalize_vi(d))]


def _to_mutation(parsed: Dict[str, Any], meal: Optional[str]) -> Dict[str, Any]:
    mut = {"meal": meal, "target_day": None, "from_phrase": None, "to_phrase": None, "from_category": None,
           "to_category": None, "to_cooking": None, "to_taste": None, "to_dish": None, "meal_unknown": meal is None}
    parsed.update(intent="mutate_slot", mutation=mut, meal=meal, food_id=None, food_name=None, craving_query=None)
    return mut


def _set_dish(mut: Dict[str, Any], food_id: str) -> None:
    row = engine.df.iloc[engine.food_id_to_index[food_id]]
    allowed = str(row["meal_type"]).split("|")
    mut.update(
        to_dish={"food_id": food_id, "food_name": str(row["food_name"]), "allowed_meals": allowed, "default_meal": allowed[0]},
        to_phrase=str(row["food_name"]), to_category=None, to_cooking=None, to_taste=None,
    )


def _has_target(mut: Dict[str, Any]) -> bool:
    return any(mut.get(k) for k in ("to_dish", "to_category", "to_cooking", "to_taste", "to_phrase"))


def _answer(parsed: Dict[str, Any], text: str, intent: str = "other") -> None:
    parsed.update(intent=intent, context_reply=text, clarification=None, mutation=None)


def _allergen_answer(dish_ids: List[str], asked: List[Any]) -> str:
    """Chỉ nói lại nhãn đang có; không bao giờ khẳng định món an toàn."""
    names = ", ".join(n for n, _ in asked)
    groups = [g for _, g in asked if g]
    lines = []
    for fid in dish_ids:
        row = engine.df.iloc[engine.food_id_to_index[fid]]
        name, label = str(row["food_name"]), str(row.get("allergens") or "Chưa xác định")
        words = engine.normalize_vi(label).replace("/", " ").split()
        if engine.normalize_vi(label) == allergy_guard.UNKNOWN_LABEL:
            lines.append(f"{name}: dữ liệu chưa xác định dị nguyên, nên mình không khẳng định được là có hay không có {names}.")
        elif not groups:
            lines.append(f"{name}: dữ liệu không có nhãn riêng cho {names}. Nguyên liệu đang ghi: {row.get('ingredients')}.")
        elif any(engine._has_token(words, allergy_guard.GROUPS[g][0]) for g in groups):
            lines.append(f"{name}: có thể có {names}, vì nhãn dị nguyên đang ghi \"{label}\".")
        else:
            lines.append(f"{name}: nhãn dị nguyên ghi \"{label}\", không ghi {names}. Nhãn có thể chưa đủ.")
    return (
        " ".join(lines) + f" Nếu bạn dị ứng, hãy hỏi quán trước khi ăn, và nhắn \"mình dị ứng {asked[0][0]}\" "
        "để mình loại các món không đạt."
    )


def resolve(parsed: Dict[str, Any], message: str, state: Dict[str, Any]) -> Dict[str, Any]:
    turn = state.get("turn_count", 0)
    focus, pending = state.pop("focus", None), state.pop("pending", None)
    focus = focus if focus and focus.get("turn") == turn - 1 else {}
    pending = pending if pending and pending.get("turn") == turn - 1 else {}

    ent = parsed.pop("nlp_entities", None) or {}
    raw, t = str(message), engine.normalize_vi(message)
    accented = _accented(raw)
    menu = (state.get("active_menu") or {}).get("meals") or []
    in_menu = {str(m.get("food_id")): m["meal"] for m in menu}
    foods = [f for f in ent.get("food_candidates") or [] if f in engine.food_id_to_index]
    food = ent.get("food_id") if ent.get("food_id") in engine.food_id_to_index else None
    meals = _meals_in(raw, accented)
    amounts = nlu.extract_money_mentions(raw)
    has_money = bool(amounts or parsed.get("budget") or parsed.get("spent_so_far"))
    change = _has(raw, _CHANGE)
    ate = parsed["intent"] == "replan" or _has(
        raw, (r"\b(?:đã|vừa|mới|lỡ) ăn\b|\băn\b.{1,40}\brồi\b", r"\b(?:da|vua|moi|lo) an\b|\ban\b.{1,40}\broi\b"))
    _clean_dislikes(parsed, raw)
    personal = parsed.get("allergies") or parsed.get("allergies_removed") or parsed.get("profile_updates")
    if personal or parsed.get("clarification") == "which_allergen" or parsed.get("target_day") or (parsed.get("days_count") or 1) > 1:
        return parsed

    def set_focus(meal: Optional[str], food_id: Optional[str]) -> None:
        state["focus"] = {"turn": turn, "meal": meal, "food_id": food_id}

    # 1. Tiền đã tiêu ("ăn cơm sườn mất 30k rồi") không phải là ngân sách mới
    if ate and len(amounts) == 1 and re.search(_MONEY_SPENT, t) and parsed.get("budget") == amounts[0]["amount"]:
        parsed["spent_so_far"], parsed["budget"] = amounts[0]["amount"], None
    said_meal = meals[0] if len(meals) == 1 else None
    if pending.get("kind") == "consumed" and food and said_meal and not change:
        parsed.update(intent="replan", clarification=None, craving_query=None, food_id=None, food_name=None)
        ate = True
    if parsed["intent"] == "replan" and food and said_meal in MAIN and not parsed.get("consumed_meals"):
        if said_meal in str(engine.df.iloc[engine.food_id_to_index[food]]["meal_type"]).split("|"):
            parsed["consumed_meals"] = {said_meal: food}
            parsed["clarification"] = None

    # 2. "Nay chỉ có 7 chục thôi, tính lại": đổi ngân sách cả ngày, khác với "còn 40k" là số tiền còn lại
    remaining = re.search(r"\bcon\b", t) and not re.search(r"\b(?:giam|xuong|ha) con\b", t)
    if (parsed["intent"] == "replan" and parsed.get("budget") and not remaining and not parsed.get("spent_so_far")
            and not parsed.get("consumed_meals") and not parsed.get("excluded_meals")):
        parsed.update(intent="recommend", clarification=None)
    parsed["budget_is_remaining"] = bool(remaining and parsed["intent"] == "replan" and parsed.get("budget"))

    # 3. Thực đơn có bữa phụ
    if parsed["intent"] == "recommend" and re.search(r"\b(?:bua phu|bua xe|an vat)\b", t):
        parsed["require_snack"] = not re.search(r"\b(?:khong|khoi|bo|ko|dung)(?: \w+)? (?:bua phu|bua xe|an vat)\b", t)

    # 4. Câu hỏi ngân sách
    if not has_money and re.search(r"\bngan sach\b", t) and re.search(r"\b(?:bao nhieu|may|nhieu khong)\b", t) and not change:
        reply = f"Ngân sách hiện tại của bạn là {_vnd(state['profile']['budget'])}/ngày."
        if menu:
            cost = sum(float(m.get("price") or 0) for m in menu)
            reply += f" Thực đơn đang có hết khoảng {_vnd(cost)}."
        _answer(parsed, reply + " Muốn đổi, bạn nhắn ví dụ \"đổi ngân sách thành 90k\" nhé.", "budget_check")
        return parsed

    # 5. Câu hỏi về món: nói lại dữ liệu, không lập hay đổi thực đơn
    if not has_money and not change and not ate:
        refers = bool(re.search(r"\b(?:mon|cai) (?:do|nay|kia|ay)\b", t))
        dishes = [food] if food else [focus["food_id"]] if refers and focus.get("food_id") else []
        m = re.search(r"\b(?:có|chứa|dính|co|chua|dinh)\s+((?:(?!\b(?:có|chứa)\b).){2,30}?)\s+(?:không|hông|hong|hok|ko|khong|k)\b", raw.lower())
        asked = allergy_guard._match_terms(re.findall(r"[^\W_]+", m.group(1)))[0] if m else []
        if asked:
            if not dishes and re.search(r"\b(?:thuc don|menu)\b", t):
                dishes = list(in_menu)
            elif not dishes and said_meal in in_menu.values():
                dishes = [f for f, slot in in_menu.items() if slot == said_meal]
            if dishes:
                set_focus(in_menu.get(dishes[0]), dishes[0])
                _answer(parsed, _allergen_answer(dishes, asked))
                return parsed
            if refers:
                _answer(parsed, "Bạn đang hỏi món nào? Bạn ghi tên món giúp mình, ví dụ: \"Phở gà có đậu phộng không?\".", "clarify")
                return parsed
        if dishes and re.search(r"\b(?:thong tin|chi tiet|bao nhieu|may (?:calo|kcal|tien|gam|g))\b", t):
            parsed.update(intent="other", asked_food_id=dishes[0], clarification=None)
            set_focus(in_menu.get(dishes[0]), dishes[0])
            return parsed
        if menu and re.search(r"\b(?:co|la|gom)(?: nhung| cac)? (?:mon )?(?:gi|nao)\b", t) and (
                len(meals) == 1 or (not meals and re.search(r"\b(?:thuc don|menu)\b", t))):
            shown = [x for x in menu if not meals or x["meal"] == meals[0]]
            if shown:
                _answer(parsed, "; ".join(
                    f"{MEAL_VI[x['meal']].capitalize()}: {x['food_name']} ({float(x['calories']):.0f} kcal, {_vnd(x['price'])})" for x in shown
                ) + ". Bạn muốn đổi thì nhắn mình nhé.")
                set_focus(meals[0] if meals else None, str(shown[0]["food_id"]) if meals else None)
            else:
                _answer(parsed, f"Thực đơn hiện tại chưa có {MEAL_VI[meals[0]]}. Bạn muốn thêm thì nhắn \"đổi {MEAL_VI[meals[0]]} sang trái cây\" nhé.")
            return parsed

    # 6. Tách vế: bữa nào cần đổi, bữa nào giữ nguyên
    to_change, to_keep, keeps, changes = [], [], False, False
    for part in filter(None, (p.strip() for p in _SEP.split(raw))):
        kept = bool(re.search(_KEEP, engine.normalize_vi(part)))
        changed = not kept and bool(re.search(_CHANGE[0 if accented else 1], part.lower() if accented else engine.normalize_vi(part)))
        found = _meals_in(part, accented)
        (to_keep if kept else to_change).extend(found)
        keeps, changes = keeps or kept, changes or changed
    to_change = [m for m in dict.fromkeys(to_change) if m not in to_keep]

    # 7. "Thôi khỏi, giữ menu hiện tại đi": không làm gì
    if keeps and not changes and not has_money and not ate and parsed["intent"] in ("recommend", "other", "mutate_slot", "craving") \
            and not parsed.get("dislikes") and not re.search(r"\b(?:tinh lai|toi uu lai|muon an|them)\b", re.sub(_KEEP, " ", t)):
        parsed.update(intent="other", clarification="negated_request", mutation=None)
        return parsed
    if has_money and parsed["intent"] != "mutate_slot":
        return parsed
    if parsed["intent"] == "replan" and not (changes and not food):
        return parsed

    # 8. Trả lời cho câu "bạn muốn đổi bữa nào?"
    if pending.get("kind") == "swap" and parsed["intent"] != "mutate_slot" and len(t.split()) <= 9:
        slot = said_meal or next((in_menu[f] for f in foods if f in in_menu), None)
        if slot:
            mut = _to_mutation(parsed, slot)
            mut.update({k: v for k, v in (pending.get("mutation") or {}).items() if k.startswith("to_")})
            if food and food not in in_menu:
                _set_dish(mut, food)
            parsed["clarification"] = None
            return parsed

    # 9. "Bữa phụ mình muốn ăn trái cây": đổi bữa đó sang nhóm món, nếu đang có thực đơn
    if parsed["intent"] == "craving" and menu and len(to_change) == 1:
        query = parsed.get("craving_query") or ""
        category = None if food or parsed.get("food_id") else nlu.detect_category_from_phrase(query)
        if category:
            _to_mutation(parsed, to_change[0]).update(to_category=category, to_phrase=category)
        elif food and re.search(r"\bthay\b", t):
            _set_dish(_to_mutation(parsed, to_change[0]), food)
        return parsed

    # 10. Câu xin đổi món mà NLP chưa nhận ra
    whole_menu = re.search(r"\b(?:doi|thay|sua|lam moi)\s+(?:lai\s+|ca\s+)?(?:thuc don|menu)\b|\b(?:thuc don|menu) khac\b", t)
    if parsed["intent"] in ("recommend", "other", "replan") and menu and changes and not whole_menu and (
            len(to_change) == 1 or any(f in in_menu for f in foods) or re.search(_THAT_DISH, t)):
        mut = _to_mutation(parsed, to_change[0] if len(to_change) == 1 else None)
        mut["from_food_id"] = next((f for f in foods if f in in_menu), None)
        parsed["clarification"] = None

    if parsed["intent"] == "mutate_slot":
        mut = parsed["mutation"] = dict(parsed.get("mutation") or {})
        if to_change and mut.get("meal") not in to_change[:1]:
            mut["meal"] = parsed["meal"] = to_change[0]
        # "muốn ăn đậu hũ kho nấm thay món cũ": món vừa nêu là món muốn đổi sang
        if food and not _has_target(mut) and re.search(r"\b(?:muon an|them|thich an|cho (?:minh|tui|toi))\b.*\bthay\b", t):
            _set_dish(mut, food)
            mut["from_food_id"] = None
        if not to_change:
            if re.search(_THAT_DISH, t) and focus.get("meal"):
                mut.update(meal=focus["meal"], meal_unknown=False)
                parsed["meal"] = focus["meal"]
            elif not _has_target(mut):
                mut["meal_unknown"] = True
                mut["from_food_id"] = mut.get("from_food_id") or next((f for f in foods if f in in_menu), None)
        else:
            mut["meal_unknown"] = False
        if len(to_change) > 1:
            rest = " và ".join(MEAL_VI[m] for m in to_change[1:])
            parsed["context_note"] = f"Mình đổi từng bữa một, bạn nhắn tiếp \"đổi {MEAL_VI[to_change[1]]}\" để mình đổi {rest} nhé."
    return parsed


def remember_question(parsed: Dict[str, Any], state: Dict[str, Any]) -> None:
    """Ghi lại câu app vừa hỏi để lượt sau hiểu câu trả lời ngắn."""
    turn, asked = state.get("turn_count", 0), parsed.get("clarification")
    if asked == "which_meal":
        state["pending"] = {"turn": turn, "kind": "swap", "mutation": parsed.get("mutation") or {}}
    elif asked == "consumed_meal":
        state["pending"] = {"turn": turn, "kind": "consumed"}
