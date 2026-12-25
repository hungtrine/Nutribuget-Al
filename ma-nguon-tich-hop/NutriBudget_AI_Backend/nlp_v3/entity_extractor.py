"""Trích xuất thực thể V2 (TV4), phát triển từ entity_extractor V1 của TV3. Giữ nguyên tên khóa đầu ra của V1."""
import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

data = json.loads(Path(__file__).with_name("entity_dictionary.json").read_text(encoding="utf-8"))
food_catalog = data["food_catalog"]
food_index_exact = data["food_index_exact"]
food_index_no_accent = data["food_index_no_accent"]
category_index = data["category_index"]
category_catalog = data["category_catalog"]
food_meal_map = data["food_meal_map"]
MEAL_TYPES = data["meal_types"]
MAX_ALIAS_WORDS = data["max_alias_words"]

# Từ đơn dễ trùng nghĩa khác khi đứng trước các chữ này ("táo bón", "lê thê")
NOT_FOOD_IF_NEXT = {"táo": {"bón", "bạo"}, "lê": {"thê", "la"}, "đào": {"tạo"}}


def normalize_entity(text, remove_accent=False):
    text = unicodedata.normalize("NFC", str(text)).lower().strip()
    if remove_accent:
        text = "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn").replace("đ", "d")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def has_accent(text):
    return normalize_entity(text) != normalize_entity(text, True)


def extract_food(text):
    exact = normalize_entity(text).split()
    folded = normalize_entity(text, True).split()
    accented = exact != folded
    matches = []
    for start in range(len(exact)):
        for size in range(min(MAX_ALIAS_WORDS, len(exact) - start), 0, -1):
            end = start + size
            phrase, plain = " ".join(exact[start:end]), " ".join(folded[start:end])
            if phrase in food_index_exact:
                if size == 1 and end < len(exact) and exact[end] in NOT_FOOD_IF_NEXT.get(phrase, ()):
                    continue
                ids, method = food_index_exact[phrase], "exact_alias"
            elif plain in food_index_no_accent and (
                size > 1 or (not accented and start > 0 and folded[start - 1] == "an")
            ):
                # Từ đơn không dấu ("tao", "le", "dao") chỉ nhận ngay sau "an" trong câu gõ không dấu
                ids, method = food_index_no_accent[plain], "accent_free_alias"
            else:
                continue
            matches.append({"start": start, "end": end, "matched_alias": phrase, "food_ids": sorted(ids), "method": method})
    matches = [m for m in matches if not any(
        n["start"] <= m["start"] and n["end"] >= m["end"] and n["end"] - n["start"] > m["end"] - m["start"] for n in matches)]
    ids = sorted({i for m in matches for i in m["food_ids"]})
    fid = ids[0] if len(ids) == 1 else None
    return {
        "food_id": fid,
        "food_name": food_catalog[fid]["food_name"] if fid else None,
        "candidate_food_ids": ids,
        "matches": matches,
        "status": "not_found" if not ids else "matched" if fid else "ambiguous_or_multiple",
    }


def extract_substitution(text, matches):
    """'thay A bằng B', 'đổi A sang B': tách món cũ và món mới."""
    tokens = normalize_entity(text).split()
    folded = normalize_entity(text, True).split()
    old = new = None
    for m in matches:
        if len(m["food_ids"]) != 1:
            continue
        before = folded[m["start"] - 1] if m["start"] else ""
        before2 = folded[m["start"] - 2] if m["start"] > 1 else ""
        is_target = before in {"bang", "thanh", "qua"} or (before == "sang" and tokens[m["start"] - 1] != "sáng") or (
            before in {"mon", "to", "dia", "phan", "ly"} and before2 in {"bang", "thanh", "sang", "qua"})
        if is_target:
            new = m["food_ids"][0]
        else:
            old = m["food_ids"][0]
    return {"from_food_id": old, "to_food_id": new}


