"""
Adapter NLU (TV4): ghép NLP Pipeline (nlp_v3/, luật của TV4 + SVM V3 của TV3) với nlu_parser.py đang chạy.

Nguyên tắc: nlu_parser vẫn là nền (dị ứng, nhiều ngày, đổi bữa, hồ sơ, ngân sách); NLP chỉ bổ sung
ở những chỗ nó làm tốt hơn. Thư mục nlp_v1/ là file gốc của TV3, giữ nguyên.

Thay bản NLP mới: đặt vào một thư mục khác (ví dụ nlp_v4/) rồi đặt biến môi trường NLP_MODEL_DIR=nlp_v4.
Bản mới cần giữ hàm nlp_pipeline(text) -> dict như V1.
Quay về V2: NLP_MODEL_DIR=nlp_v2. Quay về V1: NLP_MODEL_DIR=nlp_v1. Quay về parser cũ: NLU_ENGINE=rules.
Nếu không nạp được mô hình, app tự dùng parser cũ và /health báo nlp_engine="rules_fallback".
"""
import importlib.util
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import allergy_guard
import nlu_parser as nlu
import nutribudget_engine as engine

log = logging.getLogger("nutribudget.nlu")
BASE_DIR = Path(__file__).resolve().parent

_pipeline = None
_status = "rules"

PLAN_WORDS = (
    "thuc don", "an gi", "goi y", "toi uu", "de xuat", "xep lich", "len lich", "lich an",
    "muon an", "them", "doi ", "thay ", "replan", "tinh lai",
)


