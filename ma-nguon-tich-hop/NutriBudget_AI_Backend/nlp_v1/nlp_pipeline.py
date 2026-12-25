
import re
import json
import joblib
import unicodedata
import importlib.util

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

intent_model = joblib.load(
    BASE_DIR / "intent_svm_v2.joblib"
)

spec = importlib.util.spec_from_file_location(
    "entity_extractor",
    BASE_DIR / "entity_extractor.py"
)

entity_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entity_module)


def prepare_text(text):
    text = unicodedata.normalize("NFC", str(text))
    return re.sub(r"\s+", " ", text.lower().strip())


def predict_intent(text):

    normalized_text = prepare_text(text)

    if not normalized_text:
        return "other"

    return str(
        intent_model.predict([normalized_text])[0]
    )


def understand_request(text):

    if not isinstance(text, str):
        raise TypeError("Input must be a string")

    intent = predict_intent(text)
    entities = entity_module.extract_entities(text)

    result = {
        **entities,

        "raw_message": text,
        "parser_mode": "local_svm_char_v2",
        "intent": intent,

        "allergies": [],
        "dislikes": []
    }

    return result


def resolve_intent(text, model_intent):

    normalized = entity_module.normalize_entity(
        text, remove_accent=True
    )

    rules = [
        (
            "other",
            r"^(xin chao|chao ban|hello|alo|hom nay troi dep)[.!? ]*$"
        ),
        (
            "replan",
            r"\b(tinh lai|toi uu lai|lap lai thuc don|an roi|vua an|da an)\b"
        ),
        (
            "substitute",
            r"\b(doi bua|doi mon|thay mon|thay the|doi sang)\b"
        ),
        (
            "recommend",
            r"\b(toi uu thuc don|len thuc don|lap thuc don|tao thuc don)\b"
        ),
        (
            "craving",
            r"\b(muon an|them an|them mon|cho minh an|cho toi an)\b"
        )
    ]

    for intent, pattern in rules:
        if re.search(pattern, normalized):
            return intent, "rule_based"

    return model_intent, "svm_char_v2"


def parse_request(text):

    result = understand_request(text)

    model_intent = result["intent"]

    intent, source = resolve_intent(
        text, model_intent
    )

    result["model_intent"] = model_intent
    result["intent"] = intent
    result["intent_source"] = source
    result["parser_mode"] = "local_hybrid_nlu"

    return result


def validate_request(result):

    result = result.copy()

    intent = result["intent"]

    missing_fields = []
    clarification_reasons = []

    # Required information by intent
    if intent == "recommend":

        if result["budget"] is None:
            missing_fields.append("budget")

    elif intent == "craving":

        if result["food_id"] is None:
            missing_fields.append("food_id")

        if result["meal"] is None:
            missing_fields.append("meal")

    elif intent == "substitute":

        if result["food_id"] is None and result["meal"] is None:
            missing_fields.append("food_or_meal")

    elif intent == "replan":

        if result["food_id"] is None:
            missing_fields.append("consumed_food")

        if result["meal"] is None:
            missing_fields.append("consumed_meal")

    # Ambiguous or invalid entities
    for field in [
        "food_status",
        "meal_status",
        "budget_status",
        "category_status"
    ]:
        if result.get(field) in [
            "ambiguous_or_multiple",
            "invalid_amount",
            "needs_context"
        ]:
            clarification_reasons.append(
                f"{field}: {result[field]}"
            )

    # Food-meal compatibility
    if result.get("compatibility_status") == "incompatible":
        clarification_reasons.append(
            "food_meal_incompatible"
        )

    # Unsupported dietary constraints
    normalized = entity_module.normalize_entity(
        result["raw_message"],
        remove_accent=True
    )

    if re.search(r"\b(di ung|khong an duoc|kieng)\b", normalized):
        clarification_reasons.append(
            "dietary_constraint_requires_review"
        )

    result["missing_fields"] = missing_fields
    result["clarification_reasons"] = clarification_reasons

    result["needs_clarification"] = bool(
        missing_fields or clarification_reasons
    )

    if result["needs_clarification"]:
        result["request_status"] = "needs_clarification"

    elif intent == "other":
        result["request_status"] = "unsupported"

    else:
        result["request_status"] = "parsed"

    return result


def guard_request(result):

    result = result.copy()

    normalized = entity_module.normalize_entity(
        result["raw_message"],
        remove_accent=True
    )

    reasons = list(result["clarification_reasons"])

    # Negative commands
    if re.search(
        r"\b(dung|khong can|thoi khoi)\s+"
        r"(toi uu|len thuc don|doi mon|tinh lai)\b",
        normalized
    ):
        reasons.append("negated_request")

    # Unsupported dietary constraints
    if re.search(
        r"\b(di ung|kieng|khong an duoc|"
        r"khong an|khong cay|an chay)\b",
        normalized
    ):
        reasons.append("dietary_constraint_requires_review")

    # Potentially conflicting actions
    action_patterns = {
        "recommend": r"\b(len thuc don|tao thuc don)\b",
        "craving": r"\b(muon an|them an)\b",
        "substitute": r"\b(doi mon|doi bua|thay mon)\b",
        "replan": r"\b(tinh lai|toi uu lai)\b"
    }

    detected_actions = [
        action
        for action, pattern in action_patterns.items()
        if re.search(pattern, normalized)
    ]

    if len(detected_actions) > 1:
        reasons.append("multiple_intents")

    result["clarification_reasons"] = list(
        dict.fromkeys(reasons)
    )

    result["detected_actions"] = detected_actions
    result["constraint_extraction_supported"] = False
    result["engine_call_authorized"] = False

    if reasons:
        result["needs_clarification"] = True
        result["request_status"] = "needs_clarification"

    return result


def nlp_pipeline(text):
    result = parse_request(text)
    result = validate_request(result)
    return guard_request(result)
