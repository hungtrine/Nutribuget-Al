"""NLP Pipeline V2 (TV4), phát triển từ Pipeline V1 của TV3.

Khác V1: từ điển có thêm alias SQLite V4 của TV2, nhiều cấu trúc câu hơn (luật), hiểu thêm cách nói số tiền.
Mô hình SVM giữ nguyên của V1 (chưa huấn luyện lại vì chưa có tập câu huấn luyện của TV3).
Đầu ra giữ các khóa của V1, thêm: spent_so_far, from_food_id, to_food_id.
"""
import importlib.util
import re
import unicodedata
from pathlib import Path

import joblib

BASE_DIR = Path(__file__).resolve().parent
intent_model = joblib.load(BASE_DIR / "intent_svm_v2.joblib")
_spec = importlib.util.spec_from_file_location("nb_entity_extractor_v2", BASE_DIR / "entity_extractor.py")
entity = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(entity)

PLAN = r"\b(?:thuc don|menu|toi uu|lich an|goi y|de xuat|xep (?:bua|lich|giup)|an gi|an sao|an the nao|an mon gi|nau gi)\b"
QUESTION = r"\b(?:gia|bao nhieu (?:tien|calo|kcal|dam|protein)|cach (?:nau|lam)|nau (?:the nao|sao)|cong thuc)\b"
SMALL_TALK = (
    r"^(?:xin chao|chao|hello|hi|hey|alo|cam on|thank|thanks|tam biet|bye|ok|oke|okay)\b"
    r"|\b(?:ban|may) (?:la ai|ten gi|ten la gi|lam duoc gi|biet lam gi|giup duoc gi|co the lam gi)\b"
    r"|\bai (?:tao|lam) ra\b|\btroi (?:dep|mua|nang)\b|\bmua (?:to|qua|lon)\b|\bthoi tiet\b"
)


class _Text:
    """Câu gõ có dấu thì so theo chữ có dấu, câu gõ không dấu thì so không dấu ('đổi' khác 'đói')."""

    def __init__(self, raw):
        self.exact = entity.normalize_entity(raw)
        self.plain = entity.normalize_entity(raw, True)
        self.accented = self.exact != self.plain

    def has(self, accented, plain):
        return bool(re.search(accented, self.exact) if self.accented else re.search(plain, self.plain))

    def plain_has(self, pattern):
        return bool(re.search(pattern, self.plain))


def _is_replan(t):
    if t.plain_has(r"\b(?:hom qua|hom kia|tuan truoc)\b") and not t.plain_has(r"\b(?:tinh lai|toi uu lai|xep lai)\b"):
        return False  # chuyện hôm trước, không phải bữa đã ăn hôm nay
    return t.plain_has(r"\b(?:tinh lai|toi uu lai|xep lai|lap lai thuc don|phan con lai|bua con lai|cac bua sau)\b") or t.has(
        r"\b(?:đã|vừa|vừa mới|mới|lỡ) ăn\b(?! chay| kiêng)|\băn\b.{1,40}\brồi\b|\băn hết\b",
        r"\b(?:da|vua|vua moi|moi|lo) an\b(?! chay| kieng)|\ban\b.{1,40}\broi\b|\ban het\b",
    )


def _is_substitute(t):
    if t.plain_has(r"\bdoi (?:sang|thanh|qua|ngan sach)\b.{0,12}\d+ ?(?:k|nghin|ngan|dong|chuc)\b"):
        return False  # đổi ngân sách, không phải đổi món
    return t.has(
        r"\bđổi (?:bữa|món|qua|sang|thành|giúp|giùm|dùm|cái)\b|\bđổi\b.{1,30}\b(?:sang|thành|qua|bằng)\b"
        r"|\bthay (?:món|bữa|thế|giúp|giùm|dùm)\b|\bthay\b.{1,30}\bbằng\b"
        r"|\bmón (?:nào )?khác\b|\b(?:ngán|chán) (?:món|bữa)\b|\bkhông (?:ưng|thích) (?:món|bữa)\b",
        r"\bdoi (?:bua|mon|sang|thanh|giup|gium)\b|\bdoi\b.{1,30}\b(?:sang|thanh|bang)\b"
        r"|\bthay (?:mon|bua|the|giup|gium)\b|\bthay\b.{1,30}\bbang\b"
        r"|\bmon (?:nao )?khac\b|\b(?:ngan|chan) (?:mon|bua)\b|\bkhong (?:ung|thich) (?:mon|bua)\b",
    )


def _wants_food(t):
    return t.has(
        r"\b(?:thèm|thêm|muốn ăn|muốn húp|muốn uống|được ăn|cho (?:mình|tôi|em|tui|xin)|làm (?:tô|dĩa|phần|ly)|khoái|gọi|ăn)\b",
        r"\b(?:them|muon an|muon uong|duoc an|cho (?:minh|toi|em|tui|xin)|lam (?:to|dia|phan|ly)|khoai|goi|an)\b",
    )


