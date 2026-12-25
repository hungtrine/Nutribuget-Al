
import re
import json
import unicodedata

from pathlib import Path
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher

with open(
    Path(__file__).with_name("entity_dictionary.json"),
    encoding="utf-8"
) as f:
    data = json.load(f)

food_catalog = data["food_catalog"]
food_index_exact = data["food_index_exact"]
food_index_no_accent = data["food_index_no_accent"]
category_index = data["category_index"]
category_catalog = data["category_catalog"]
food_meal_map = data["food_meal_map"]
meal_rules = data["meal_rules"]

MEAL_TYPES = data["meal_types"]
MAX_ALIAS_WORDS = data["max_alias_words"]
MONEY_PATTERN = re.compile(data["money_pattern"])


def normalize_entity(text, remove_accent=False):

    text = unicodedata.normalize("NFC", str(text))
    text = text.lower().strip()

    if remove_accent:
        text = unicodedata.normalize("NFD", text)

        text = "".join(
            c for c in text
            if unicodedata.category(c) != "Mn"
        )

        text = text.replace("đ", "d")

    text = re.sub(r"[^\w\s]", " ", text)

    return re.sub(r"\s+", " ", text).strip()


def extract_food(text):

    exact_tokens = normalize_entity(text).split()

    folded_tokens = normalize_entity(
        text, remove_accent=True
    ).split()

    matches = []

    for start in range(len(exact_tokens)):

        max_size = min(
            MAX_ALIAS_WORDS,
            len(exact_tokens) - start
        )

        for size in range(max_size, 0, -1):

            end = start + size

            exact_phrase = " ".join(
                exact_tokens[start:end]
            )

            folded_phrase = " ".join(
                folded_tokens[start:end]
            )

            if exact_phrase in food_index_exact:

                ids = food_index_exact[exact_phrase]
                method = "exact_alias"

            elif folded_phrase in food_index_no_accent:

                ids = food_index_no_accent[folded_phrase]
                method = "accent_free_alias"

            else:
                continue

            matches.append({
                "start": start,
                "end": end,
                "matched_alias": exact_phrase,
                "food_ids": sorted(ids),
                "method": method
            })

    # Loại bỏ tên món ngắn nằm trong tên món dài hơn
    matches = [
        m for m in matches
        if not any(
            n["start"] <= m["start"]
            and n["end"] >= m["end"]
            and (
                n["start"] < m["start"]
                or n["end"] > m["end"]
            )
            for n in matches
        )
    ]

    candidate_ids = sorted({
        food_id
        for match in matches
        for food_id in match["food_ids"]
    })

    food_id = (
        candidate_ids[0]
        if len(candidate_ids) == 1
        else None
    )

    return {
        "food_id": food_id,
        "food_name": (
            food_catalog[food_id]["food_name"]
            if food_id is not None
            else None
        ),
        "candidate_food_ids": candidate_ids,
        "matches": matches,
        "status": (
            "not_found" if not candidate_ids
            else "matched" if len(candidate_ids) == 1
            else "ambiguous_or_multiple"
        )
    }


def extract_meal(text):

    exact = normalize_entity(text)

    folded = normalize_entity(
        text, remove_accent=True
    )

    matched_meals = set()

    for meal, aliases in meal_rules.items():

        for alias in aliases:

            if re.search(
                rf"\b{re.escape(alias)}\b",
                folded
            ):
                matched_meals.add(meal)
                break

    # Chỉ dùng "tối nay" có dấu để tránh nhầm "tôi nay"
    if re.search(r"\btối (nay|ăn)\b", exact):
        matched_meals.add("dinner")

    candidates = sorted(matched_meals)

    return {
        "meal": candidates[0] if len(candidates) == 1 else None,
        "meal_candidates": candidates,
        "status": (
            "not_found" if len(candidates) == 0
            else "matched" if len(candidates) == 1
            else "ambiguous_or_multiple"
        )
    }


def parse_money(number, unit):

    if number.startswith(("-", "−", "+")):
        return None

    if unit in ["k", "nghin", "ngan", "nghin dong", "ngan dong"]:

        if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", number):
            return None

        value = Decimal(number.replace(",", ".")) * 1000

    else:

        if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", number):

            if "." in number and "," in number:
                return None

            number = number.replace(".", "").replace(",", "")

        elif not number.isdigit():
            return None

        value = Decimal(number)

    if value <= 0 or value != value.to_integral_value():
        return None

    return int(value)