def _load() -> None:
    global _pipeline, _status
    _pipeline, _status = None, "rules"
    if os.getenv("NLU_ENGINE", "hybrid").strip().lower() == "rules":
        return
    folder = Path(os.getenv("NLP_MODEL_DIR", "").strip() or "nlp_v3")
    if not folder.is_absolute():
        folder = BASE_DIR / folder
    try:
        spec = importlib.util.spec_from_file_location("nb_tv3_nlp_pipeline", folder / "nlp_pipeline.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.nlp_pipeline("xin chào")
        _pipeline, _status = module.nlp_pipeline, f"hybrid:{folder.name}"
    except Exception:
        log.exception("Không nạp được NLP trong %s, dùng nlu_parser cũ", folder)
        _status = "rules_fallback"


_load()


def get_status() -> str:
    return _status


def _says_dinner(raw: str) -> bool:
    """Người dùng có thật sự nói tới bữa tối không ('tối ưu' và 'tôi ăn' thì không)."""
    low = raw.lower()
    if re.search(r"\btối\b(?!\s*(?:ưu|đa|thiểu|giản))", low):
        return True
    has_accent = engine.normalize_vi(low) != re.sub(r"\s+", " ", low).strip()
    return not has_accent and bool(re.search(r"\b(?:bua toi|an toi|buoi toi|toi nay|toi mai)\b", low))


def _has_details(p: Dict[str, Any]) -> bool:
    keys = ("budget", "calories_target", "days_count", "target_day", "meal", "allergies", "dislikes", "diet",
            "priority", "max_spicy", "no_rice", "exclude_cooking_methods", "avoid_yesterday",
            "profile_updates", "meal_count_request", "spent_so_far")
    return any(p.get(k) not in (None, False, [], {}) for k in keys)


def _merge(parsed: Dict[str, Any], v1: Dict[str, Any], raw: str) -> Dict[str, Any]:
    text = engine.normalize_vi(raw)
    reasons = v1.get("clarification_reasons") or []
    by_rule = v1.get("intent_source") == "rule_based"
    intent = v1.get("intent")

    # 0. "món tối", "bữa trưa" không phải là món bị ghét ("không thích món tối, đổi giúp")
    if parsed.get("dislikes"):
        parsed["dislikes"] = [d for d in parsed["dislikes"] if not re.match(r"(?:mon|bua)\b", engine.normalize_vi(d))]

    # 1. "Tối ưu thực đơn" không phải là bữa tối (Contract §5)
    if parsed["intent"] in ("recommend", "multiday") and parsed.get("meal") == "dinner" and not _says_dinner(raw):
        parsed["meal"] = None
    # "Tối ưu lại ... bữa còn lại" cũng vậy: hiểu nhầm thành bữa tối thì bữa tối bị bỏ khỏi thực đơn
    if parsed["intent"] == "replan" and parsed.get("excluded_meals") == ["dinner"] and not _says_dinner(raw):
        parsed["meal"], parsed["excluded_meals"] = None, []

    # 1b. Parser cũ so không dấu nên nhầm "đói" với "đổi", và "đổi sang 90k" thành đổi món
    if parsed["intent"] == "mutate_slot" and intent != "substitute" and "from_food_id" in v1:
        hungry = re.search(r"\bđói\b", raw.lower()) and not re.search(r"\b(?:đổi|thay)\b", raw.lower())
        if hungry or (intent == "recommend" and v1.get("budget")):
            parsed.update(intent="recommend", mutation=None, meal=None, food_id=None, food_name=None)
    # 1c. "Hôm qua ăn phở gà rồi" không phải là đang thèm phở gà
    if parsed["intent"] == "craving" and intent == "recommend" and by_rule and "hom qua" in text:
        parsed.update(intent="recommend", craving_query=None, food_id=None, food_name=None, avoid_yesterday=True)

    if parsed["intent"] == "recommend":
        if "negated_request" in reasons:
            parsed["intent"], parsed["clarification"] = "other", "negated_request"
        # 2. Chào hỏi / câu ngoài phạm vi: không lập thực đơn
        elif intent == "other" and not _has_details(parsed) and (by_rule or not any(k in text for k in PLAN_WORDS)):
            parsed["intent"] = "other"
            if v1.get("food_id") in engine.food_id_to_index and re.search(r"\b(?:gia|bao nhieu|calo|kcal|dam|protein)\b", text):
                parsed["asked_food_id"] = v1["food_id"]
        # 3. "Vừa ăn ..., tính lại" là replan
        elif intent == "replan" and by_rule and (
            "replan" in (v1.get("detected_actions") or []) or (v1.get("food_id") and v1.get("meal"))
        ):
            parsed["intent"] = "replan"
        elif intent == "craving" and by_rule and v1.get("food_id") in engine.food_id_to_index:
            parsed["intent"] = "craving"  # món cụ thể được bước 5 điền
        elif intent == "substitute" and by_rule and ("from_food_id" in v1) and (v1.get("meal") or v1.get("from_food_id")):
            parsed["intent"] = "mutate_slot"
            parsed["mutation"] = _mutation(v1)
            parsed["meal"] = v1.get("meal")

    # 3b. Cách nói số tiền mà parser cũ không đọc được ("7 chục", "1 trăm")
    if parsed.get("budget") is None and v1.get("budget"):
        parsed["budget"] = float(v1["budget"])

    # 3c. Đổi món: món đích khớp chính xác, và không tự chọn bữa tối khi người dùng chưa nói bữa nào
    if parsed["intent"] == "mutate_slot" and intent == "substitute" and "from_food_id" in v1:
        mut = parsed["mutation"] = dict(parsed.get("mutation") or {})
        if v1.get("to_food_id") in engine.food_id_to_index:
            dish = _dish(v1["to_food_id"])
            mut.update(to_dish=dish, to_phrase=dish["food_name"], to_category=None, to_cooking=None, to_taste=None)
        mut["from_food_id"] = v1.get("from_food_id")
        has_target = any(mut.get(k) for k in ("to_dish", "to_category", "to_cooking", "to_taste", "to_phrase"))
        mut["meal_unknown"] = v1.get("meal") is None and not (has_target and mut.get("meal") != "dinner")

    # 4. Món đã ăn: chỉ điền khi V1 chắc cả món lẫn bữa và người dùng không tự khai số tiền
    if parsed["intent"] == "replan" and intent == "replan" and parsed.get("budget") is None and parsed.get("spent_so_far") is None:
        if v1.get("food_id") and v1.get("meal") and v1.get("compatibility_status") == "compatible":
            parsed["consumed_meals"] = {v1["meal"]: v1["food_id"]}
        elif "tinh lai" in text and not parsed.get("excluded_meals"):
            parsed["clarification"] = "consumed_meal"

    # 5. Món muốn ăn khớp chính xác tên/alias trong danh mục thì tin V1 hơn khớp gần đúng
    fid = v1.get("food_id")
    if parsed["intent"] == "craving" and fid and fid in engine.food_id_to_index and fid != parsed.get("food_id"):
        row = engine.df.iloc[engine.food_id_to_index[fid]]
        allowed = str(row["meal_type"]).split("|")
        parsed["food_id"], parsed["food_name"] = fid, str(row["food_name"])
        if parsed.get("meal") not in allowed:
            parsed["meal"] = allowed[0]

    parsed["parser_mode"] = f"{parsed.get('parser_mode')}+{_status}"
    parsed["nlp_entities"] = {k: v1.get(k) for k in (
        "intent", "food_id", "food_candidates", "meal", "meal_candidates", "from_food_id", "to_food_id", "spent_so_far")}
    parsed["nlp"] = {k: v1.get(k) for k in (
        "intent", "model_intent", "intent_source", "request_status", "missing_fields", "clarification_reasons")}
    return parsed


def _dish(food_id: str) -> Dict[str, Any]:
    row = engine.df.iloc[engine.food_id_to_index[food_id]]
    allowed = str(row["meal_type"]).split("|")
    return {"food_id": food_id, "food_name": str(row["food_name"]), "allowed_meals": allowed, "default_meal": allowed[0]}


def _mutation(v1: Dict[str, Any]) -> Dict[str, Any]:
    return {"meal": v1.get("meal"), "target_day": None, "from_phrase": None, "to_phrase": None, "from_category": None,
            "to_category": None, "to_cooking": None, "to_taste": None, "to_dish": None}


def resolve_meal_from_menu(parsed: Dict[str, Any], active_meals: list) -> None:
    """'Ngán xôi gà rồi, đổi giúp mình': tìm bữa đang có món đó. Không tìm ra thì hỏi lại."""
    mut = parsed.get("mutation") or {}
    if parsed.get("intent") != "mutate_slot" or not mut.get("meal_unknown"):
        return
    slot = next((m["meal"] for m in active_meals if m.get("food_id") == mut.get("from_food_id")), None)
    if slot:
        mut["meal"] = parsed["meal"] = slot
    else:
        parsed["clarification"] = "which_meal"


def _apply_allergies(parsed: Dict[str, Any], message: str) -> Dict[str, Any]:
    """Dị ứng: thay kết quả của parser cũ (hay dính cả "lên thực đơn 90k", và hiểu "không dị ứng" thành có)."""
    found = allergy_guard.extract_from_text(message)
    parsed["allergies_removed"] = found["removed"]
    if found["mentioned"]:
        parsed["allergies"] = found["allergies"]
        parsed["dislikes"] = [d for d in parsed.get("dislikes") or [] if d not in found["allergies"]]
        if found["unclear"]:
            parsed["clarification"] = "which_allergen"
    return parsed


def parse(message: str, df_foods=None, use_gemini: bool = False) -> Dict[str, Any]:
    # parser cũ hiểu "dị ứng thêm trứng" thành "thèm trứng"
    message = re.sub(r"(dị ứng|di ung)\s+(?:thêm|them)\b", r"\1", str(message), flags=re.IGNORECASE)
    fn = nlu.parse_with_gemini_optional if use_gemini else nlu.parse_vietnamese_query
    parsed = _apply_allergies(fn(message, df_foods=df_foods), str(message))
    if _pipeline is None:
        return parsed
    try:
        return _merge(dict(parsed), _pipeline(str(message)), str(message))
    except Exception:
        log.exception("NLP lỗi khi phân tích câu, dùng nlu_parser cũ")
        return _apply_allergies(fn(message, df_foods=df_foods), str(message))


CLARIFY_REPLIES = {
    "negated_request": "Mình hiểu rồi, mình giữ nguyên chứ không lập hay đổi thực đơn. Khi nào cần bạn cứ nhắn mình nhé.",
    "consumed_meal": (
        "Để tính lại cho đúng, bạn cho mình biết món đã ăn và ăn vào bữa nào nhé, "
        "ví dụ: \"Sáng nay tôi đã ăn cháo trai, tính lại giúp\"."
    ),
    "which_allergen": (
        "Bạn dị ứng với thực phẩm nào? Bạn ghi rõ giúp mình, ví dụ: \"Mình dị ứng tôm và trứng\". "
        "Mình cần biết trước khi gợi ý món."
    ),
    "which_meal": "Bạn muốn đổi bữa nào: sáng, trưa, tối hay bữa phụ? Ví dụ: \"Đổi bữa trưa sang phở gà\".",
    "other": (
        "Chào bạn, mình là NutriBudget AI. Mình giúp lập thực đơn theo ngân sách, thêm món bạn thèm, đổi bữa "
        "và tính lại các bữa sau khi bạn đã ăn. Bạn thử nhắn \"Lên thực đơn hôm nay 70k\" nhé."
    ),
}


_SEAFOOD = r"(?:hai san|do bien)"
# Chữ được phép đứng giữa lời xin và "hải sản": "cho mình thực đơn 80k hôm nay có món hải sản"
_ASK_FILL = (
    r"(?: (?:an|mot|vai|cac|mon|gi|do|nao|co|voi|kem|gom|them|nhieu|lam|tu|cho|minh|toi|em|tui|xin|thuc don|menu|bua|"
    r"sang|trua|chieu|phu|hom|nay|ngay|mai|len|lap|xep|tao|goi y|\d+\w*))*"
)
_ASK_SEAFOOD = re.compile(
    rf"\b(?:muon|them|thich|goi y|de xuat|tim|cho (?:minh|toi|em|tui)|thuc don|menu|mon){_ASK_FILL} (?P<a>{_SEAFOOD})\b"
    rf"|\bco (?P<b>{_SEAFOOD}) (?:gi|nao)\b"
)
# Có một trong các ý này thì không phải đang xin món hải sản (so cả dấu: "bỏ" khác "bò", "sợ" khác "sò")
_NOT_ASK_BEFORE = (
    "không", "ko", "kg", "hông", "chẳng", "chả", "đừng", "tránh", "ghét", "trừ", "bỏ", "kiêng", "cữ", "bớt", "giảm", "ít",
    "hạn chế", "thay", "đổi", "ngán", "ngấy", "sợ", "chán", "giá", "hôm qua", "đã ăn", "vừa ăn", "mới ăn",
)
_NOT_ASK_AFTER = (
    "bị", "ngứa", "mẩn", "mề đay", "đau bụng", "gây", "bao nhiêu", "mấy", "có tốt", "có hại", "có nên", "có được",
)


def _has_phrase(words: List[str], phrases) -> bool:
    for phrase in phrases:
        p = phrase.split()
        if any(all(allergy_guard._same(words[i + j], p[j]) for j in range(len(p))) for i in range(len(words) - len(p) + 1)):
            return True
    return False


def _drop_allergy_words(words: List[str]) -> List[str]:
    """Bỏ đoạn "(bị) dị ứng tôm" để "dị ứng tôm muốn ăn hải sản" còn lại phần xin món."""
    out: List[str] = []
    i = 0
    while i < len(words):
        if [engine.normalize_vi(w) for w in words[i:i + 2]] == ["di", "ung"]:
            while out and engine.normalize_vi(out[-1]) in ("bi", "co", "dang", "hay"):
                out.pop()
            i += 2
            while i < len(words) and engine.normalize_vi(words[i]) not in ("muon", "them", "thich"):
                i += 1
            continue
        out.append(words[i])
        i += 1
    return out


def wants_seafood(raw: str) -> bool:
    """Người dùng đang xin món hải sản nói chung ("món có hải sản").

    Không tính: không ăn/dị ứng/ngán hải sản, kể ăn xong bị ngứa, hỏi "món này có hải sản không". Khi không chắc thì trả
    False để câu đi theo luồng cũ.
    """
    for part in re.split(r"[,.;:!?\n]|\bnhưng\b|\bmà\b|\bnhung\b", allergy_guard._nfc(raw)):
        words = _drop_allergy_words(re.findall(r"[^\W_]+", part))
        t = " ".join(engine.normalize_vi(w) for w in words)
        m = _ASK_SEAFOOD.search(t)
        if not m or re.search(r"\b(?:mon|thuc don|menu) (?:nay|do|kia|tren)\b", t):
            continue
        at = t[: m.start("a") if m.group("a") else m.start("b")].count(" ")
        before, after = words[:at], words[at + 2:]
        if _has_phrase(before, _NOT_ASK_BEFORE) or _has_phrase(after, _NOT_ASK_AFTER):
            continue
        asks_if_any = re.search(rf"\bco mon(?: an)?(?: nao)?(?: co)? {_SEAFOOD}\b", t)  # "có món hải sản không?"
        if after and engine.normalize_vi(after[0]) in ("khong", "ko", "k", "hong", "chua") and not asks_if_any:
            continue
        return True
    return False


def resolve_ingredient_request(parsed: Dict[str, Any], raw: str) -> None:
    """"Món có hải sản", "món có thịt bò": là đang thèm, trước đây bị lập thực đơn chung chung."""
    if (parsed.get("days_count") or 1) > 1 or parsed.get("clarification"):
        return
    query = None
    if parsed.get("intent") in ("recommend", "craving", "other") and not parsed.get("food_id") and wants_seafood(raw):
        query = "hải sản"
    elif parsed.get("intent") == "recommend" and not parsed.get("food_id"):
        m = re.search(r"\b(?:món|mon)(?: ăn| an)? (?:có|co) ([^,.;!?]+)", allergy_guard._nfc(raw))
        if m:
            query = re.split(r"\b(?:nhưng|nhung|mà|cho|giá|dưới|khoảng|tầm|hôm|tối|trưa|sáng|nhé|nhe|nha|đi|ạ|thôi)\b", m.group(1))[0].strip()
            found, rest = allergy_guard._match_terms(re.findall(r"[^\W_]+", query))
            # chỉ gồm nguyên liệu đã biết: "trứng", "thịt gà". Riêng "rau" quá chung, dễ trúng "Sữa chua ... rau má"
            known = bool(found) and not rest and "rau" not in [name for name, _ in found]
            unclear = re.search(r"\b(?:gi|nao|khong|ko)\b", engine.normalize_vi(query))
            if unclear or not (known or (parsed.get("nlp") or {}).get("intent") == "craving"):
                query = None
    if not query:
        return
    dish = nlu.match_dish_in_v3(query, df_foods=engine.df)
    if dish:
        parsed.update(intent="craving", craving_query=query, food_id=dish["food_id"], food_name=dish["food_name"])
        if parsed.get("meal") not in dish["allowed_meals"]:
            parsed["meal"] = dish["default_meal"]


def direct_reply(parsed: Dict[str, Any]) -> Optional[str]:
    """Câu trả lời khi không nên gọi engine (None nếu cứ xử lý bình thường)."""
    if parsed.get("clarification"):
        return CLARIFY_REPLIES[parsed["clarification"]]
    if parsed.get("asked_food_id"):
        r = engine.df.iloc[engine.food_id_to_index[parsed["asked_food_id"]]]
        return (
            f"{r['food_name']}: khoảng {float(r['calories']):.0f} kcal, {float(r['protein']):g}g đạm, giá ước tính "
            f"{int(r['price']):,}đ cho một khẩu phần ({float(r['serving_size_g']):g}g)."
        )
    if parsed.get("intent") == "other":
        return _similar_dishes_reply(parsed.get("raw_message") or "") or CLARIFY_REPLIES["other"]
    return None


_ASK_INFO = r"\b(?:gia(?: ca| tien)?|bao nhieu|may|calo|kcal|calories|tien|dam|protein)\b"
_FILLER = (r"\b(?:cho|minh|toi|tui|em|hoi|mon|mot|1|phan|to|bat|dia|co|la|thi|het|khoang|chua|nang luong|vay|the|nhi|a|nhe|nha"
           r"|ban|oi|luong|trong|cua|an|gam|g)\b")


def _similar_dishes_reply(raw: str) -> Optional[str]:
    """Hỏi giá/calo một tên chung ("phở bò") mà dữ liệu chỉ có món cụ thể hơn: liệt kê các món đó."""
    text = engine.normalize_vi(raw)
    if not re.search(_ASK_INFO, text):
        return None
    name = re.sub(r"[^\w ]", " ", re.sub(_FILLER, " ", re.sub(_ASK_INFO, " ", text))).split()
    if len(name) < 2:
        return None
    phrase = " ".join(name)
    rows = [r for _, r in engine.df.iterrows() if re.search(rf"\b{re.escape(phrase)}\b", engine.normalize_vi(str(r["food_name"])))]
    if not rows:
        return None
    items = "; ".join(f"{r['food_name']} ({float(r['calories']):.0f} kcal, giá ước tính {int(r['price']):,}đ)" for r in rows[:4])
    return f"Mình chưa có đúng tên món đó trong dữ liệu, nhưng có món gần giống: {items}. Số liệu tính cho một khẩu phần."
