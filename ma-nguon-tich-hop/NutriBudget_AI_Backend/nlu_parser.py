"""
NutriBudget AI - Vietnamese NLU Parser (V3.0 - Chặng A)
Nâng cấp:
- Nhận diện chính xác lệnh chỉnh sửa tại chỗ ("đổi bữa phụ từ sữa chua thành trái cây",
  "đổi món ăn bữa phụ là trái cây", "đổi bữa sáng ngày thứ 5 giữ nguyên các bữa còn lại").
- Chống xung đột đồng âm tiếng Việt không dấu ('tôi'/'tối', 'sáng'/'sang', 'chay'/'chấy').
- Hỗ trợ ánh xạ nhóm món, cách chế biến và tính chất khẩu vị.
- Tùy chọn nâng cấp sang Gemini Hybrid khi có GEMINI_API_KEY.
"""

import json
import os
import re
import time
import urllib.request
from typing import Any, Dict, List, Optional

import nutribudget_engine as engine


DISH_SYNONYMS = {
    "com tam": "com suon",
    "com suon bi cha": "com suon",
    "banh mi": "banh my",
    "mi quang": "my quang",
    "mi vit tiem": "my vit tiem",
    "mi van than": "my van than",
    "my y": "spaghetti",
    "mi y": "spaghetti",
    "bun bo hue": "bun bo gio heo",
    "trung op la": "xoi trung op la",
    "dau hu": "dau phu",
    "thit heo": "thit lon",
    "lau": "lau hai san",
}

CATEGORY_ALIASES = {
    "Trái cây": ["trai cay", "hoa qua", "qua tuoi"],
    "Sữa & Chế phẩm": ["sua chua", "che pham sua", "do sua", "sua tuoi"],
    "Canh / Súp": ["mon canh", "canh", "sup"],
    "Bún / Phở / Mì": ["bun pho", "bun pho mi", "do nuoc", "mon soi"],
    "Cơm / Xôi / Cháo": ["mon com", "xoi", "chao"],
    "Bánh & Ăn sáng": ["cac loai banh", "banh an sang", "banh my", "banh mi"],
    "Món xào": ["mon xao", "do xao", "xao"],
    "Món mặn / Đạm": ["mon man", "mon dam", "giau dam", "man"],
}

COOKING_ALIASES = {
    "Nấu nước / Hầm": ["mon nuoc", "do nuoc", "nuoc nong", "ham"],
    "Luộc / Hấp": ["do luoc", "mon luoc", "do hap", "mon hap"],
    "Chiên / Rán": ["do chien", "mon chien", "do ran"],
    "Xào": ["do xao", "mon xao"],
    "Kho / Rim": ["do kho", "mon kho", "rim"],
    "Nướng": ["do nuong", "mon nuong"],
}

TASTE_ALIASES = {
    "thanh đạm": ["thanh dam", "nhe bung", "de tieu", "it dau mo"],
    "đậm đà": ["dam da", "man ma"],
    "chua ngọt": ["chua ngot"],
    "ngọt dịu": ["ngot diu", "ngot nhe"],
}

KNOWN_ALLERGEN_TERMS = [
    ("hải sản", ["hai san", "do bien", "tom cua"]),
    ("tôm", ["tom"]),
    ("cua", ["cua"]),
    ("cá", ["ca"]),
    ("mực", ["muc"]),
    ("trứng", ["trung"]),
    ("sữa", ["sua", "lactose"]),
    ("đậu phộng", ["dau phong", "lac"]),
    ("đậu nành", ["dau nanh", "dau phu", "dau hu"]),
    ("gluten", ["gluten", "lua mi"]),
    ("mè", ["me", "vung"]),
    ("thịt gà", ["thit ga", "ga"]),
    ("thịt bò", ["thit bo", "bo"]),
    ("thịt heo", ["thit heo", "thit lon"]),
    ("nội tạng", ["noi tang", "gan", "tim", "long"]),
    ("rau", ["rau xanh", "rau cu", "rau"]),
]