_MEAL_ACCENTED = {
    "breakfast": r"\bsáng\b(?! tạo| suốt)",
    "lunch": r"\btrưa\b",
    "dinner": r"\btối\b(?! ưu| đa| thiểu| giản)",
    "snack": r"\b(?:bữa|món|ăn|bữa ăn) phụ\b|\bbữa nhẹ\b|\băn (?:nhẹ|vặt|xế|khuya)\b|\bbữa (?:xế|khuya)\b|\bchiều\b(?! cao| dài| rộng)",
}
_MEAL_PLAIN = {
    "breakfast": r"\b(?:bua|buoi|an|hoi|mon) sang\b(?! (?:mon|pho|bun|com))|\bsang (?:nay|mai|an)\b",
    "lunch": r"\btrua\b",
    "dinner": r"\b(?:bua|buoi|an|hoi|mon) toi\b(?! uu| da\b| thieu)|\btoi (?:nay|mai)\b",
    "snack": r"\b(?:bua|mon|an) phu\b|\bbua (?:nhe|xe|khuya)\b|\ban (?:nhe|vat|xe|khuya)\b|\bchieu (?:nay|mai)\b",
}


def extract_meal(text):
    accented = has_accent(text)
    value = normalize_entity(text, not accented)
    rules = _MEAL_ACCENTED if accented else _MEAL_PLAIN
    found = sorted(meal for meal, pattern in rules.items() if re.search(pattern, value))
    return {
        "meal": found[0] if len(found) == 1 else None,
        "meal_candidates": found,
        "status": "not_found" if not found else "matched" if len(found) == 1 else "ambiguous_or_multiple",
    }


_MONEY = re.compile(
    r"(?<![\w.,+\-−])([+\-−]?\d+(?:[.,]\d+)*)\s*"
    r"(tram (?:nghin|ngan|k)|tram(?!\s*(?:g|gram|gam|ml|calo|kcal|mon)\b)|chuc(?!\s*(?:mon|qua|trai|nguoi|ngay|kg|bua)\b)(?: (?:nghin|ngan|k))?"
    r"|nghin dong|ngan dong|nghin|ngan|k|vnd|dong|d)(?!\w)"
)
_UNIT = {"tram": 100_000, "chuc": 10_000, "nghin": 1000, "ngan": 1000, "k": 1000}


def parse_money(number, unit):
    if number[0] in "+-−":
        return None
    grouped = re.fullmatch(r"\d{1,3}(?:\.\d{3})+|\d{1,3}(?:,\d{3})+", number)
    scale = _UNIT.get(unit.split()[0], 1)
    if scale > 1:
        if grouped or not re.fullmatch(r"\d+(?:[.,]\d+)?", number):
            return None
        value = float(number.replace(",", ".")) * scale
    elif grouped:
        value = float(re.sub(r"[.,]", "", number))
    elif number.isdigit():
        value = float(number)
    else:
        return None
    return int(round(value)) if value > 0 and abs(value - round(value)) < 1e-6 else None


def extract_budget(text):
    plain = unicodedata.normalize("NFD", str(text).lower())
    plain = "".join(c for c in plain if unicodedata.category(c) != "Mn").replace("đ", "d").replace("₫", "d")
    result = {"budget": None, "spent": None, "amount_candidates": [], "status": "not_found"}

    if re.search(r"\d+\s*(?:k|nghin|ngan)?\s*(?:den|toi|-|–)\s*\d+(?:[.,]\d+)?\s*(?:k|nghin|ngan|dong|d|chuc)\b", plain):
        return {**result, "status": "ambiguous_or_multiple"}

    free = []
    for m in _MONEY.finditer(plain):
        amount = parse_money(*m.groups())
        if amount is None:
            return {**result, "status": "invalid_amount"}
        result["amount_candidates"].append(amount)
        before = plain[max(0, m.start() - 14):m.start()]
        if re.search(r"\b(?:het|da tieu|da chi|ton|mat)\s*(?:khoang|tam)?\s*$", before):
            result["spent"] = amount
        else:
            free.append(amount)

    if not result["amount_candidates"]:
        return result
    if not free:
        return {**result, "status": "needs_context"}  # chỉ có số tiền đã tiêu
    if len(set(free)) > 1:
        return {**result, "status": "ambiguous_or_multiple"}

    whole_day = re.search(r"\b(?:ngan sach|budget|thuc don|menu|ca ngay|mot ngay|moi ngay|1 ngay|hom nay|ngay mai)\b|/\s*ngay", plain)
    one_item = re.search(r"\b(?:gia|bao nhieu|moi bua|mot bua|1 bua|moi mon|mon nao)\b|/\s*bua", plain)
    one_meal = extract_meal(text)["meal"] and result["spent"] is None and not re.search(r"\bcon\b", plain)
    if one_item or (one_meal and not whole_day):
        return {**result, "status": "needs_context"}
    return {**result, "budget": free[0], "status": "matched"}