def resolve_intent(text, model_intent, entities):
    t = _Text(text)
    if not t.plain:
        return "other", "rule_based"
    plan = t.plain_has(PLAN)
    food = entities["food_status"] != "not_found"
    replan, substitute = _is_replan(t), _is_substitute(t)
    if plan and t.plain_has(QUESTION) and entities["budget"] is None and not t.plain_has(r"\b(?:len|tao|lap|toi uu|goi y|xep)\b"):
        plan = False  # hỏi về thực đơn đang có
    action = plan or replan or substitute

    if not action and (t.plain_has(QUESTION) or (t.plain_has(SMALL_TALK) and not food and not entities["amount_candidates"])):
        return "other", "rule_based"
    if replan:
        return "replan", "rule_based"
    if substitute:
        return "substitute", "rule_based"
    if plan:
        return "recommend", "rule_based"
    if food and t.plain_has(r"\bhom qua\b"):
        return "recommend", "rule_based"  # nhắc món hôm qua, không phải đang thèm
    if food and _wants_food(t) and not t.plain_has(r"\bco (?:can|nen|duoc)\b"):
        return "craving", "rule_based"
    if t.has(r"\b(?:muốn ăn|thèm|thêm món|cho (?:mình|tôi) ăn)\b(?! chay| kiêng)", r"\b(?:muon an|them|them mon|cho (?:minh|toi) an)\b(?! chay| kieng)"):
        return "craving", "rule_based"
    if entities["budget"] and not food:
        return "recommend", "rule_based"
    return model_intent, "svm_char_v2"


def predict_intent(text):
    value = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(text)).lower().strip())
    return str(intent_model.predict([value])[0]) if value else "other"


def nlp_pipeline(text):
    if not isinstance(text, str):
        raise TypeError("Input must be a string")
    ent = entity.extract_entities(text)
    model_intent = predict_intent(text)
    intent, source = resolve_intent(text, model_intent, ent)
    t = _Text(text)
    result = {
        **ent, "raw_message": text, "parser_mode": "local_hybrid_nlu_v2",
        "intent": intent, "model_intent": model_intent, "intent_source": source,
        "allergies": [], "dislikes": [],
    }

    missing = []
    if intent == "recommend" and ent["budget"] is None:
        missing.append("budget")
    elif intent == "craving":
        missing += [k for k in ("food_id", "meal") if ent[k] is None]
    elif intent == "substitute" and not (ent["meal"] or ent["food_id"] or ent["from_food_id"]):
        missing.append("food_or_meal")
    elif intent == "replan":
        missing += [name for key, name in (("food_id", "consumed_food"), ("meal", "consumed_meal")) if ent[key] is None]

    two_foods_ok = intent == "substitute" and ent["from_food_id"] and ent["to_food_id"]
    reasons = [
        f"{field}: {ent[field]}" for field in ("food_status", "meal_status", "budget_status", "category_status")
        if ent[field] in ("ambiguous_or_multiple", "invalid_amount", "needs_context") and not (field == "food_status" and two_foods_ok)
    ]
    if ent["compatibility_status"] == "incompatible":
        reasons.append("food_meal_incompatible")
    if t.has(
        r"\b(?:đừng|không cần|khỏi cần|khỏi|thôi khỏi)\s+(?:tối ưu|lên|lập|tạo|xếp|gợi ý|đổi|thay|tính lại)\b",
        r"\b(?:dung|khong can|khoi can|khoi|thoi khoi)\s+(?:toi uu|len|lap|tao|xep|goi y|doi|thay|tinh lai)\b",
    ):
        reasons.append("negated_request")
    if t.plain_has(r"\b(?:di ung|kieng|khong an|khong an duoc|khong cay|an chay)\b"):
        reasons.append("dietary_constraint_requires_review")

    patterns = {
        "recommend": t.plain_has(r"\b(?:len thuc don|tao thuc don|lap thuc don)\b"),
        "craving": t.has(r"\b(?:muốn ăn|thêm món)\b", r"\b(?:muon an|them mon)\b"),
        "substitute": _is_substitute(t),
        "replan": t.plain_has(r"\b(?:tinh lai|toi uu lai|xep lai)\b"),
    }
    actions = [k for k, v in patterns.items() if v]
    if len(actions) > 1 and not (actions == ["craving", "substitute"] and t.plain_has(r"\bkhong muon an\b")):
        reasons.append("multiple_intents")

    needs = bool(missing or reasons)
    result.update({
        "missing_fields": missing,
        "clarification_reasons": list(dict.fromkeys(reasons)),
        "needs_clarification": needs,
        "request_status": "needs_clarification" if needs else "unsupported" if intent == "other" else "parsed",
        "detected_actions": actions,
        "constraint_extraction_supported": False,
        "engine_call_authorized": False,
    })
    return result