SLOT_LABELS_VI = {
    "breakfast": "Bữa sáng",
    "lunch": "Bữa trưa",
    "dinner": "Bữa tối",
    "snack": "Bữa phụ",
}


def _parse_money_value(num_str: str, unit: str) -> Optional[int]:
    raw = num_str.strip()
    unit_norm = engine.normalize_vi(unit)
    if unit_norm in ("k", "nghin", "ngan"):
        return int(round(float(raw.replace(",", ".")) * 1000))
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", raw):
        return int(re.sub(r"[.,]", "", raw))
    val = float(raw.replace(",", "."))
    if val < 500 and unit_norm == "":
        return int(round(val * 1000))
    return int(round(val))


def extract_money_mentions(text: str) -> List[Dict[str, Any]]:
    pattern = re.compile(
        r"(\d+(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)\s*(k|nghìn|nghin|ngàn|ngan|đồng|dong|vnđ|vnd|đ)\b",
        flags=re.IGNORECASE,
    )
    mentions = []
    for m in pattern.finditer(text):
        amount = _parse_money_value(m.group(1), m.group(2))
        if amount is None or amount <= 0:
            continue
        start = max(0, m.start() - 32)
        mentions.append({
            "amount": amount,
            "raw": m.group(0),
            "prefix": engine.normalize_vi(text[start:m.start()]),
            "span": m.span(),
        })
    return mentions


def extract_calories(text: str) -> Optional[int]:
    m = re.search(
        r"(\d+(?:[.,]\d{3})+|\d{3,4})\s*(?:kcal|calo|calories)\b",
        text,
        flags=re.IGNORECASE,
    )
    if not m:
        return None
    raw = m.group(1)
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", raw):
        return int(re.sub(r"[.,]", "", raw))
    return int(float(raw.replace(",", ".")))


def extract_meal_slot(text_norm: str, raw_text: str = "") -> Optional[str]:
    if any(k in text_norm for k in ("bua phu", "an vat", "an phu", "buoi chieu")):
        return "snack"
    if any(k in text_norm for k in ("bua sang", "an sang", "buoi sang", "sang nay", "sang an")):
        return "breakfast"
    if any(k in text_norm for k in ("bua trua", "an trua", "buoi trua", "trua nay", "trua an")):
        return "lunch"
    if any(k in text_norm for k in ("bua toi", "an toi", "buoi toi", "toi nay", "toi an", "toi mai")):
        return "dinner"
    if raw_text and re.search(r"\bsáng\b", raw_text.lower()):
        return "breakfast"
    if re.search(r"\btrua\b", text_norm):
        return "lunch"
    if raw_text and re.search(r"\btối\b", raw_text.lower()):
        return "dinner"
    if re.search(r"\bphu\b", text_norm):
        return "snack"
    return None


def extract_day_info(text_norm: str) -> Dict[str, Optional[int]]:
    days_count = None
    target_day = None

    m_target = re.search(r"ngay\s*(?:thu\s*)?(\d+)", text_norm)
    if m_target and any(k in text_norm for k in ("ngay thu", "doi", "thay", "giu nguyen")):
        target_day = int(m_target.group(1))

    m_multi = re.search(r"(?:thuc don|an trong|cho|trong|lich an|xep lich an|xep lich|len lich)\s*(\d+)\s*ngay", text_norm)
    if m_multi:
        days_count = int(m_multi.group(1))
    else:
        m_multi2 = re.search(r"(\d+)\s*ngay\s*(?:tiep theo|toi|khong)", text_norm)
        if m_multi2:
            days_count = int(m_multi2.group(1))

    return {"days_count": days_count, "target_day": target_day}