def extract_budget(text):

    text = unicodedata.normalize("NFD", str(text).lower())

    text = "".join(
        c for c in text
        if unicodedata.category(c) != "Mn"
    )

    text = text.replace("đ", "d").replace("₫", "d")

    amounts = []

    for match in MONEY_PATTERN.finditer(text):

        try:
            amount = parse_money(*match.groups())

        except InvalidOperation:
            amount = None

        if amount is None:
            return {
                "budget": None,
                "amount_candidates": amounts,
                "status": "invalid_amount"
            }

        amounts.append(amount)

    if not amounts:
        return {
            "budget": None,
            "amount_candidates": [],
            "status": "not_found"
        }

    if len(amounts) > 1:
        return {
            "budget": None,
            "amount_candidates": amounts,
            "status": "ambiguous_or_multiple"
        }

    budget_context = re.search(
        r"\b(ngan sach|budget|thuc don|ca ngay|mot ngay)\b",
        text
    )

    unclear_context = re.search(
        r"\b(gia|bao nhieu|moi bua|con lai|da tieu|"
        r"khong qua|toi da|khoang|it hon|nhieu hon)\b",
        text
    )

    range_context = re.search(
        r"\d+(?:[.,]\d+)?\s*(?:den|toi|-|–)\s*\d+",
        text
    )

    if not budget_context or unclear_context or range_context:
        return {
            "budget": None,
            "amount_candidates": amounts,
            "status": "needs_context"
        }

    return {
        "budget": amounts[0],
        "amount_candidates": amounts,
        "status": "matched"
    }


def extract_category(text):

    tokens = normalize_entity(
        text, remove_accent=True
    ).split()

    food_matches = extract_food(text)["matches"]

    candidates = set()

    for alias, ids in category_index.items():

        alias_tokens = alias.split()
        size = len(alias_tokens)

        for start in range(len(tokens) - size + 1):

            end = start + size

            if tokens[start:end] != alias_tokens:
                continue

            # Không nhận nhầm nhóm món nằm bên trong tên món
            inside_food = any(
                m["start"] <= start and end <= m["end"]
                for m in food_matches
            )

            if not inside_food:
                candidates.update(ids)

    candidates = sorted(candidates)

    category_id = (
        candidates[0]
        if len(candidates) == 1
        else None
    )

    return {
        "category_id": category_id,
        "category_name": category_catalog.get(category_id),
        "category_candidates": candidates,
        "status": (
            "not_found" if not candidates
            else "matched" if len(candidates) == 1
            else "ambiguous_or_multiple"
        )
    }


def validate_food_meal(food_id, meal):

    allowed_meals = sorted(
        food_meal_map.get(food_id, set())
    )

    if food_id is None:
        status = "missing_food"

    elif food_id not in food_catalog:
        status = "unknown_food"

    elif meal is None:
        status = "missing_meal"

    elif meal not in MEAL_TYPES:
        status = "invalid_meal"

    elif meal in allowed_meals:
        status = "compatible"

    else:
        status = "incompatible"

    return {
        "allowed_meals": allowed_meals,
        "compatibility_status": status
    }


def suggest_food_candidates(
    food_query,
    threshold=0.75,
    top_k=3
):

    query = normalize_entity(
        food_query,
        remove_accent=True
    )

    if len(query) < 3:
        return []

    scores = {}

    for alias, food_ids in food_index_no_accent.items():

        score = SequenceMatcher(
            None, query, alias
        ).ratio()

        if score >= threshold:

            for food_id in food_ids:

                if (
                    food_id not in scores
                    or score > scores[food_id]
                ):

                    scores[food_id] = score

    ranked = sorted(
        scores.items(),
        key=lambda item: (-item[1], item[0])
    )[:top_k]

    return [
        {
            "food_id": food_id,
            "food_name": food_catalog[food_id]["food_name"],
            "similarity": round(score, 4)
        }
        for food_id, score in ranked
    ]


def extract_entities(text):

    food_result = extract_food(text)
    meal_result = extract_meal(text)
    budget_result = extract_budget(text)
    category_result = extract_category(text)

    compatibility = validate_food_meal(
        food_result["food_id"],
        meal_result["meal"]
    )

    warnings = []

    if food_result["status"] == "ambiguous_or_multiple":
        warnings.append("ambiguous_or_multiple_foods")

    if meal_result["status"] == "ambiguous_or_multiple":
        warnings.append("ambiguous_or_multiple_meals")

    if budget_result["status"] in [
        "invalid_amount",
        "ambiguous_or_multiple",
        "needs_context"
    ]:
        warnings.append(budget_result["status"])

    if category_result["status"] == "ambiguous_or_multiple":
        warnings.append("ambiguous_or_multiple_categories")

    if compatibility["compatibility_status"] == "incompatible":
        warnings.append("food_meal_incompatible")

    return {
        "raw_message": text,

        "food_id": food_result["food_id"],
        "food_name": food_result["food_name"],
        "meal": meal_result["meal"],
        "budget": budget_result["budget"],

        "category_id": category_result["category_id"],
        "category_name": category_result["category_name"],

        "food_candidates": food_result["candidate_food_ids"],
        "meal_candidates": meal_result["meal_candidates"],
        "amount_candidates": budget_result["amount_candidates"],

        "food_status": food_result["status"],
        "meal_status": meal_result["status"],
        "budget_status": budget_result["status"],
        "category_status": category_result["status"],

        "compatibility_status": compatibility[
            "compatibility_status"
        ],

        "warnings": warnings
    }