def extract_category(text, food_matches):
    tokens = normalize_entity(text, True).split()
    found = set()
    for alias, ids in category_index.items():
        parts = alias.split()
        for start in range(len(tokens) - len(parts) + 1):
            end = start + len(parts)
            if tokens[start:end] == parts and not any(m["start"] <= start and end <= m["end"] for m in food_matches):
                found.update(ids)
    found = sorted(found)
    cid = found[0] if len(found) == 1 else None
    return {
        "category_id": cid, "category_name": category_catalog.get(cid), "category_candidates": found,
        "status": "not_found" if not found else "matched" if cid else "ambiguous_or_multiple",
    }


def validate_food_meal(food_id, meal):
    allowed = sorted(food_meal_map.get(food_id, []))
    status = ("missing_food" if food_id is None else "missing_meal" if meal is None
              else "compatible" if meal in allowed else "incompatible")
    return {"allowed_meals": allowed, "compatibility_status": status}


def suggest_food_candidates(food_query, threshold=0.75, top_k=3):
    query = normalize_entity(food_query, True)
    if len(query) < 3:
        return []
    scores = {}
    for alias, ids in food_index_no_accent.items():
        score = SequenceMatcher(None, query, alias).ratio()
        if score >= threshold:
            for fid in ids:
                scores[fid] = max(score, scores.get(fid, 0))
    ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:top_k]
    return [{"food_id": f, "food_name": food_catalog[f]["food_name"], "similarity": round(s, 4)} for f, s in ranked]


def extract_entities(text):
    food, meal, budget = extract_food(text), extract_meal(text), extract_budget(text)
    category = extract_category(text, food["matches"])
    compat = validate_food_meal(food["food_id"], meal["meal"])
    warnings = []
    if food["status"] == "ambiguous_or_multiple":
        warnings.append("ambiguous_or_multiple_foods")
    if meal["status"] == "ambiguous_or_multiple":
        warnings.append("ambiguous_or_multiple_meals")
    if budget["status"] in ("invalid_amount", "ambiguous_or_multiple", "needs_context"):
        warnings.append(budget["status"])
    if category["status"] == "ambiguous_or_multiple":
        warnings.append("ambiguous_or_multiple_categories")
    if compat["compatibility_status"] == "incompatible":
        warnings.append("food_meal_incompatible")
    return {
        "raw_message": text,
        "food_id": food["food_id"], "food_name": food["food_name"],
        "meal": meal["meal"], "budget": budget["budget"], "spent_so_far": budget["spent"],
        "category_id": category["category_id"], "category_name": category["category_name"],
        **extract_substitution(text, food["matches"]),
        "food_candidates": food["candidate_food_ids"], "meal_candidates": meal["meal_candidates"],
        "amount_candidates": budget["amount_candidates"],
        "food_status": food["status"], "meal_status": meal["status"],
        "budget_status": budget["status"], "category_status": category["status"],
        "compatibility_status": compat["compatibility_status"],
        "warnings": warnings,
    }