def extract_profile_updates(text: str) -> Dict[str, Any]:
    text_norm = engine.normalize_vi(text)
    updates: Dict[str, Any] = {}

    if re.search(r"\b(?:la nam|gioi tinh nam|nam\s*,?\s*\d{2}\s*tuoi)\b", text_norm):
        updates["gender"] = "male"
    elif re.search(r"\b(?:la nu|gioi tinh nu|nu\s*,?\s*\d{2}\s*tuoi)\b", text_norm):
        updates["gender"] = "female"

    m_age = re.search(r"\b(\d{2})\s*tuoi\b", text_norm)
    if m_age:
        updates["age"] = int(m_age.group(1))

    m_h1 = re.search(r"\b1\s*m\s*(\d{2})\b", text_norm)
    m_h2 = re.search(r"\b(1\d{2}|2[01]\d)\s*cm\b", text_norm)
    if m_h1:
        updates["height"] = 100 + int(m_h1.group(1))
    elif m_h2:
        updates["height"] = int(m_h2.group(1))

    m_w = re.search(r"\b(\d{2,3}(?:[.,]\d)?)\s*kg\b", text_norm)
    if m_w and "giam" not in text_norm[max(0, m_w.start() - 12):m_w.start()]:
        updates["weight"] = float(m_w.group(1).replace(",", "."))

    if "giam mo" in text_norm and any(k in text_norm for k in ("khong muon giam can", "khong giam can")):
        updates["goal"] = "recomp"
    elif any(k in text_norm for k in ("giam can", "giam beo", "siet can")):
        updates["goal"] = "lose"
    elif any(k in text_norm for k in ("tang can", "len can", "tang co")):
        updates["goal"] = "gain"
    elif any(k in text_norm for k in ("giu can", "duy tri can nang", "khong muon tang can")):
        updates["goal"] = "maintain"

    if any(k in text_norm for k in ("khong co nhieu thoi gian nau", "khong co thoi gian nau", "nhanh gon", "it thoi gian nau")):
        updates["quick_prep"] = True

    return updates


def detect_category_from_phrase(phrase: str) -> Optional[str]:
    p_norm = engine.normalize_vi(phrase)
    if not p_norm:
        return None
    for cat, aliases in CATEGORY_ALIASES.items():
        if any(re.search(rf"\b{re.escape(al)}\b", p_norm) for al in aliases):
            return cat
    return None


def detect_cooking_from_phrase(phrase: str) -> Optional[str]:
    p_norm = engine.normalize_vi(phrase)
    if not p_norm:
        return None
    for cook, aliases in COOKING_ALIASES.items():
        if any(re.search(rf"\b{re.escape(al)}\b", p_norm) for al in aliases):
            return cook
    return None


def detect_taste_from_phrase(phrase: str) -> Optional[str]:
    p_norm = engine.normalize_vi(phrase)
    if not p_norm:
        return None
    for taste, aliases in TASTE_ALIASES.items():
        if any(re.search(rf"\b{re.escape(al)}\b", p_norm) for al in aliases):
            return taste
    return None


def extract_allergies_and_dislikes(text: str) -> Dict[str, List[str]]:
    text_norm = engine.normalize_vi(text)
    allergies: List[str] = []
    dislikes: List[str] = []

    allergy_clauses = re.findall(
        r"di ung\s+([a-z0-9\s,]+?)(?:\bnhung\b|\bva muon\b|\bmuon\b|\bthem\b|\bkhong\b|\bvoi\b|\bvay\b|[.;!?]|$)",
        text_norm,
    )
    for clause in allergy_clauses:
        matched_any = False
        for canonical, aliases in KNOWN_ALLERGEN_TERMS:
            if any(re.search(rf"\b{re.escape(al)}\b", clause) for al in aliases):
                if canonical not in allergies:
                    allergies.append(canonical)
                matched_any = True
        if not matched_any:
            for part in re.split(r",|\bva\b", clause):
                p = part.strip()
                if p and len(p) >= 2 and p not in allergies:
                    allergies.append(p)

    dislike_clauses = re.findall(
        r"(?:khong thich an|khong an|ko an|k an|khong thich|ko thich|k thich|khong muon an|tranh an|ghet)\s+([a-z0-9\s,]+?)(?:\bnhung\b|\bva khong\b|\bva muon\b|\btrong \d|\bcho\b|\bngan sach\b|\bvoi\b|\bvay\b|[.;!?]|$)",
        text_norm,
    )
    for clause in dislike_clauses:
        clause = clause.strip()
        if not clause:
            continue
        if "hom qua" in clause or "lai mon" in clause or clause in ("cay", "an sang", "an kieng", "tap the duc"):
            continue
        if any(clause.startswith(sp) for sp in ("cay", "lai", "du ", "kieng", "sang", "cung mot")):
            continue
        found_known = False
        for canonical, aliases in KNOWN_ALLERGEN_TERMS:
            if any(re.search(rf"\b{re.escape(al)}\b", clause) for al in aliases):
                if canonical not in dislikes and canonical not in allergies:
                    dislikes.append(canonical)
                found_known = True
        if not found_known:
            for part in re.split(r",|\bva\b", clause):
                p = part.strip()
                if p and len(p) >= 2 and p not in ("cay", "com", "do luoc", "sang", "an sang") and p not in dislikes:
                    dislikes.append(p)

    return {"allergies": allergies, "dislikes": dislikes}


def match_dish_in_v3(query: str, df_foods=None) -> Optional[Dict[str, Any]]:
    data = df_foods if df_foods is not None else engine.df
    if data is None or data.empty or not query:
        return None

    q_norm = engine.normalize_vi(query)
    if not q_norm or len(q_norm) < 2:
        return None

    expanded = q_norm
    for k, v in DISH_SYNONYMS.items():
        if re.search(rf"\b{re.escape(k)}\b", expanded):
            expanded = re.sub(rf"\b{re.escape(k)}\b", v, expanded)

    q_tokens = q_norm.split()
    exp_tokens = expanded.split()
    best_row = None
    best_score = 0

    for _, row in data.iterrows():
        name_norm = engine.normalize_vi(row["food_name"])
        name_words = name_norm.split()
        ing_norm = engine.normalize_vi(row.get("ingredients", ""))
        all_words = name_words + ing_norm.replace("/", " ").split()

        score = 0
        if name_norm == q_norm:
            score = 100
        elif f" {q_norm} " in f" {name_norm} ":
            score = 92
        elif expanded != q_norm and name_norm == expanded:
            score = 90
        elif expanded != q_norm and f" {expanded} " in f" {name_norm} ":
            score = 86
        elif all(engine._has_token(name_words, t) for t in q_tokens):
            score = 80
        elif expanded != q_norm and all(engine._has_token(name_words, t) for t in exp_tokens):
            score = 76
        elif len(q_tokens) >= 2 and all(engine._has_token(all_words, t) for t in q_tokens):
            score = 58

        if score > best_score:
            best_score = score
            best_row = row

    if best_row is None or best_score < 58:
        return None

    meals = str(best_row["meal_type"]).split("|")
    return {
        "food_id": str(best_row["food_id"]),
        "food_name": str(best_row["food_name"]),
        "category": str(best_row.get("category", "")),
        "price": float(best_row["price"]),
        "calories": float(best_row["calories"]),
        "allowed_meals": meals,
        "default_meal": meals[0] if meals else "lunch",
        "match_score": best_score,
    }


def _extract_mutation_details(text: str, df_foods=None) -> Optional[Dict[str, Any]]:
    text_norm = engine.normalize_vi(text)
    if not any(k in text_norm for k in ("doi ", "thay the", "thay doi", "thay mon", "thay bua", "chuyen bua", "chuyen mon")):
        return None

    meal = extract_meal_slot(text_norm, text)
    day_info = extract_day_info(text_norm)

    # Bảo vệ từ 'sáng' (bữa sáng) khỏi bị nhầm với giới từ 'sang' (đổi sang món...)
    safe_for_to = re.sub(r"\b(?:bữa\s+sáng|buổi\s+sáng|ăn\s+sáng|sáng)\b", "buasang_tok", text.lower())
    safe_norm = engine.normalize_vi(safe_for_to)

    from_phrase = None
    to_phrase = None

    m_from_to = re.search(
        r"\btu\s+([a-z0-9\s]+?)\s+(?:thanh|sang|bang|la)\s+([a-z0-9\s]+?)(?:\bcon\b|\bnhung\b|\bgiu nguyen\b|[.,;!?]|$)",
        safe_norm,
    )
    if m_from_to:
        from_phrase = m_from_to.group(1).strip()
        to_phrase = m_from_to.group(2).strip()
    else:
        m_to = re.search(
            r"\b(?:thanh|sang|bang|la)\s+(?:mon co\s+|mon\s+)?([a-z0-9\s]+?)(?:\bcon\b|\bnhung\b|\bgiu nguyen\b|[.,;!?]|$)",
            safe_norm,
        )
        if m_to:
            cand = m_to.group(1).strip()
            cand = re.sub(r"\s+(?:di|nha|nhe|giup minh|giup toi|giup|voi|oi|ban oi|a)$", "", cand).strip()
            if cand and cand not in ("mon khac", "khac", "mon moi", "moi") and not re.fullmatch(r"ngay(?:\s+thu)?\s+\d+", cand):
                to_phrase = cand

    from_category = detect_category_from_phrase(from_phrase) if from_phrase else None
    to_category = detect_category_from_phrase(to_phrase) if to_phrase else None
    to_cooking = detect_cooking_from_phrase(to_phrase) if to_phrase else None
    to_taste = detect_taste_from_phrase(to_phrase) if to_phrase else None

    to_dish = None
    if to_phrase and not to_category and not to_cooking and not to_taste:
        to_dish = match_dish_in_v3(to_phrase, df_foods=df_foods)

    if not meal and from_category in ("Sữa & Chế phẩm", "Trái cây"):
        meal = "snack"
    if not meal and to_category in ("Trái cây", "Sữa & Chế phẩm"):
        meal = "snack"
    if not meal and to_dish:
        meal = to_dish["default_meal"]

    to_display = to_phrase
    if to_phrase:
        _pretty = {"ca hoi": "cá hồi", "trai cay": "trái cây", "sua chua": "sữa chua", "mon nuoc": "món nước", "com tam": "cơm tấm"}
        to_display = _pretty.get(to_phrase, to_phrase)
    return {
        "meal": meal or "dinner",
        "target_day": day_info["target_day"],
        "from_phrase": from_phrase,
        "to_phrase": to_display,
        "from_category": from_category,
        "to_category": to_category,
        "to_cooking": to_cooking,
        "to_taste": to_taste,
        "to_dish": to_dish,
    }


def _extract_craving_phrase(text: str) -> Optional[str]:
    text_norm = engine.normalize_vi(text)
    if any(k in text_norm for k in ("doi bua", "doi mon", "thay the", "thay doi", "thay mon")):
        return None
    if "khong biet minh muon an" in text_norm or "khong biet an gi" in text_norm:
        return None
    patterns = [
        r"(?<!khong )(?<!ko )(?<!k )(?<!chua )\b(?:them an|them|muon an|thich an)\s+([a-z0-9\s]+?)(?:\bnhung\b|\bkhong\b|\bko\b|\bk an\b|\bvoi\b|\bdu\b|\bngan sach\b|\bcho bua\b|\bbua\b|[.,;!?]|$)",
    ]
    for pat in patterns:
        m = re.search(pat, text_norm)
        if m:
            phrase = m.group(1).strip()
            phrase = re.sub(r"\s+\d+(?:[.,]\d+)?\s*(?:k|nghin|ngan|dong|vnd|d)\b.*$", "", phrase).strip()
            phrase = re.sub(r"\s+(?:xep giup|len giup|tao giup|lam giup|xep thuc don|len thuc don|giup minh|giup toi).*$", "", phrase).strip()
            phrase = re.sub(r"(?:\s+(?:qua|lam|ghe|luon|ban oi|oi|nha|nhe|di|a))+$", "", phrase).strip()
            if not phrase:
                continue
            if re.match(
                r"^(du\s+\d|\d+$|\d+(?:\s+\d{3})*\s*(?:bua|ngay|kcal|calo|cal|k|dong|d|vnd|nghin|ngan)\b|chay$|eat clean|it tinh bot|it\b|nhieu\b|that nhieu|do an vat|cac mon|mon viet|mon an|mon gi|cai gi|gi$|tiet kiem|re|can bang|da dang|lai)",
                phrase,
            ):
                continue
            return phrase
    return None


def parse_vietnamese_query(message: str, df_foods=None) -> Dict[str, Any]:
    t0 = time.perf_counter()
    raw = str(message or "").strip()
    text_norm = engine.normalize_vi(raw)

    result: Dict[str, Any] = {
        "raw_message": raw,
        "parser_mode": "local_nlu_v3",
        "intent": "recommend",
        "budget": None,
        "spent_so_far": None,
        "calories_target": None,
        "meal": None,
        "excluded_meals": [],
        "days_count": None,
        "target_day": None,
        "craving_query": None,
        "food_id": None,
        "food_name": None,
        "mutation": None,
        "allergies": [],
        "dislikes": [],
        "max_spicy": None,
        "diet": None,
        "priority": None,
        "no_rice": False,
        "exclude_cooking_methods": [],
        "avoid_yesterday": False,
        "profile_updates": {},
        "meal_count_request": None,
        "latency_ms": 0.0,
    }

    if not text_norm:
        result["intent"] = "unknown"
        return result

    result["calories_target"] = extract_calories(raw)
    result["profile_updates"] = extract_profile_updates(raw)

    day_info = extract_day_info(text_norm)
    result["days_count"] = day_info["days_count"]
    result["target_day"] = day_info["target_day"]

    money_mentions = extract_money_mentions(raw)
    if money_mentions:
        if len(money_mentions) >= 2:
            for item in money_mentions:
                if any(k in item["prefix"] for k in ("het", "da an", "da chi", "ton", "mat")):
                    result["spent_so_far"] = item["amount"]
                elif any(k in item["prefix"] for k in ("con", "du", "ngan sach", "len")):
                    result["budget"] = item["amount"]
            if result["budget"] is None:
                result["budget"] = money_mentions[-1]["amount"]
        else:
            only = money_mentions[0]
            if any(k in only["prefix"] for k in ("het", "da an", "da chi")):
                result["spent_so_far"] = only["amount"]
            else:
                result["budget"] = only["amount"]

    if result["budget"] and result["days_count"] and result["days_count"] > 1:
        if any(k in text_norm for k in ("de an trong", "an trong", "cho 2 ngay", "cho 3 ngay", "cho 7 ngay")):
            if "moi ngay" not in text_norm and "/ngay" not in text_norm:
                result["total_multiday_budget"] = result["budget"]
                result["budget"] = int(round(result["budget"] / result["days_count"]))

    m_meals = re.search(r"(\d)\s*bua", text_norm)
    if m_meals:
        result["meal_count_request"] = int(m_meals.group(1))

    ad = extract_allergies_and_dislikes(raw)
    result["allergies"] = ad["allergies"]
    result["dislikes"] = ad["dislikes"]

    if any(k in text_norm for k in ("khong thich an com", "khong an com", "bo com", "khong co com")):
        result["no_rice"] = True
    if any(k in text_norm for k in ("khong an do luoc", "khong thich do luoc", "bo do luoc")):
        result["exclude_cooking_methods"].append("Luộc / Hấp")

    if any(k in text_norm for k in ("khong an cay", "khong cay", "ko cay", "k cay")):
        result["max_spicy"] = 0
    elif "cay nhe" in text_norm:
        result["max_spicy"] = 1

    if re.search(r"\ban chay\b|\bmon chay\b|\bche do chay\b", text_norm):
        result["diet"] = "vegetarian"
    elif any(k in text_norm for k in ("eat clean", "eatclean")):
        result["diet"] = "eat_clean"
    elif any(k in text_norm for k in ("it tinh bot", "low carb", "lowcarb", "giam tinh bot")):
        result["diet"] = "low_carb"

    if any(k in text_norm for k in ("tiet kiem", "re nhat", "gia re", "het tien", "cuoi thang")):
        result["priority"] = "max_saving"
    elif any(k in text_norm for k in ("da dang", "khong trung", "khong muon an cung mot mon")):
        result["priority"] = "diverse"
    elif any(k in text_norm for k in ("khau vi", "yeu thich")):
        result["priority"] = "taste_first"
    elif "can bang" in text_norm:
        result["priority"] = "balanced"

    if any(k in text_norm for k in ("hom qua", "an lai mon cu", "trung mon cu", "lap lai mon")):
        result["avoid_yesterday"] = True

    slot = extract_meal_slot(text_norm, raw)
    result["meal"] = slot

    mutation = _extract_mutation_details(raw, df_foods=df_foods)
    is_replan = (
        any(k in text_norm for k in ("toi uu lai", "bua con lai", "replan", "da an het", "an het"))
        or (result["spent_so_far"] is not None)
        or (any(k in text_norm for k in ("sang an", "trua an", "trua nay ban be ru", "di an lau", "da an")) and any(k in text_norm for k in ("con", "lai", "toi nay", "tinh lai")))
    )
    is_budget_check = (
        any(k in text_norm for k in ("con du", "bao nhieu tien", "da chi bao nhieu"))
        and not any(k in text_norm for k in ("toi uu", "thuc don", "them", "doi ", "muon an"))
    )

    craving_phrase = _extract_craving_phrase(raw)
    matched_dish = match_dish_in_v3(craving_phrase, df_foods=df_foods) if craving_phrase else None

    if is_budget_check:
        result["intent"] = "budget_check"
    elif mutation is not None:
        result["intent"] = "mutate_slot"
        result["mutation"] = mutation
        result["meal"] = mutation["meal"]
        if mutation.get("target_day"):
            result["target_day"] = mutation["target_day"]
        if mutation.get("to_dish"):
            result["food_id"] = mutation["to_dish"]["food_id"]
            result["food_name"] = mutation["to_dish"]["food_name"]
    elif is_replan:
        result["intent"] = "replan"
        if slot in ("breakfast", "lunch", "dinner"):
            result["excluded_meals"] = [slot]
    elif craving_phrase:
        result["intent"] = "craving"
        result["craving_query"] = craving_phrase
        if matched_dish:
            result["food_id"] = matched_dish["food_id"]
            result["food_name"] = matched_dish["food_name"]
            if not result["meal"] or result["meal"] not in matched_dish["allowed_meals"]:
                result["meal"] = matched_dish["default_meal"]
    elif result["days_count"] and result["days_count"] > 1:
        result["intent"] = "multiday"
    else:
        result["intent"] = "recommend"

    result["latency_ms"] = round((time.perf_counter() - t0) * 1000, 3)
    return result


def parse_with_gemini_optional(message: str, df_foods=None) -> Dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    local_parsed = parse_vietnamese_query(message, df_foods=df_foods)
    if not api_key:
        return local_parsed

    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
    prompt = (
        "Trích xuất ý định lập thực đơn từ câu tiếng Việt sau thành JSON thuần (không markdown) với các khóa: "
        "intent (recommend|craving|mutate_slot|replan|multiday|budget_check), budget (int|null), "
        "calories_target (int|null), meal (breakfast|lunch|dinner|snack|null), craving_query (str|null), "
        "allergies (list[str]), dislikes (list[str]), diet (normal|vegetarian|low_carb|eat_clean|null), "
        "max_spicy (int|null), avoid_yesterday (bool), priority (max_saving|taste_first|balanced|diverse|null).\n"
        f"Câu người dùng: {message}"
    )
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
    }).encode("utf-8")

    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        text_out = payload["candidates"][0]["content"]["parts"][0]["text"]
        llm_json = json.loads(text_out)
        merged = {**local_parsed}
        for k in ("budget", "calories_target", "meal", "craving_query", "diet", "max_spicy", "priority"):
            if llm_json.get(k) is not None and merged.get(k) is None:
                merged[k] = llm_json[k]
        if isinstance(llm_json.get("allergies"), list):
            merged["allergies"] = list(dict.fromkeys(merged["allergies"] + llm_json["allergies"]))
        if isinstance(llm_json.get("dislikes"), list):
            merged["dislikes"] = list(dict.fromkeys(merged["dislikes"] + llm_json["dislikes"]))
        merged["parser_mode"] = f"gemini_hybrid:{model_name}"
        merged["latency_ms"] = round((time.perf_counter() - t0) * 1000, 3)
        return merged
    except Exception:
        return local_parsed
