"""
NutriBudget AI - Recommendation Engine (V3.0 - Chặng A)
Dataset version: V3 (177 Vietnamese dishes x 30 attributes)

Upgrades in V3.0:
- Silently ignores legacy/unknown food_ids in feedback history (eliminates old localStorage 400 errors).
- Full slot-level MILP constraints: target category per slot (e.g., snack -> 'Trái cây'),
  excluded category per slot (e.g., snack != 'Sữa & Chế phẩm'), excluded dish per slot,
  cooking method / taste constraints, and require_snack flag.
- 3-tier Stateful Slot Mutation (`mutate_meal_plan`): preserves user-pinned & unchanged meals
  while mutating a single slot in-place and returning the updated daily menu.
- Multi-day Optimization (`generate_multiday_plan`) for 2-day / 7-day plans with rolling anti-repetition.
- Lifestyle filters: `no_rice`, `exclude_categories`, `exclude_cooking_methods`.
- Dual exact MILP solver backend: PuLP/CBC (primary) + SciPy/HiGHS (automatic fallback).
"""

import json
import math
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.preprocessing import MultiLabelBinarizer

try:
    import pulp
    HAS_PULP = True
except ImportError:
    pulp = None
    HAS_PULP = False

try:
    from scipy.optimize import Bounds, LinearConstraint, milp as scipy_milp
    from scipy.sparse import csc_matrix
    HAS_SCIPY_MILP = True
except ImportError:
    scipy_milp = None
    HAS_SCIPY_MILP = False


meal_mapping = {
    "sáng": "breakfast",
    "trưa": "lunch",
    "tối": "dinner",
    "bữa phụ": "snack",
}

MAIN_MEALS = ["breakfast", "lunch", "dinner"]
ALL_MEALS = ["breakfast", "lunch", "dinner", "snack"]

MEAL_ENERGY_SHARE = {
    "breakfast": 0.25,
    "lunch": 0.35,
    "dinner": 0.30,
    "snack": 0.10,
}

FEATURE_COLUMNS = ["category", "ingredients", "cooking_method", "taste_tags"]

FEEDBACK_WEIGHTS = {
    "like": 1.0,
    "eaten": 0.5,
    "skip": 0.0,
    "dislike": -1.0,
}

PRIORITY_WEIGHTS = {
    "balanced": (0.50, 0.35, 0.15),
    "default": (0.50, 0.35, 0.15),
    "max_saving": (0.75, 0.15, 0.10),
    "cost_priority": (0.70, 0.20, 0.10),
    "cost_only": (1.00, 0.00, 0.00),
    "taste_first": (0.25, 0.60, 0.15),
    "preference_priority": (0.25, 0.60, 0.15),
    "diverse": (0.30, 0.20, 0.50),
    "diversity_priority": (0.30, 0.20, 0.50),
}

ALLERGEN_SYNONYMS = {
    "hai san": ["hai san", "ca", "tom", "cua", "muc", "oc", "so", "trai", "luon", "ech"],
    "ca": ["ca", "hai san / ca"],
    "tom": ["tom", "hai san"],
    "cua": ["cua", "hai san"],
    "trung": ["trung"],
    "sua": ["sua", "lactose", "caramen"],
    "lactose": ["sua", "lactose"],
    "dau phong": ["dau phong", "lac"],
    "lac": ["dau phong", "lac"],
    "dau nanh": ["dau nanh", "dau phu", "dau hu"],
    "dau phu": ["dau phu", "dau nanh", "dau hu"],
    "gluten": ["gluten", "bot mi", "banh my", "banh mi", "my", "mi", "spaghetti", "hamburger", "crepe"],
    "me": ["me", "vung"],
    "vung": ["me", "vung"],
    "noi tang": ["tim", "gan", "long", "bau duc", "cat"],
    "thit ga": ["ga", "thit gia cam", "dui ga", "canh ga", "uc ga"],
    "ga": ["ga", "thit gia cam", "dui ga", "canh ga", "uc ga"],
    "thit bo": ["bo", "be", "trau"],
    "thit heo": ["heo", "lon", "suon", "ba chi", "chan gio", "ruoc"],
    "rau": ["rau", "cai", "muong", "ngot", "hoa chuoi", "ngo sen", "gia"],
}

NON_VEG_TOKENS = [
    "thit", "heo", "lon", "bo", "be", "trau", "ga", "vit", "ngan", "chim",
    "ca", "tom", "cua", "muc", "oc", "so", "trai", "luon", "ech", "hai san",
    "suon", "gio", "cha", "ruoc", "pate", "xuc xich", "trung", "tim", "gan",
    "bau duc", "long", "xuong", "moc", "gia cay", "bun thang", "com bui",
    "com rang", "xoi xiu", "banh khuc", "hu tieu", "van than", "sui cao",
    "my quang", "thap cam", "sot vang", "chao khoai",
]

HALF_LIFE = 30
ENGINE_VERSION = "3.3.0-candidate"
ENGINE_REVISION = "tv1-v4-compat-rc1"
FEATURE_ENCODING = "grouped-tags-canonical-v1"
_data_source = {"version": "Uninitialized", "fallback_used": False}

df = None
mlb = None
food_matrix = None
food_id_to_index = None


def normalize_vi(text):
    if text is None or (isinstance(text, float) and math.isnan(text)):
        return ""
    s = unicodedata.normalize("NFD", str(text).lower())
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.replace("đ", "d")
    s = re.sub(r"[^a-z0-9\s/]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _has_token(words, token):
    tok = normalize_vi(token)
    if not tok:
        return False
    tok_parts = tok.split()
    if len(tok_parts) > 1:
        joined = " " + " ".join(words) + " "
        return f" {tok} " in joined
    if len(tok) <= 3:
        return any(w == tok for w in words)
    return any(w == tok or w.startswith(tok) for w in words)


def normalize_meal_type(value):
    parts = str(value).lower().replace("|", "/").split("/")
    return "|".join(meal_mapping.get(p.strip(), p.strip()) for p in parts)


def get_active_solver_name():
    if HAS_PULP:
        return "PuLP-CBC"
    if HAS_SCIPY_MILP:
        return "SciPy-HiGHS"
    return "Unavailable"


def _normalize_str_list(val):
    if not val:
        return []
    if isinstance(val, str):
        items = val.split(",")
    elif isinstance(val, (list, tuple, set)):
        items = list(val)
    else:
        return []
    out = []
    for item in items:
        s = str(item).strip()
        if s and s.lower() not in ("không", "khong", "none", "chưa xác định"):
            out.append(s)
    return out


def calculate_reference_profile(
    age,
    gender,
    activity,
    budget,
    calories_target=None,
    protein_min=None,
    priority="balanced",
    allergies=None,
    dislikes=None,
    max_spicy=None,
    diet="normal",
    strict_allergen=False,
    avoid_food_ids=None,
    excluded_meals=None,
    exclude_categories=None,
    exclude_cooking_methods=None,
    no_rice=False,
    ready_to_eat_only=False,
    energy_tolerance=0.05,
):
    gender = str(gender).lower().strip()
    activity = str(activity).lower().strip()

    gender_alias = {"nam": "male", "nữ": "female", "nu": "female"}
    activity_alias = {
        "nhẹ": "light", "nhe": "light", "ít vận động": "light", "it van dong": "light",
        "vừa": "moderate", "vua": "moderate", "vận động vừa": "moderate", "van dong vua": "moderate",
        "nặng": "heavy", "nang": "heavy", "vận động cao": "heavy", "van dong cao": "heavy",
    }
    gender = gender_alias.get(gender, gender)
    activity = activity_alias.get(activity, activity)

    energy_reference = {
        "male": {"light": 2205, "moderate": 2570, "heavy": 2940},
        "female": {"light": 1760, "moderate": 2050, "heavy": 2340},
    }
    protein_reference = {"male": 57, "female": 49}

    age_int = int(age)
    if age_int < 10 or age_int > 100:
        raise ValueError("Tuổi không hợp lệ.")
    if gender not in energy_reference:
        raise ValueError("Giới tính không hợp lệ.")
    if activity not in energy_reference[gender]:
        raise ValueError("Mức vận động không hợp lệ.")
    if not np.isfinite(budget) or budget <= 0:
        raise ValueError("Ngân sách không hợp lệ.")

    ref_calories = float(energy_reference[gender][activity])
    if calories_target is not None:
        cal_val = float(calories_target)
        # Preliminary product guard, consistent with the existing dialogue floor.
        # Passing this check does not establish a clinically appropriate target.
        if not np.isfinite(cal_val) or cal_val < 1200 or cal_val > 5000:
            raise ValueError("Mục tiêu năng lượng nằm ngoài phạm vi hệ thống hỗ trợ. Hãy trao đổi với chuyên gia dinh dưỡng.")
        cal_target = cal_val
    else:
        cal_target = ref_calories

    p_min = float(protein_min) if protein_min is not None else float(protein_reference[gender])

    norm_diet = normalize_vi(diet or "normal")
    if norm_diet in ("chay", "vegetarian", "vegan"):
        norm_diet = "vegetarian"
    elif norm_diet in ("it tinh bot", "low carb", "low_carb"):
        norm_diet = "low_carb"
    elif norm_diet in ("eat clean", "eat_clean"):
        norm_diet = "eat_clean"
    else:
        norm_diet = "normal"

    carbs_min, carbs_max = 0.50, 0.65
    fat_min, fat_max = 0.20, 0.25
    if norm_diet == "low_carb":
        carbs_min, carbs_max = 0.18, 0.50
        fat_min, fat_max = 0.20, 0.42
    elif norm_diet == "eat_clean":
        fat_min, fat_max = 0.15, 0.25
    elif norm_diet == "vegetarian":
        carbs_min, carbs_max = 0.45, 0.72
        fat_min, fat_max = 0.14, 0.30

    clean_allergies = _normalize_str_list(allergies)
    clean_dislikes = _normalize_str_list(dislikes)
    clean_avoid_ids = [str(fid).strip() for fid in (avoid_food_ids or []) if str(fid).strip()]
    clean_excluded_meals = [
        str(m).lower().strip()
        for m in (excluded_meals or [])
        if str(m).lower().strip() in ALL_MEALS
    ]
    clean_excl_cats = _normalize_str_list(exclude_categories)
    clean_excl_cook = _normalize_str_list(exclude_cooking_methods)

    max_spicy_val = None
    if max_spicy is not None and str(max_spicy).strip() != "":
        max_spicy_val = int(max_spicy)

    return {
        "age": age_int,
        "gender": gender,
        "activity": activity,
        "budget": float(budget),
        "calories_target": cal_target,
        "calories_min": cal_target * (1.0 - energy_tolerance),
        "calories_max": cal_target * (1.0 + energy_tolerance),
        "protein_min": p_min,
        "carbs_ratio_min": carbs_min,
        "carbs_ratio_max": carbs_max,
        "fat_ratio_min": fat_min,
        "fat_ratio_max": fat_max,
        "priority": str(priority or "balanced").lower().strip(),
        "allergies": clean_allergies,
        "dislikes": clean_dislikes,
        "max_spicy": max_spicy_val,
        "diet": norm_diet,
        "strict_allergen": bool(strict_allergen),
        "avoid_food_ids": clean_avoid_ids,
        "excluded_meals": clean_excluded_meals,
        "exclude_categories": clean_excl_cats,
        "exclude_cooking_methods": clean_excl_cook,
        "no_rice": bool(no_rice),
        "ready_to_eat_only": bool(ready_to_eat_only),
    }


def create_tags(row):
    tags = []
    for col in FEATURE_COLUMNS:
        value = str(row[col]).lower().strip()
        if col in ("ingredients", "taste_tags"):
            # SQL views may reorder tags; the group must be independent of serialization order.
            value = ", ".join(sorted({part.strip() for part in value.split(",") if part.strip()}))
        tags.append(f"{col}:{value}")
    return tags


def build_food_features(data):
    feature_tags = data.apply(create_tags, axis=1)
    encoder = MultiLabelBinarizer()
    matrix = encoder.fit_transform(feature_tags)
    id_to_index = {food_id: index for index, food_id in enumerate(data["food_id"])}
    return encoder, matrix, id_to_index


def add_feedback(history, food_id, feedback_type, timestamp=None):
    if food_id not in food_id_to_index:
        raise ValueError("Mã món ăn không tồn tại.")
    if feedback_type not in FEEDBACK_WEIGHTS:
        raise ValueError("Phản hồi không hợp lệ.")
    timestamp = _parse_feedback_timestamp(timestamp if timestamp is not None else datetime.now(timezone.utc))
    if timestamp is None:
        raise ValueError("Invalid feedback timestamp")
    return history + [{
        "food_id": food_id,
        "feedback_type": feedback_type,
        "timestamp": timestamp.isoformat(),
    }]


def calculate_time_decay(days, half_life=HALF_LIFE):
    if half_life <= 0:
        raise ValueError("Half-life phải lớn hơn 0.")
    days = max(0, days)
    return math.exp(-math.log(2) * days / half_life)


def build_adaptive_preference(history, half_life=HALF_LIFE, current_time=None, use_time_decay=True):
    if current_time is None:
        current_time = datetime.now()

    preference = np.zeros(food_matrix.shape[1], dtype=float)
    total_weight = 0.0

    for feedback in (history or []):
        if not isinstance(feedback, dict):
            continue
        food_id = feedback.get("food_id")
        feedback_type = feedback.get("feedback_type")
        if food_id not in food_id_to_index or feedback_type not in FEEDBACK_WEIGHTS:
            continue

        weight = FEEDBACK_WEIGHTS[feedback_type]
        timestamp = feedback.get("timestamp")
        if timestamp is None:
            timestamp = current_time
        elif isinstance(timestamp, str):
            try:
                timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00")).replace(tzinfo=None)
            except ValueError:
                timestamp = current_time

        days = (current_time - timestamp).total_seconds() / 86400
        decay = calculate_time_decay(days, half_life) if use_time_decay else 1.0
        adjusted_weight = weight * decay
        index = food_id_to_index[food_id]

        preference += adjusted_weight * food_matrix[index]
        total_weight += abs(adjusted_weight)

    if total_weight > 0:
        preference /= total_weight

    return preference


def calculate_preference_scores(preference_vector):
    if np.linalg.norm(preference_vector) == 0:
        return np.zeros(len(food_matrix))
    return cosine_similarity(preference_vector.reshape(1, -1), food_matrix).flatten()


def _parse_feedback_timestamp(value):
    try:
        if isinstance(value,str):
            value = datetime.fromisoformat(value.replace("Z","+00:00"))
        if not isinstance(value,datetime):
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    except (ValueError,TypeError,OverflowError):
        return None

def calculate_adaptive_scores(history, now=None, half_life=HALF_LIFE):
    if not math.isfinite(half_life) or half_life <= 0:
        raise ValueError("Invalid half_life")
    now = _parse_feedback_timestamp(now if now is not None else datetime.now(timezone.utc))
    if now is None:
        raise ValueError("Invalid now")
    latest = {}
    for ev in history or []:
        if not isinstance(ev,dict):
            continue
        fid,kind = ev.get("food_id"),ev.get("feedback_type")
        if not isinstance(fid,str) or not isinstance(kind,str):
            continue
        if fid not in food_id_to_index or kind not in FEEDBACK_WEIGHTS:
            continue
        ts = _parse_feedback_timestamp(ev.get("timestamp"))
        if ts is None or ts > now:
            continue
        if fid not in latest or ts >= latest[fid][0]:
            latest[fid] = (ts,kind)
    vector = np.zeros(food_matrix.shape[1],dtype=float)
    evidence = 0.0
    for fid,(ts,kind) in latest.items():
        days = (now-ts).total_seconds()/86400
        weight = FEEDBACK_WEIGHTS[kind] * 2 ** (-days/half_life)
        vector += weight * food_matrix[food_id_to_index[fid]]
        evidence += abs(weight)
    return calculate_preference_scores(vector)*min(1.0,evidence)

def old_scores(history):
    return calculate_preference_scores(
        build_adaptive_preference(history,current_time=NOW.replace(tzinfo=None)))

def prepare_personalized_data(history):
    personalized_df = df.copy(deep=True)
    personalized_df["preference_score"] = calculate_adaptive_scores(history)
    return personalized_df


def check_food_constraints(row, user):
    reasons = []
    food_id = str(row["food_id"])
    name_norm = normalize_vi(row["food_name"])
    cat_norm = normalize_vi(row.get("category", ""))
    ing_norm = normalize_vi(row.get("ingredients", ""))
    cook_norm = normalize_vi(row.get("cooking_method", ""))
    allergen_raw = str(row.get("allergens", "Chưa xác định")).strip()
    allergen_norm = normalize_vi(allergen_raw)
    combined_words = f"{name_norm} {ing_norm} {allergen_norm}".replace("/", " ").split()

    allergies = user.get("allergies") or []
    if allergies:
        if user.get("strict_allergen") and allergen_norm == "chua xac dinh":
            reasons.append("Món có nhãn dị ứng 'Chưa xác định' (đang bật lọc an toàn nghiêm ngặt).")
        for allergy in allergies:
            a_norm = normalize_vi(allergy)
            if not a_norm:
                continue
            keywords = ALLERGEN_SYNONYMS.get(a_norm, [a_norm])
            if any(_has_token(combined_words, kw) for kw in keywords):
                reasons.append(f"Chứa tác nhân dị ứng: {allergy}")
                break

    for dislike in (user.get("dislikes") or []):
        d_norm = normalize_vi(dislike)
        if not d_norm:
            continue
        keywords = ALLERGEN_SYNONYMS.get(d_norm, [d_norm])
        if any(_has_token(combined_words, kw) for kw in keywords):
            reasons.append(f"Chứa thành phần bạn không thích: {dislike}")
            break

    if user.get("no_rice"):
        if _has_token(name_norm.split(), "com"):
            reasons.append("Món cơm (bạn đang chọn không ăn cơm)")

    for ec in (user.get("exclude_categories") or []):
        ec_norm = normalize_vi(ec)
        if ec_norm and ec_norm in cat_norm:
            reasons.append(f"Thuộc nhóm món đã loại trừ: {ec}")
            break

    for em in (user.get("exclude_cooking_methods") or []):
        em_norm = normalize_vi(em)
        if em_norm and em_norm in cook_norm:
            reasons.append(f"Thuộc cách chế biến đã loại trừ: {em}")
            break

    max_spicy = user.get("max_spicy")
    if max_spicy is not None and "spicy_level" in row and not pd.isna(row["spicy_level"]):
        if int(row["spicy_level"]) > int(max_spicy):
            reasons.append(f"Độ cay ({int(row['spicy_level'])}) vượt mức tối đa ({int(max_spicy)})")

    diet = user.get("diet", "normal")
    if diet == "vegetarian":
        raw_name_lower = str(row["food_name"]).lower()
        is_explicit_veg = bool(re.search(r"\bchay\b", raw_name_lower))
        if not is_explicit_veg and any(_has_token(combined_words, tok) for tok in NON_VEG_TOKENS):
            reasons.append("Không phù hợp chế độ ăn Chay")
    elif diet == "low_carb":
        if float(row.get("carbs", 0)) > 55.0:
            reasons.append("Hàm lượng tinh bột cao so với chế độ Ít tinh bột")
    elif diet == "eat_clean":
        if float(row.get("fat", 0)) > 22.0:
            reasons.append("Hàm lượng chất béo cao so với chế độ Eat clean")

    avoid_ids = set(user.get("avoid_food_ids") or [])
    if food_id in avoid_ids:
        reasons.append("Món đã ăn ngày hôm trước (đang bật tránh lặp món)")

    return reasons


def apply_hard_constraints(data, user, protected_food_ids=None):
    protected = set(protected_food_ids or [])
    keep_mask = []
    excluded_count = 0

    for _, row in data.iterrows():
        fid = str(row["food_id"])
        if fid in protected:
            keep_mask.append(True)
            continue
        violations = check_food_constraints(row, user)
        if violations:
            keep_mask.append(False)
            excluded_count += 1
        else:
            keep_mask.append(True)

    filtered = data.loc[keep_mask].reset_index(drop=True).copy()
    return filtered, excluded_count


def _get_objective_weights(user, alpha=None, beta=None, gamma=None):
    if alpha is not None and beta is not None and gamma is not None:
        return float(alpha), float(beta), float(gamma)
    preset = PRIORITY_WEIGHTS.get(user.get("priority", "balanced"), (0.50, 0.35, 0.15))
    return (
        preset[0] if alpha is None else float(alpha),
        preset[1] if beta is None else float(beta),
        preset[2] if gamma is None else float(gamma),
    )


def _food_allowed_for_slot_filters(
    row,
    meal,
    slot_category_constraints=None,
    slot_exclude_categories=None,
    slot_exclude_food_ids=None,
    slot_taste_constraints=None,
    slot_cooking_constraints=None,
):
    fid = str(row["food_id"])
    cat_norm = normalize_vi(row.get("category", ""))
    cook_norm = normalize_vi(row.get("cooking_method", ""))
    taste_norm = normalize_vi(row.get("taste_tags", ""))

    if slot_exclude_food_ids and meal in slot_exclude_food_ids:
        if fid in set(slot_exclude_food_ids[meal]):
            return False
    if slot_exclude_categories and meal in slot_exclude_categories:
        for ex_cat in slot_exclude_categories[meal]:
            if normalize_vi(ex_cat) in cat_norm:
                return False
    if slot_category_constraints and meal in slot_category_constraints:
        allowed_cats = [normalize_vi(c) for c in slot_category_constraints[meal]]
        if allowed_cats and not any(ac in cat_norm for ac in allowed_cats):
            return False
    if slot_taste_constraints and meal in slot_taste_constraints:
        req_tastes = [normalize_vi(t) for t in slot_taste_constraints[meal]]
        if req_tastes and not any(rt in taste_norm for rt in req_tastes):
            return False
    if slot_cooking_constraints and meal in slot_cooking_constraints:
        req_cooks = [normalize_vi(c) for c in slot_cooking_constraints[meal]]
        if req_cooks and not any(rc in cook_norm for rc in req_cooks):
            return False
    return True


def _format_plan_row(food, meal, qty):
    return {
        "meal": meal,
        "food_id": food["food_id"],
        "food_name": food["food_name"],
        "category": food.get("category", ""),
        "allergens": food.get("allergens", "Chưa xác định"),
        "spicy_level": int(food.get("spicy_level", 0)) if not pd.isna(food.get("spicy_level", 0)) else 0,
        "quantity": qty,
        "price": float(food["price"]) * qty,
        "calories": float(food["calories"]) * qty,
        "protein": float(food["protein"]) * qty,
        "carbs": float(food["carbs"]) * qty,
        "fat": float(food["fat"]) * qty,
        "preference_score": float(food.get("preference_score", 0.0)),
    }


def _solve_milp_pulp(
    data, user, alpha, beta, gamma, active_meals, cal_min, cal_max, prot_min,
    craving_id=None, craving_meal=None, enforce_budget=True, fixed_meals=None,
    forbid_main_meal_repeat=True, forbid_breakfast_snack_repeat=True, slot_category_constraints=None,
    slot_exclude_categories=None, slot_exclude_food_ids=None,
    slot_taste_constraints=None, slot_cooking_constraints=None, require_snack=False,
):
    model = pulp.LpProblem("NutriBudget_Optimization_V3", pulp.LpMinimize)
    fixed_meals = fixed_meals or {}

    x = {}
    for i in data.index:
        row = data.loc[i]
        allowed_meals = str(row["meal_type"]).split("|")
        fid = str(row["food_id"])
        for meal in active_meals:
            if meal not in allowed_meals:
                continue
            is_fixed_here = fixed_meals.get(meal) == fid
            is_craving_here = (craving_id == fid and craving_meal == meal)
            if not is_fixed_here and not is_craving_here:
                if not _food_allowed_for_slot_filters(
                    row, meal,
                    slot_category_constraints=slot_category_constraints,
                    slot_exclude_categories=slot_exclude_categories,
                    slot_exclude_food_ids=slot_exclude_food_ids,
                    slot_taste_constraints=slot_taste_constraints,
                    slot_cooking_constraints=slot_cooking_constraints,
                ):
                    continue
            upper_bound = 2 if meal == "snack" else 1
            x[i, meal] = pulp.LpVariable(f"x_{i}_{meal}", lowBound=0, upBound=upper_bound, cat=pulp.LpInteger)

    if not x:
        return "Infeasible", None

    y = {i: pulp.LpVariable(f"y_{i}", cat=pulp.LpBinary) for i in data.index}
    for i in data.index:
        food_qty = pulp.lpSum(var for (j, _m), var in x.items() if j == i)
        model += food_qty >= y[i]
        model += food_qty <= 5 * y[i]
        if forbid_main_meal_repeat:
            main_vars = [x[i, m] for m in MAIN_MEALS if (i, m) in x]
            if len(main_vars) > 1:
                model += pulp.lpSum(main_vars) <= 1
        if forbid_breakfast_snack_repeat and (i, "breakfast") in x and (i, "snack") in x:
            model += 2 * x[i, "breakfast"] + x[i, "snack"] <= 2

    total_cost = pulp.lpSum(data.loc[i, "price"] * var for (i, _m), var in x.items())
    total_calories = pulp.lpSum(data.loc[i, "calories"] * var for (i, _m), var in x.items())
    total_protein = pulp.lpSum(data.loc[i, "protein"] * var for (i, _m), var in x.items())
    total_carbs = pulp.lpSum(data.loc[i, "carbs"] * var for (i, _m), var in x.items())
    total_fat = pulp.lpSum(data.loc[i, "fat"] * var for (i, _m), var in x.items())
    total_preference = pulp.lpSum(data.loc[i, "preference_score"] * var for (i, _m), var in x.items())
    repeated_servings = pulp.lpSum(x.values()) - pulp.lpSum(y.values())

    light_breakfast_penalty = 0
    if user["budget"] >= 65000 and gamma > 0:
        light_breakfast_penalty = pulp.lpSum(
            0.14 * var
            for (i, m), var in x.items()
            if m == "breakfast" and str(data.loc[i, "category"]) in ("Sữa & Chế phẩm", "Trái cây")
        )
    model += (
        alpha * total_cost / max(user["budget"], 1.0)
        - beta * total_preference / 6.0
        + gamma * repeated_servings / 6.0
        + light_breakfast_penalty
    )

    for meal in [m for m in MAIN_MEALS if m in active_meals]:
        meal_vars = [var for (_i, m), var in x.items() if m == meal]
        if not meal_vars:
            return "Infeasible", None
        model += pulp.lpSum(meal_vars) == 1

    if "snack" in active_meals:
        snack_vars = [var for (_i, m), var in x.items() if m == "snack"]
        if require_snack:
            if not snack_vars:
                return "Infeasible", None
            model += pulp.lpSum(snack_vars) >= 1
            model += pulp.lpSum(snack_vars) <= 2
        elif snack_vars:
            model += pulp.lpSum(snack_vars) <= 3

    if enforce_budget:
        model += total_cost <= user["budget"]

    model += total_calories >= cal_min
    model += total_calories <= cal_max
    model += total_protein >= prot_min
    model += 4 * total_carbs >= user["carbs_ratio_min"] * total_calories
    model += 4 * total_carbs <= user["carbs_ratio_max"] * total_calories
    model += 9 * total_fat >= user["fat_ratio_min"] * total_calories
    model += 9 * total_fat <= user["fat_ratio_max"] * total_calories

    if craving_id is not None:
        matches = data.index[data["food_id"] == craving_id].tolist()
        if not matches:
            raise ValueError("Không tìm thấy món ăn yêu cầu.")
        idx = matches[0]
        if (idx, craving_meal) not in x:
            raise ValueError("Món ăn không phù hợp với bữa yêu cầu.")
        model += x[idx, craving_meal] >= 1

    for meal, food_id in fixed_meals.items():
        if meal not in active_meals:
            continue
        matches = data.index[data["food_id"] == food_id].tolist()
        if not matches:
            raise ValueError("Không tìm thấy món đã cố định.")
        idx = matches[0]
        if (idx, meal) not in x:
            raise ValueError("Món cố định không phù hợp với bữa.")
        model += x[idx, meal] >= 1

    solver = pulp.PULP_CBC_CMD(msg=False)
    model.solve(solver)
    status = pulp.LpStatus[model.status]
    if status != "Optimal":
        return status, None

    results = []
    for (i, meal), var in x.items():
        qty = var.varValue
        if qty is not None and qty > 0.5:
            results.append(_format_plan_row(data.loc[i], meal, int(round(qty))))
    return status, pd.DataFrame(results)


def _solve_milp_scipy(
    data, user, alpha, beta, gamma, active_meals, cal_min, cal_max, prot_min,
    craving_id=None, craving_meal=None, enforce_budget=True, fixed_meals=None,
    forbid_main_meal_repeat=True, forbid_breakfast_snack_repeat=True, slot_category_constraints=None,
    slot_exclude_categories=None, slot_exclude_food_ids=None,
    slot_taste_constraints=None, slot_cooking_constraints=None, require_snack=False,
):
    fixed_meals = fixed_meals or {}
    x_keys = []
    for i in data.index:
        row = data.loc[i]
        allowed_meals = str(row["meal_type"]).split("|")
        fid = str(row["food_id"])
        for meal in active_meals:
            if meal not in allowed_meals:
                continue
            is_fixed_here = fixed_meals.get(meal) == fid
            is_craving_here = (craving_id == fid and craving_meal == meal)
            if not is_fixed_here and not is_craving_here:
                if not _food_allowed_for_slot_filters(
                    row, meal,
                    slot_category_constraints=slot_category_constraints,
                    slot_exclude_categories=slot_exclude_categories,
                    slot_exclude_food_ids=slot_exclude_food_ids,
                    slot_taste_constraints=slot_taste_constraints,
                    slot_cooking_constraints=slot_cooking_constraints,
                ):
                    continue
            x_keys.append((i, meal))

    if not x_keys:
        return "Infeasible", None

    n_x = len(x_keys)
    n_vars = n_x + len(data)
    x_key_to_col = {k: col for col, k in enumerate(x_keys)}
    i_to_ycol = {i: n_x + pos for pos, i in enumerate(data.index)}

    c = np.zeros(n_vars, dtype=float)
    lb = np.zeros(n_vars, dtype=float)
    ub = np.zeros(n_vars, dtype=float)
    integrality = np.ones(n_vars, dtype=int)

    budget_denom = max(float(user["budget"]), 1.0)
    for col, (i, meal) in enumerate(x_keys):
        light_bf_pen = 0.14 if (meal == "breakfast" and user["budget"] >= 65000 and gamma > 0 and str(data.loc[i, "category"]) in ("Sữa & Chế phẩm", "Trái cây")) else 0.0
        c[col] = alpha * float(data.loc[i, "price"]) / budget_denom - beta * float(data.loc[i, "preference_score"]) / 6.0 + gamma / 6.0 + light_bf_pen
        ub[col] = 2.0 if meal == "snack" else 1.0

    for i in data.index:
        ycol = i_to_ycol[i]
        c[ycol] = -gamma / 6.0
        ub[ycol] = 1.0

    if craving_id is not None:
        matches = data.index[data["food_id"] == craving_id].tolist()
        if not matches:
            raise ValueError("Không tìm thấy món ăn yêu cầu.")
        idx = matches[0]
        if (idx, craving_meal) not in x_key_to_col:
            raise ValueError("Món ăn không phù hợp với bữa yêu cầu.")
        lb[x_key_to_col[(idx, craving_meal)]] = 1.0

    for meal, food_id in fixed_meals.items():
        if meal not in active_meals:
            continue
        matches = data.index[data["food_id"] == food_id].tolist()
        if not matches:
            raise ValueError("Không tìm thấy món đã cố định.")
        idx = matches[0]
        if (idx, meal) not in x_key_to_col:
            raise ValueError("Món cố định không phù hợp với bữa.")
        col = x_key_to_col[(idx, meal)]
        lb[col] = 1.0
        if meal in MAIN_MEALS:
            ub[col] = 1.0

    rows, cols, vals, lhs_list, rhs_list = [], [], [], [], []
    row_idx = 0

    def add_row(entries, lhs, rhs):
        nonlocal row_idx
        for col, val in entries:
            if val != 0.0:
                rows.append(row_idx)
                cols.append(col)
                vals.append(float(val))
        lhs_list.append(float(lhs))
        rhs_list.append(float(rhs))
        row_idx += 1

    for i in data.index:
        x_cols_for_i = [x_key_to_col[(i, m)] for m in active_meals if (i, m) in x_key_to_col]
        ycol = i_to_ycol[i]
        add_row([(col, 1.0) for col in x_cols_for_i] + [(ycol, -1.0)], 0.0, np.inf)
        add_row([(col, 1.0) for col in x_cols_for_i] + [(ycol, -5.0)], -np.inf, 0.0)
        if forbid_main_meal_repeat:
            main_cols = [x_key_to_col[(i, m)] for m in MAIN_MEALS if (i, m) in x_key_to_col]
            if len(main_cols) > 1:
                add_row([(col, 1.0) for col in main_cols], -np.inf, 1.0)
        if forbid_breakfast_snack_repeat and (i, "breakfast") in x_key_to_col and (i, "snack") in x_key_to_col:
            add_row([(x_key_to_col[(i, "breakfast")], 2.0), (x_key_to_col[(i, "snack")], 1.0)], -np.inf, 2.0)

    for meal in [m for m in MAIN_MEALS if m in active_meals]:
        meal_cols = [col for col, (_i, m) in enumerate(x_keys) if m == meal]
        if not meal_cols:
            return "Infeasible", None
        add_row([(col, 1.0) for col in meal_cols], 1.0, 1.0)

    if "snack" in active_meals:
        snack_cols = [col for col, (_i, m) in enumerate(x_keys) if m == "snack"]
        if require_snack:
            if not snack_cols:
                return "Infeasible", None
            add_row([(col, 1.0) for col in snack_cols], 1.0, 2.0)
        elif snack_cols:
            add_row([(col, 1.0) for col in snack_cols], 0.0, 3.0)

    if enforce_budget:
        add_row([(col, float(data.loc[i, "price"])) for col, (i, _m) in enumerate(x_keys)], -np.inf, float(user["budget"]))

    add_row([(col, float(data.loc[i, "calories"])) for col, (i, _m) in enumerate(x_keys)], float(cal_min), float(cal_max))
    add_row([(col, float(data.loc[i, "protein"])) for col, (i, _m) in enumerate(x_keys)], float(prot_min), np.inf)

    c_min_r, c_max_r = float(user["carbs_ratio_min"]), float(user["carbs_ratio_max"])
    add_row([(col, 4.0 * float(data.loc[i, "carbs"]) - c_min_r * float(data.loc[i, "calories"])) for col, (i, _m) in enumerate(x_keys)], 0.0, np.inf)
    add_row([(col, 4.0 * float(data.loc[i, "carbs"]) - c_max_r * float(data.loc[i, "calories"])) for col, (i, _m) in enumerate(x_keys)], -np.inf, 0.0)

    f_min_r, f_max_r = float(user["fat_ratio_min"]), float(user["fat_ratio_max"])
    add_row([(col, 9.0 * float(data.loc[i, "fat"]) - f_min_r * float(data.loc[i, "calories"])) for col, (i, _m) in enumerate(x_keys)], 0.0, np.inf)
    add_row([(col, 9.0 * float(data.loc[i, "fat"]) - f_max_r * float(data.loc[i, "calories"])) for col, (i, _m) in enumerate(x_keys)], -np.inf, 0.0)

    A = csc_matrix((vals, (rows, cols)), shape=(row_idx, n_vars))
    res = scipy_milp(c=c, integrality=integrality, bounds=Bounds(lb=lb, ub=ub), constraints=LinearConstraint(A, lb=np.array(lhs_list), ub=np.array(rhs_list)))
    if res.status != 0 or res.x is None:
        return "Infeasible", None

    results = []
    for col, (i, meal) in enumerate(x_keys):
        qty = res.x[col]
        if qty is not None and qty > 0.5:
            results.append(_format_plan_row(data.loc[i], meal, int(round(qty))))
    return "Optimal", pd.DataFrame(results)


def optimize_adaptive_meal(
    data, user, alpha=None, beta=None, gamma=None, craving_id=None, craving_meal=None,
    enforce_budget=True, fixed_meals=None, forbid_main_meal_repeat=True,
    forbid_breakfast_snack_repeat=True, apply_personal_filters=True, slot_category_constraints=None, slot_exclude_categories=None,
    slot_exclude_food_ids=None, slot_taste_constraints=None, slot_cooking_constraints=None,
    require_snack=False, solver_backend="auto",
):
    data = data.reset_index(drop=True).copy()
    if "preference_score" not in data.columns:
        data["preference_score"] = 0.0

    if apply_personal_filters:
        protected = set((fixed_meals or {}).values())
        data, _ = apply_hard_constraints(data, user, protected_food_ids=protected)
        if data.empty:
            return "Infeasible", None

    excluded_meals = set(user.get("excluded_meals") or [])
    active_meals = [m for m in ALL_MEALS if m not in excluded_meals]
    if not active_meals:
        return "Infeasible", None

    energy_scale = sum(MEAL_ENERGY_SHARE[m] for m in active_meals) if excluded_meals else 1.0
    cal_min = user["calories_min"] * energy_scale
    cal_max = user["calories_max"] * energy_scale
    prot_min = user["protein_min"] * energy_scale
    a, b, g = _get_objective_weights(user, alpha, beta, gamma)

    use_pulp = (solver_backend == "pulp") or (solver_backend == "auto" and HAS_PULP)
    use_scipy = (solver_backend == "scipy") or (solver_backend == "auto" and not HAS_PULP and HAS_SCIPY_MILP)

    kwargs = dict(
        data=data, user=user, alpha=a, beta=b, gamma=g, active_meals=active_meals,
        cal_min=cal_min, cal_max=cal_max, prot_min=prot_min, craving_id=craving_id,
        craving_meal=craving_meal, enforce_budget=enforce_budget, fixed_meals=fixed_meals,
        forbid_main_meal_repeat=forbid_main_meal_repeat,
        forbid_breakfast_snack_repeat=forbid_breakfast_snack_repeat,
        slot_category_constraints=slot_category_constraints,
        slot_exclude_categories=slot_exclude_categories,
        slot_exclude_food_ids=slot_exclude_food_ids,
        slot_taste_constraints=slot_taste_constraints,
        slot_cooking_constraints=slot_cooking_constraints,
        require_snack=require_snack,
    )

    if use_pulp:
        if not HAS_PULP:
            raise RuntimeError("Thư viện PuLP chưa được cài đặt.")
        return _solve_milp_pulp(**kwargs)
    if use_scipy:
        return _solve_milp_scipy(**kwargs)
    raise RuntimeError("Không tìm thấy bộ giải MILP khả dụng.")


def optimize_meal(data, user, enforce_budget=True):
    return optimize_adaptive_meal(data=data, user=user, alpha=1.0, beta=0.0, gamma=0.0, enforce_budget=enforce_budget)


# Kiểm tra mềm: vi phạm chỉ sinh cảnh báo, không từ chối thực đơn.
SOFT_CHECKS = {"no_breakfast_snack_duplicate_pass"}
SOFT_CHECK_MESSAGES = {
    "no_breakfast_snack_duplicate_pass": "Có món bữa sáng trùng với bữa phụ (đã nới chống lặp do ngân sách/dữ liệu giới hạn).",
}
MEAL_LABEL_VI = {"breakfast": "bữa sáng", "lunch": "bữa trưa", "dinner": "bữa tối", "snack": "bữa phụ"}


def validate_meal_plan(plan, user, enforce_budget=True):
    if plan is None or plan.empty:
        return {"feasible": False, "all_pass": False}

    eps = 1e-6
    cost = float(plan["price"].sum())
    calories = float(plan["calories"].sum())
    protein = float(plan["protein"].sum())
    carbs = float(plan["carbs"].sum())
    fat = float(plan["fat"].sum())
    if calories <= 0:
        return {"feasible": False, "all_pass": False}

    excluded_meals = set(user.get("excluded_meals") or [])
    active_meals = [m for m in ALL_MEALS if m not in excluded_meals]
    energy_scale = sum(MEAL_ENERGY_SHARE[m] for m in active_meals) if excluded_meals else 1.0

    carbs_ratio = 4 * carbs / calories
    fat_ratio = 9 * fat / calories

    allergen_ok = dislike_ok = spicy_ok = avoid_ok = True
    for _, row in plan.iterrows():
        fid = str(row["food_id"])
        ref_row = df.iloc[food_id_to_index[fid]] if (df is not None and fid in food_id_to_index) else row
        if row.get("meal_status") == "consumed":
            continue
        for r in check_food_constraints(ref_row, user):
            rl = r.lower()
            if "dị ứng" in rl:
                allergen_ok = False
            if "không thích" in rl or "loại trừ" in rl:
                dislike_ok = False
            if "độ cay" in rl:
                spicy_ok = False
            if "hôm trước" in rl:
                avoid_ok = False

    main_rows = plan[plan["meal"].isin(MAIN_MEALS)]
    checks = {
        "budget_pass": (cost <= user["budget"] + eps if enforce_budget else True),
        "energy_pass": (user["calories_min"] * energy_scale - eps <= calories <= user["calories_max"] * energy_scale + eps),
        "protein_pass": (protein >= user["protein_min"] * energy_scale - eps),
        "carbs_pass": (user["carbs_ratio_min"] - eps <= carbs_ratio <= user["carbs_ratio_max"] + eps),
        "fat_pass": (user["fat_ratio_min"] - eps <= fat_ratio <= user["fat_ratio_max"] + eps),
        "main_meals_pass": all(plan.loc[plan["meal"] == meal, "quantity"].sum() == 1 for meal in [m for m in MAIN_MEALS if m in active_meals]),
        "snack_pass": (plan.loc[plan["meal"] == "snack", "quantity"].sum() <= 3 if "snack" in active_meals else True),
        "allergen_pass": allergen_ok,
        "dislike_pass": dislike_ok,
        "spicy_pass": spicy_ok,
        "avoid_repeat_pass": avoid_ok,
        "no_main_duplicate_pass": bool(main_rows["food_id"].is_unique),
    }
    checks["all_pass"] = all(checks.values())
    checks["no_breakfast_snack_duplicate_pass"] = len(
        set(plan.loc[plan["meal"] == "breakfast", "food_id"])
        & set(plan.loc[plan["meal"] == "snack", "food_id"])
    ) == 0
    # [TV4 đề xuất] Trùng món sáng/phụ là kiểm tra MỀM: hiển thị trong checks nhưng không làm
    # all_pass/feasible = False (đúng như V3.2). Kiểm tra CỨNG: ngân sách, năng lượng, đa lượng, dị ứng...
    checks["feasible"] = checks["all_pass"]
    return checks


def _collect_safety_warnings(plan, user):
    warnings = []
    if plan is not None and not plan.empty and (user.get("allergies") or []):
        unknown_dishes = []
        for _, row in plan.iterrows():
            fid = str(row["food_id"])
            if df is not None and fid in food_id_to_index:
                al = str(df.iloc[food_id_to_index[fid]].get("allergens", "Chưa xác định")).strip()
                if al == "Chưa xác định":
                    unknown_dishes.append(str(row["food_name"]))
        if unknown_dishes and not user.get("strict_allergen"):
            warnings.append(
                f"Lưu ý nhỏ: {', '.join(unknown_dishes)} chưa có nhãn dị ứng đầy đủ trong dữ liệu, bạn nhớ hỏi kỹ quán về gia vị nhé."
            )
    return warnings


def recommend_daily_meal(user, history=None, alpha=None, beta=None, gamma=None):
    return optimize_adaptive_meal(data=prepare_personalized_data(history or []), user=user, alpha=alpha, beta=beta, gamma=gamma)



DEFAULT_BREAKFAST_EXCLUDED_CATEGORIES = ["Sữa & Chế phẩm", "Trái cây"]


def _with_proper_breakfast_filter(slot_category_constraints=None, slot_exclude_categories=None, craving_food_id=None, craving_meal=None):
    """Loại nhóm Sữa & Chế phẩm và Trái cây khỏi Bữa sáng mặc định (trừ khi user chủ động yêu cầu)."""
    if slot_category_constraints and "breakfast" in slot_category_constraints:
        return slot_exclude_categories
    if craving_food_id and craving_meal == "breakfast" and df is not None and craving_food_id in food_id_to_index:
        c_cat = str(df.iloc[food_id_to_index[craving_food_id]].get("category", ""))
        if c_cat in DEFAULT_BREAKFAST_EXCLUDED_CATEGORIES:
            return slot_exclude_categories
    merged = {k: list(v) for k, v in (slot_exclude_categories or {}).items()}
    bf_excl = list(merged.get("breakfast") or [])
    for cat in DEFAULT_BREAKFAST_EXCLUDED_CATEGORIES:
        if cat not in bf_excl:
            bf_excl.append(cat)
    merged["breakfast"] = bf_excl
    return merged


def recommend_daily_meal_detailed(
    user, history=None, alpha=None, beta=None, gamma=None,
    slot_category_constraints=None, slot_exclude_categories=None,
    slot_taste_constraints=None, slot_cooking_constraints=None, require_snack=False,
):
    personalized_data = prepare_personalized_data(history or [])
    proper_bf_excl = _with_proper_breakfast_filter(
        slot_category_constraints=slot_category_constraints,
        slot_exclude_categories=slot_exclude_categories,
    )
    status, plan = optimize_adaptive_meal(
        data=personalized_data, user=user, alpha=alpha, beta=beta, gamma=gamma,
        slot_category_constraints=slot_category_constraints,
        slot_exclude_categories=proper_bf_excl,
        slot_taste_constraints=slot_taste_constraints,
        slot_cooking_constraints=slot_cooking_constraints,
        require_snack=require_snack,
    )
    if status != "Optimal":
        status, plan = optimize_adaptive_meal(
            data=personalized_data, user=user, alpha=alpha, beta=beta, gamma=gamma,
            slot_category_constraints=slot_category_constraints,
            slot_exclude_categories=slot_exclude_categories,
            slot_taste_constraints=slot_taste_constraints,
            slot_cooking_constraints=slot_cooking_constraints,
            require_snack=require_snack,
        )
    if status != "Optimal" and user["budget"] <= 55000:
        status, plan = optimize_adaptive_meal(
            data=personalized_data, user=user, alpha=alpha, beta=beta, gamma=gamma,
            forbid_breakfast_snack_repeat=False,
            slot_category_constraints=slot_category_constraints,
            slot_exclude_categories=slot_exclude_categories,
            slot_taste_constraints=slot_taste_constraints,
            slot_cooking_constraints=slot_cooking_constraints,
            require_snack=require_snack,
        )
    if status == "Optimal":
        return {"status": status, "feasible": True, "meal_plan": plan, "extra_budget": 0, "warnings": _collect_safety_warnings(plan, user)}

    relaxed_status, relaxed_plan = optimize_adaptive_meal(
        data=personalized_data, user=user, alpha=1.0, beta=0.0, gamma=0.0, enforce_budget=False,
        slot_category_constraints=slot_category_constraints,
        slot_exclude_categories=slot_exclude_categories,
        slot_taste_constraints=slot_taste_constraints,
        slot_cooking_constraints=slot_cooking_constraints,
        require_snack=require_snack,
    )
    if relaxed_status == "Optimal":
        min_cost = float(relaxed_plan["price"].sum())
        extra = max(0.0, min_cost - user["budget"])
        return {
            "status": status, "feasible": False, "meal_plan": None,
            "minimum_required_budget": min_cost, "min_feasible_budget": min_cost,
            "extra_budget": extra, "alternative_plan": relaxed_plan,
            "message": (
                f"Với ngân sách {int(round(user['budget'])):,}đ thì trong bộ dữ liệu hiện tại mình chưa ghép được thực đơn đủ {int(round(user['calories_target']))} kcal. "
                f"Mức thấp nhất để đủ dinh dưỡng là khoảng {int(round(min_cost)):,}đ (cần thêm {int(round(extra)):,}đ)."
            ),
        }
    return {
        "status": status, "feasible": False, "meal_plan": None,
        "minimum_required_budget": None, "min_feasible_budget": None, "extra_budget": None,
        "relaxed_status": relaxed_status,
        "message": "Hiện chưa tìm được tổ hợp món nào đáp ứng đồng thời mức năng lượng và các ràng buộc bạn đang bật trong bộ dữ liệu V3.",
    }


def recommend_craving(user, food_id, meal, history=None):
    if food_id not in food_id_to_index:
        raise ValueError("Không tìm thấy món ăn yêu cầu.")

    target_row = df.iloc[food_id_to_index[food_id]]
    conflict_reasons = check_food_constraints(target_row, user)
    if conflict_reasons:
        safe_status, safe_plan = recommend_daily_meal(user=user, history=history)
        return {
            "status": "ConflictWithConstraints", "feasible": False, "conflict": True,
            "conflict_food": str(target_row["food_name"]), "conflict_reasons": conflict_reasons,
            "meal_plan": None, "alternative_plan": safe_plan if safe_status == "Optimal" else None,
            "extra_budget": None,
            "message": (
                f"Món \"{target_row['food_name']}\" đang đụng với ràng buộc bạn đặt trước đó "
                f"({'; '.join(conflict_reasons)}), nên mình không đưa vào thực đơn để đảm bảo an toàn nhé."
            ),
        }

    personalized_data = prepare_personalized_data(history or [])
    proper_bf_excl = _with_proper_breakfast_filter(craving_food_id=food_id, craving_meal=meal)
    status, plan = optimize_adaptive_meal(
        data=personalized_data, user=user, craving_id=food_id, craving_meal=meal,
        slot_exclude_categories=proper_bf_excl,
    )
    if status != "Optimal":
        status, plan = optimize_adaptive_meal(data=personalized_data, user=user, craving_id=food_id, craving_meal=meal)
    if status == "Optimal":
        return {"status": status, "feasible": True, "meal_plan": plan, "extra_budget": 0, "warnings": _collect_safety_warnings(plan, user)}
    if status != "Infeasible":
        return {"status": status, "feasible": False, "meal_plan": None, "extra_budget": None}

    relaxed_status, relaxed_plan = optimize_adaptive_meal(
        data=personalized_data, user=user, alpha=1.0, beta=0.0, gamma=0.0,
        craving_id=food_id, craving_meal=meal, enforce_budget=False,
    )
    if relaxed_status == "Optimal":
        minimum_cost = float(relaxed_plan["price"].sum())
        extra_budget = max(0.0, minimum_cost - user["budget"])
        return {
            "status": status, "feasible": False, "meal_plan": None,
            "minimum_required_budget": minimum_cost, "min_feasible_budget": minimum_cost,
            "extra_budget": extra_budget, "alternative_plan": relaxed_plan,
            "message": (
                f"Ngân sách {int(round(user['budget'])):,}đ hơi chặt để nhét thêm \"{target_row['food_name']}\" mà vẫn đủ chất cả ngày. "
                f"Bạn cần khoảng {int(round(minimum_cost)):,}đ (thêm {int(round(extra_budget)):,}đ), hoặc xem phương án gợi ý bên dưới nhé."
            ),
        }
    return {
        "status": status, "feasible": False, "meal_plan": None,
        "minimum_required_budget": None, "min_feasible_budget": None, "extra_budget": None,
        "relaxed_status": relaxed_status,
        "message": f"Chưa ghép được thực đơn cân đối dinh dưỡng khi cố định \"{target_row['food_name']}\" với các ràng buộc hiện tại.",
    }


def mutate_meal_plan(
    user, active_meals, target_meal, target_food_id=None, target_categories=None,
    exclude_categories=None, target_tastes=None, target_cookings=None,
    pinned_meals=None, history=None,
):
    if target_meal not in ALL_MEALS:
        raise ValueError(f"Khung bữa không hợp lệ: {target_meal}")

    active_meals = active_meals or []
    pinned_meals = pinned_meals or {}

    current_by_meal = {}
    old_food_ids_in_target = []
    for item in active_meals:
        m = item.get("meal")
        fid = item.get("food_id") or item.get("dishId")
        if not m or not fid or fid not in food_id_to_index:
            continue
        if m == target_meal:
            old_food_ids_in_target.append(fid)
        elif m in MAIN_MEALS and m not in current_by_meal:
            current_by_meal[m] = fid

    if target_food_id is not None:
        if target_food_id not in food_id_to_index:
            raise ValueError("Không tìm thấy món muốn đổi sang.")
        row_t = df.iloc[food_id_to_index[target_food_id]]
        conflicts = check_food_constraints(row_t, user)
        if conflicts:
            return {
                "status": "ConflictWithConstraints", "feasible": False, "conflict": True,
                "conflict_food": str(row_t["food_name"]), "conflict_reasons": conflicts,
                "meal_plan": None, "mutation_tier": 0,
                "message": (
                    f"Món \"{row_t['food_name']}\" đang đụng với ràng buộc bạn đã dặn ({'; '.join(conflicts)}), "
                    "mình không đổi sang món này để giữ an toàn nhé."
                ),
            }

    personalized_data = prepare_personalized_data(history or [])
    slot_cat = {target_meal: list(target_categories)} if target_categories else None
    slot_excl_cat = {target_meal: list(exclude_categories)} if exclude_categories else None
    slot_excl_fid = {target_meal: old_food_ids_in_target} if (old_food_ids_in_target and target_food_id is None) else None
    slot_taste = {target_meal: list(target_tastes)} if target_tastes else None
    slot_cook = {target_meal: list(target_cookings)} if target_cookings else None
    req_snack = (target_meal == "snack")

    # TẦNG 1: Khóa toàn bộ các bữa chính khác nguyên xi
    if current_by_meal:
        try:
            st1, plan1 = optimize_adaptive_meal(
                data=personalized_data, user=user, craving_id=target_food_id,
                craving_meal=target_meal if target_food_id else None,
                fixed_meals=current_by_meal, slot_category_constraints=slot_cat,
                slot_exclude_categories=slot_excl_cat, slot_exclude_food_ids=slot_excl_fid,
                slot_taste_constraints=slot_taste, slot_cooking_constraints=slot_cook,
                require_snack=req_snack,
            )
            if st1 == "Optimal" and plan1 is not None:
                return {
                    "status": "Optimal", "feasible": True, "meal_plan": plan1,
                    "mutation_tier": 1, "preserved_all_others": True, "extra_budget": 0,
                    "warnings": _collect_safety_warnings(plan1, user),
                }
        except ValueError:
            pass

    # TẦNG 2: Khóa các bữa user đã ghim (pinned_meals), cân chỉnh nhẹ bữa phụ trợ
    valid_pinned = {
        m: fid for m, fid in pinned_meals.items()
        if m != target_meal and m in MAIN_MEALS and fid in food_id_to_index
    }
    try:
        st2, plan2 = optimize_adaptive_meal(
            data=personalized_data, user=user, craving_id=target_food_id,
            craving_meal=target_meal if target_food_id else None,
            fixed_meals=valid_pinned if valid_pinned else None,
            slot_category_constraints=slot_cat, slot_exclude_categories=slot_excl_cat,
            slot_exclude_food_ids=slot_excl_fid, slot_taste_constraints=slot_taste,
            slot_cooking_constraints=slot_cook, require_snack=req_snack,
        )
        if st2 == "Optimal" and plan2 is not None:
            return {
                "status": "Optimal", "feasible": True, "meal_plan": plan2,
                "mutation_tier": 2, "preserved_all_others": False,
                "preserved_pinned": list(valid_pinned.values()), "extra_budget": 0,
                "warnings": _collect_safety_warnings(plan2, user),
            }
    except ValueError:
        pass

    # TẦNG 3: Đổi trực tiếp đúng bữa mục tiêu, giữ nguyên toàn bộ các bữa còn lại
    if active_meals:
        candidates = personalized_data.copy()
        candidates, _ = apply_hard_constraints(candidates, user)
        candidates = candidates[candidates["meal_type"].apply(lambda x: target_meal in str(x).split("|"))]

        if target_food_id is not None:
            candidates = candidates[candidates["food_id"] == target_food_id]
        else:
            other_fids = set(current_by_meal.values())
            candidates = candidates[
                candidates.apply(
                    lambda r: (
                        str(r["food_id"]) not in other_fids
                        and _food_allowed_for_slot_filters(
                            r, target_meal,
                            slot_category_constraints=slot_cat,
                            slot_exclude_categories=slot_excl_cat,
                            slot_exclude_food_ids=slot_excl_fid,
                            slot_taste_constraints=slot_taste,
                            slot_cooking_constraints=slot_cook,
                        )
                    ),
                    axis=1,
                )
            ]

        if not candidates.empty:
            other_rows = []
            other_cost = 0.0
            for item in active_meals:
                if item.get("meal") == target_meal:
                    continue
                fid = item.get("food_id") or item.get("dishId")
                if fid in food_id_to_index:
                    row_ref = personalized_data.iloc[food_id_to_index[fid]]
                    qty = int(item.get("quantity") or item.get("servings") or 1)
                    fmt = _format_plan_row(row_ref, item["meal"], qty)
                    other_rows.append(fmt)
                    other_cost += fmt["price"]

            rem_budget = max(0.0, user["budget"] - other_cost)
            under_b = candidates[candidates["price"] <= rem_budget]
            pick_pool = under_b if not under_b.empty else candidates
            pick_pool = pick_pool.sort_values(by=["preference_score", "calories", "price"], ascending=[False, False, True])
            chosen = pick_pool.iloc[0]
            other_rows.append(_format_plan_row(chosen, target_meal, 1))
            direct_plan = pd.DataFrame(other_rows)
            return {
                "status": "OptimalDirectSwap", "feasible": True, "meal_plan": direct_plan,
                "mutation_tier": 3, "preserved_all_others": True,
                "extra_budget": max(0.0, float(direct_plan["price"].sum()) - user["budget"]),
                "warnings": _collect_safety_warnings(direct_plan, user),
            }

    return {
        "status": "Infeasible", "feasible": False, "meal_plan": None, "mutation_tier": -1,
        "message": "Chưa tìm được món phù hợp để đổi bữa này theo đúng điều kiện ngân sách và sở thích hiện tại.",
    }


def generate_multiday_plan(user, days=7, history=None):
    days = max(1, min(14, int(days)))
    base_avoid = list(user.get("avoid_food_ids") or [])
    base_data = prepare_personalized_data(history or [])
    usage_count = {}
    recent_main = []
    daily_plans = []

    for day_idx in range(1, days + 1):
        day_user = dict(user)
        penalized_data = base_data.copy(deep=True)
        penalized_data["preference_score"] = penalized_data.apply(
            lambda r: float(r["preference_score"]) - 1.2 * usage_count.get(str(r["food_id"]), 0),
            axis=1,
        )

        attempts = [
            (list(dict.fromkeys(base_avoid + list(usage_count.keys()))), True),
            (list(dict.fromkeys(base_avoid + recent_main[-6:])), True),
            (list(dict.fromkeys(base_avoid + recent_main[-3:])), True),
            (base_avoid, True),
        ]
        if user["budget"] <= 55000:
            attempts.append((base_avoid, False))

        proper_bf_excl = _with_proper_breakfast_filter() if user["budget"] >= 75000 else None
        plan_df = None
        for avoid_try, strict_bf_sn in attempts:
            day_user["avoid_food_ids"] = avoid_try
            bf_tries = (proper_bf_excl, None) if proper_bf_excl is not None else (None,)
            for bf_excl_try in bf_tries:
                st, cand_plan = optimize_adaptive_meal(
                    data=penalized_data,
                    user=day_user,
                    alpha=0.35,
                    beta=0.45,
                    gamma=0.20,
                    forbid_breakfast_snack_repeat=strict_bf_sn,
                    slot_exclude_categories=bf_excl_try,
                )
                if st == "Optimal" and cand_plan is not None:
                    plan_df = cand_plan
                    break
            if plan_df is not None:
                break

        if plan_df is None:
            fallback = recommend_daily_meal_detailed(user=user, history=history)
            return {
                "status": "Infeasible", "feasible": False, "days": days, "daily_plans": daily_plans,
                "minimum_required_budget": fallback.get("minimum_required_budget"),
                "extra_budget": fallback.get("extra_budget"),
                "message": fallback.get("message") or f"Không đủ ngân sách để lập thực đơn {days} ngày khả thi trong tập V3.",
            }

        summary = summarize_meal_plan(plan_df, day_user)
        for fid in set(str(r["food_id"]) for _, r in plan_df.iterrows()):
            usage_count[fid] = usage_count.get(fid, 0) + 1
        recent_main.extend(str(r["food_id"]) for _, r in plan_df.iterrows() if r["meal"] in MAIN_MEALS)
        daily_plans.append({"day": day_idx, "meal_plan": to_json_compatible(plan_df), "summary": summary})

    avg_cost = float(np.mean([d["summary"]["total_cost"] for d in daily_plans]))
    avg_kcal = float(np.mean([d["summary"]["total_calories"] for d in daily_plans]))
    total_cost = float(np.sum([d["summary"]["total_cost"] for d in daily_plans]))
    all_main_ids = [m["food_id"] for d in daily_plans for m in d["meal_plan"] if m["meal"] in MAIN_MEALS]
    diversity = round(len(set(all_main_ids)) / max(1, len(all_main_ids)), 3)

    floor_note = ""
    if diversity < 0.55 and user["budget"] <= 55000:
        floor_note = (
            f" Lưu ý nhỏ: mức {int(round(user['budget'])):,}đ/ngày đang nằm sát giá sàn của bộ dữ liệu 177 món V3 nên số tổ hợp đủ chất bị giới hạn và dễ lặp món giữa các ngày. "
            "Nếu bạn nâng ngân sách lên khoảng 65.000–70.000đ/ngày, thực đơn cả tuần sẽ đổi món đa dạng mỗi ngày luôn nhé."
        )

    return {
        "status": "Optimal", "feasible": True, "days": days, "daily_plans": daily_plans,
        "floor_note": floor_note,
        "multiday_summary": {
            "days": days, "total_cost": round(total_cost), "avg_daily_cost": round(avg_cost),
            "avg_daily_calories": round(avg_kcal, 1),
            "unique_main_dishes": len(set(all_main_ids)), "total_main_meals": len(all_main_ids),
            "cross_day_diversity": diversity,
        },
    }


def find_similar_foods(food_id, meal, top_k=10, cheaper_only=True, user=None):
    if food_id not in food_id_to_index:
        raise ValueError("Không tìm thấy món ăn.")
    target_index = food_id_to_index[food_id]
    target_food = df.iloc[target_index]
    similarities = cosine_similarity(food_matrix[target_index].reshape(1, -1), food_matrix).flatten()

    candidates = df.copy(deep=True)
    candidates["similarity"] = similarities
    candidates = candidates[candidates["food_id"] != food_id]
    candidates = candidates[candidates["meal_type"].apply(lambda x: meal in x.split("|"))]
    if user is not None:
        candidates, _ = apply_hard_constraints(candidates, user)
    if cheaper_only:
        candidates = candidates[candidates["price"] < target_food["price"]]
    candidates = candidates[candidates["similarity"] > 0]
    return candidates.sort_values(by=["similarity", "price"], ascending=[False, True]).head(top_k).reset_index(drop=True)


def find_feasible_substitutions(user, food_id, meal, history=None, top_k=10, max_results=3):
    personalized_data = prepare_personalized_data(history or [])
    candidates = find_similar_foods(food_id=food_id, meal=meal, top_k=top_k, cheaper_only=True, user=user)
    if candidates.empty:
        candidates = find_similar_foods(food_id=food_id, meal=meal, top_k=top_k, cheaper_only=False, user=user)

    original_price = float(df.loc[df["food_id"] == food_id, "price"].iloc[0])
    results = []
    for _, candidate in candidates.iterrows():
        status, plan = optimize_adaptive_meal(data=personalized_data, user=user, craving_id=candidate["food_id"], craving_meal=meal)
        if status != "Optimal" or not validate_meal_plan(plan, user)["all_pass"]:
            continue
        candidate_price = float(candidate["price"])
        results.append({
            "food_id": candidate["food_id"], "food_name": candidate["food_name"],
            "similarity": float(candidate["similarity"]), "price": candidate_price,
            "saving_per_serving": original_price - candidate_price,
            "total_daily_cost": float(plan["price"].sum()),
            "total_calories": float(plan["calories"].sum()),
            "meal_plan": plan,
        })
        if len(results) >= max_results:
            break
    return results


def replan_meals(user, consumed_meals=None, history=None):
    consumed_meals = consumed_meals or {}
    personalized_data = prepare_personalized_data(history or [])
    status, plan = optimize_adaptive_meal(data=personalized_data, user=user, fixed_meals=consumed_meals if consumed_meals else None)
    if status == "Optimal":
        plan = plan.copy()
        plan["meal_status"] = plan.apply(lambda row: "consumed" if row["meal"] in consumed_meals else "recommended", axis=1)
        return {"status": status, "feasible": True, "meal_plan": plan, "extra_budget": 0, "warnings": _collect_safety_warnings(plan, user)}
    if status != "Infeasible":
        return {"status": status, "feasible": False, "meal_plan": None, "extra_budget": None}

    relaxed_status, relaxed_plan = optimize_adaptive_meal(
        data=personalized_data, user=user, alpha=1.0, beta=0.0, gamma=0.0,
        fixed_meals=consumed_meals if consumed_meals else None, enforce_budget=False,
    )
    if relaxed_status == "Optimal":
        minimum_cost = float(relaxed_plan["price"].sum())
        relaxed_plan = relaxed_plan.copy()
        relaxed_plan["meal_status"] = relaxed_plan["meal"].apply(lambda meal: "consumed" if meal in consumed_meals else "recommended")
        extra = max(0.0, minimum_cost - user["budget"])
        return {
            "status": status, "feasible": False, "meal_plan": None,
            "minimum_required_budget": minimum_cost, "min_feasible_budget": minimum_cost,
            "extra_budget": extra, "alternative_plan": relaxed_plan,
            "message": (
                f"Phần ngân sách còn lại ({int(round(user['budget'])):,}đ) chưa đủ để xếp các bữa còn lại cho đủ chất. "
                f"Cần khoảng {int(round(minimum_cost)):,}đ (thêm {int(round(extra)):,}đ)."
            ),
        }
    return {
        "status": status, "feasible": False, "meal_plan": None,
        "minimum_required_budget": None, "min_feasible_budget": None, "extra_budget": None,
        "relaxed_status": relaxed_status, "message": "Chưa tìm thấy phương án tái tối ưu khả thi cho các bữa còn lại.",
    }


def prepare_user_input(payload):
    required_fields = ["age", "gender", "activity", "budget"]
    missing_fields = [field for field in required_fields if field not in payload]
    if missing_fields:
        raise ValueError(f"Missing fields: {missing_fields}")

    user = calculate_reference_profile(
        age=int(payload["age"]), gender=payload["gender"], activity=payload["activity"],
        budget=float(payload["budget"]), calories_target=payload.get("calories_target"),
        protein_min=payload.get("protein_min"), priority=payload.get("priority", "balanced"),
        allergies=payload.get("allergies"), dislikes=payload.get("dislikes") or payload.get("excluded_ingredients"),
        max_spicy=payload.get("max_spicy"), diet=payload.get("diet", "normal"),
        strict_allergen=payload.get("strict_allergen", False), avoid_food_ids=payload.get("avoid_food_ids"),
        excluded_meals=payload.get("excluded_meals"), exclude_categories=payload.get("exclude_categories"),
        exclude_cooking_methods=payload.get("exclude_cooking_methods"),
        no_rice=payload.get("no_rice", False), ready_to_eat_only=payload.get("ready_to_eat_only", False),
    )
    history = payload.get("history", [])
    if not isinstance(history, list):
        raise ValueError("History must be a list.")
    return user, history


def to_json_compatible(value):
    if isinstance(value, pd.DataFrame):
        return json.loads(value.to_json(orient="records", force_ascii=False))
    if isinstance(value, dict):
        return {key: to_json_compatible(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_compatible(item) for item in value]
    if isinstance(value, np.generic):
        return to_json_compatible(value.item())
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def summarize_meal_plan(plan, user):
    if plan is None or plan.empty:
        return None
    total_cost = float(plan["price"].sum())
    total_calories = float(plan["calories"].sum())
    total_protein = float(plan["protein"].sum())
    total_carbs = float(plan["carbs"].sum())
    total_fat = float(plan["fat"].sum())
    total_servings = int(plan["quantity"].sum())
    unique_foods = int(plan["food_id"].nunique())
    preference_score = float(np.average(plan["preference_score"], weights=plan["quantity"]))

    excluded_meals = set(user.get("excluded_meals") or [])
    active_meals = [m for m in ALL_MEALS if m not in excluded_meals]
    energy_scale = sum(MEAL_ENERGY_SHARE[m] for m in active_meals) if excluded_meals else 1.0

    return {
        "total_cost": total_cost, "budget": float(user["budget"]),
        "remaining_budget": float(user["budget"]) - total_cost,
        "total_calories": total_calories, "calories_target": float(user["calories_target"]) * energy_scale,
        "total_protein": total_protein, "total_carbs": total_carbs, "total_fat": total_fat,
        "total_servings": total_servings, "unique_foods": unique_foods,
        "repeated_servings": total_servings - unique_foods,
        "diversity_score": unique_foods / total_servings, "preference_score": preference_score,
        "validation": validate_meal_plan(plan, user),
        "currency": "VND", "price_type": "estimated_per_serving",
    }


def verify_candidate_plan(plan,user,enforce_budget=True):
    if plan is None or plan.empty:
        return False,["no_plan"]
    required=["food_id","meal","quantity","price","calories","protein","carbs","fat","category"]
    if not set(required).issubset(plan.columns):
        return False,["missing_fields"]
    if plan[required].isna().any().any():
        return False,["missing_value"]
    if plan[["food_id","meal"]].duplicated().any():
        return False,["duplicate_rows"]
    errors=[]
    for _,row in plan.iterrows():
        fid,meal=str(row.food_id),str(row.meal)
        if fid not in food_id_to_index:
            errors.append("unknown_id")
            continue
        ref=df.iloc[food_id_to_index[fid]]
        try:
            qty=float(row.quantity)
        except (ValueError,TypeError):
            errors.append("invalid_quantity")
            continue
        if not np.isfinite(qty) or qty!=int(qty) or not 1<=qty<=(2 if meal=="snack" else 1):
            errors.append("invalid_quantity")
            continue
        if meal not in ALL_MEALS or meal in user.get("excluded_meals",[]) or meal not in str(ref.meal_type).split("|"):
            errors.append("invalid_slot")
        if str(row.category)!=str(ref.category):
            errors.append("category_mismatch")
        # [TV4 đề xuất] Món đã ăn rồi thì không loại được nữa: bỏ qua như validate_meal_plan đang làm
        if row.get("meal_status")!="consumed" and check_food_constraints(ref,user):
            errors.append("personal_constraint")
        for col in ["price","calories","protein","carbs","fat"]:
            try:
                v=float(row[col])
                if not np.isfinite(v) or not np.isclose(v,float(ref[col])*qty,rtol=1e-8,atol=1e-6):
                    errors.append(col+"_mismatch")
            except (TypeError,ValueError):
                errors.append(col+"_invalid")
    if errors:
        return False,sorted(set(errors))
    checks=validate_meal_plan(plan,user,enforce_budget=enforce_budget)
    if not checks.get("all_pass"):
        errors.extend([k for k,v in checks.items() if not v and k not in SOFT_CHECKS])
    return not errors, sorted(set(errors))


def plan_soft_warnings(plan,user):
    """Danh sách cảnh báo mềm (không từ chối) của một thực đơn."""
    try:
        p=plan if isinstance(plan,pd.DataFrame) else pd.DataFrame(plan or [])
        if p.empty:
            return []
        checks=validate_meal_plan(p,user)
    except Exception:
        return []
    return [k for k in SOFT_CHECKS if checks.get(k) is False]


def is_in_slot(plan,fid,meal):
    return bool(((plan.food_id.astype(str)==str(fid))&(plan.meal.astype(str)==meal)).any())

def check_plan(records,user,payload,substitute_id=None,enforce_budget=True):
    p=records.copy() if isinstance(records, pd.DataFrame) else pd.DataFrame(records or [])
    ok,errors=verify_candidate_plan(p,user,enforce_budget=enforce_budget)
    if not ok:
        return ok,errors
    action=payload["action"]
    if action=="craving" and not is_in_slot(p,payload["food_id"],payload["meal"]):
        errors.append("missing_craving")
    if action=="substitute":
        if substitute_id==payload["food_id"] or not is_in_slot(p,substitute_id,payload["meal"]):
            errors.append("invalid_substitution")
        if is_in_slot(p,payload["food_id"],payload["meal"]):
            errors.append("original_still_in_slot")
    if action=="replan":
        for meal,fid in payload.get("consumed_meals",{}).items():
            if not is_in_slot(p,fid,meal):
                errors.append("lost_consumed")
            s=p[p.meal==meal]
            if len(s)!=1 or s.iloc[0].get("meal_status")!="consumed" or s.quantity.sum()!=1:
                errors.append("consumed_changed")
    if action=="mutate" and payload.get("food_id") and not is_in_slot(p,payload["food_id"],payload["meal"]):
        errors.append("missing_target")
    if action == "recommend":
        for _,row in p.iterrows():
            ref=df.iloc[food_id_to_index[str(row.food_id)]]
            if not _food_allowed_for_slot_filters(ref,row.meal,
                slot_category_constraints=payload.get("slot_category_constraints"),
                slot_exclude_categories=payload.get("slot_exclude_categories"),
                slot_taste_constraints=payload.get("slot_taste_constraints"),
                slot_cooking_constraints=payload.get("slot_cooking_constraints")):
                errors.append("slot_constraint")
        if payload.get("require_snack") and not 1 <= p.loc[p.meal=="snack","quantity"].sum() <= 2:
            errors.append("required_snack")
    if action == "mutate":
        m=payload.get("meal")
        for slot,fid in (payload.get("pinned_meals") or {}).items():
            if slot!=m and not is_in_slot(p,fid,slot):
                errors.append("missing_pinned_meal")
        for _,row in p[p.meal==m].iterrows():
            ref=df.iloc[food_id_to_index[str(row.food_id)]]
            if not _food_allowed_for_slot_filters(ref,m,
                slot_category_constraints={m:payload.get("target_categories") or []},
                slot_exclude_categories={m:payload.get("exclude_categories") or []},
                slot_taste_constraints={m:payload.get("target_tastes") or []},
                slot_cooking_constraints={m:payload.get("target_cookings") or []}):
                errors.append("mutation_constraint")
        if m=="snack" and p.loc[p.meal==m,"quantity"].sum()==0:
            errors.append("required_snack")
        if not payload.get("food_id"):
            old_ids={str(it.get("food_id") or it.get("dishId")) for it in payload.get("active_meals",[]) if it.get("meal")==m}
            if set(p.loc[p.meal==m,"food_id"].astype(str)) & old_ids:
                errors.append("original_still_in_slot")
    return not errors,sorted(set(errors))



def _recompute_multiday_summary(result,user):
    plans=result.get("daily_plans") or []
    if not plans:
        return
    avg_cost=float(np.mean([d["summary"]["total_cost"] for d in plans]))
    avg_kcal=float(np.mean([d["summary"]["total_calories"] for d in plans]))
    total_cost=float(np.sum([d["summary"]["total_cost"] for d in plans]))
    ids=[m["food_id"] for d in plans for m in d["meal_plan"] if m["meal"] in MAIN_MEALS]
    ms=result.get("multiday_summary") or {}
    ms.update({"days":len(plans),"total_cost":round(total_cost),"avg_daily_cost":round(avg_cost),
               "avg_daily_calories":round(avg_kcal,1),"unique_main_dishes":len(set(ids)),
               "total_main_meals":len(ids),"cross_day_diversity":round(len(set(ids))/max(1,len(ids)),3)})
    result["multiday_summary"]=ms


def _resolve_single_day(user,history):
    """Giải lại riêng một ngày với đầy đủ ràng buộc cứng (kể cả chống trùng sáng/phụ)."""
    try:
        st,plan=optimize_adaptive_meal(data=prepare_personalized_data(history or []),user=user,
                                       forbid_breakfast_snack_repeat=True)
        if st=="Optimal" and plan is not None and verify_candidate_plan(plan,user)[0]:
            return plan
    except ValueError:
        pass
    return None


def _mutate_alternative(user,payload,history):
    """Khi đổi bữa không đạt: tìm phương án THAM KHẢO (không tự áp dụng).
    1) dời món đã ghim sang bữa khác nếu vẫn đủ ngân sách và đủ chất;
    2) nếu không được: phương án đủ chất nhưng cần thêm ngân sách."""
    try:
        data=prepare_personalized_data(history or [])
        m=payload.get("meal")
        if m not in ALL_MEALS:
            return None
        tf=payload.get("food_id")
        active=payload.get("active_meals") or []
        cat=payload.get("target_categories")
        old_ids=[str(it.get("food_id") or it.get("dishId")) for it in active if it.get("meal")==m]
        current_by_meal={}
        for it in active:
            slot=it.get("meal"); fid=str(it.get("food_id") or it.get("dishId") or "")
            if slot in MAIN_MEALS and slot!=m and fid in food_id_to_index and slot not in current_by_meal:
                current_by_meal[slot]=fid
        pinned={k:v for k,v in (payload.get("pinned_meals") or {}).items()
                if k!=m and k in MAIN_MEALS and v in food_id_to_index}
        kw=dict(
            craving_id=tf, craving_meal=m if tf else None,
            slot_category_constraints={m:list(cat)} if cat else None,
            slot_exclude_categories={m:list(payload["exclude_categories"])} if payload.get("exclude_categories") else None,
            slot_exclude_food_ids={m:old_ids} if (old_ids and tf is None) else None,
            slot_taste_constraints={m:list(payload["target_tastes"])} if payload.get("target_tastes") else None,
            slot_cooking_constraints={m:list(payload["target_cookings"])} if payload.get("target_cookings") else None,
            require_snack=(m=="snack"),
        )
        def solve(fixed,enforce_budget):
            try:
                st,plan=optimize_adaptive_meal(data=data,user=user,fixed_meals=fixed or None,
                                               enforce_budget=enforce_budget,**kw)
            except ValueError:
                return None
            if st!="Optimal" or plan is None:
                return None
            ok,_=verify_candidate_plan(plan,user,enforce_budget=enforce_budget)
            return plan if ok else None

        best=None
        for slot,fid in pinned.items():
            row=df.iloc[food_id_to_index[fid]]
            for alt in str(row.meal_type).split("|"):
                if alt in MAIN_MEALS and alt not in (slot,m) and alt not in pinned:
                    fixed={**{k:v for k,v in pinned.items() if k!=slot},alt:fid}
                    plan=solve(fixed,True)
                    if plan is not None and (best is None or plan.price.sum()<best["plan"].price.sum()):
                        best={"plan":plan,"name":str(row.food_name),"from":slot,"to":alt}
        if best:
            cost=float(best["plan"].price.sum())
            return {"kind":"relocate_pinned","plan":best["plan"],"extra_budget":0.0,
                    "message":(f"Giữ {best['name']} ở {MEAL_LABEL_VI[best['from']]} thì không có thực đơn đủ chất trong ngân sách "
                               f"khi đổi {MEAL_LABEL_VI[m]} theo yêu cầu. Nếu dời {best['name']} sang {MEAL_LABEL_VI[best['to']]}, "
                               f"mình có phương án {int(round(cost)):,}đ đạt đủ ràng buộc. Đây là phương án tham khảo, chưa áp dụng.")}
        for fixed in (current_by_meal,pinned,{}):
            plan=solve(fixed,False)
            if plan is not None:
                extra=max(0.0,float(plan.price.sum())-float(user["budget"]))
                return {"kind":"extra_budget","plan":plan,"extra_budget":extra,
                        "message":(f"Để đổi {MEAL_LABEL_VI[m]} theo yêu cầu mà vẫn đủ chất, cần thêm khoảng {int(round(extra)):,}đ ngân sách "
                                   f"(tổng {int(round(float(plan.price.sum()))):,}đ). Đây là phương án tham khảo, chưa áp dụng.")}
    except Exception:
        return None
    return None


def _apply_candidate_gate(result,user,payload,history=None):
    """Validate actual plans before returning API result; preserve existing keys.
    [TV4 đề xuất] Kiểm tra CỨNG -> từ chối; kiểm tra MỀM -> cảnh báo (soft_warnings);
    multiday kiểm từng ngày; mutate không đạt -> trả phương án tham khảo."""
    action=payload["action"]
    reasons=[]
    checked=0
    soft=set()
    rejected_days=[]
    if action=="substitute":
        kept=[]
        for sub in result.get("substitutions",[]) or []:
            checked+=1
            ok,why=check_plan(sub.get("meal_plan"),user,payload,substitute_id=sub.get("food_id"))
            if ok:
                plan=sub["meal_plan"] if isinstance(sub["meal_plan"],pd.DataFrame) else pd.DataFrame(sub["meal_plan"])
                ref=df.iloc[food_id_to_index[str(sub["food_id"])]]
                origin=df.iloc[food_id_to_index[str(payload["food_id"])]]
                expected={"price":float(ref.price),"saving_per_serving":float(origin.price-ref.price),
                          "total_daily_cost":float(plan.price.sum()),"total_calories":float(plan.calories.sum())}
                ok=all(k in sub and np.isclose(float(sub[k]),v,rtol=1e-8,atol=1e-6) for k,v in expected.items())
                if not ok:why=["substitution_summary_mismatch"]
                else:soft.update(plan_soft_warnings(plan,user))
            if ok:kept.append(sub)
            else:reasons.extend(why)
        # Match notebook conservative policy: reject whole response if any sub invalid.
        result["substitutions"]=kept if not reasons else []
        result["feasible"]=bool(result["substitutions"] and result.get("feasible"))
        if not result["feasible"]:result["substitutions"]=[]
    elif action=="multiday":
        valid_days=[]
        for d in result.get("daily_plans",[]) or []:
            checked+=1
            day_df=pd.DataFrame(d["meal_plan"])
            ok,why=verify_candidate_plan(day_df,user)
            if not ok:
                fixed=_resolve_single_day(user,history)
                if fixed is not None:
                    d["meal_plan"]=to_json_compatible(fixed)
                    d["summary"]=summarize_meal_plan(fixed,user)
                    d["resolved_again"]=True
                    day_df=fixed; ok=True
            if ok:
                soft.update(plan_soft_warnings(day_df,user))
                valid_days.append(d)
            else:
                rejected_days.append({"day":d.get("day"),"reasons":sorted(set(why))})
                reasons.extend(why)
        if result.get("feasible") and len(result.get("daily_plans",[]))!=result.get("days"):
            reasons.append("incomplete_multiday")
        if reasons:
            # Giữ lại các ngày đạt, chỉ báo ngày lỗi (không bỏ cả lịch)
            result["daily_plans"]=valid_days
            result["rejected_days"]=rejected_days
            result.pop("multiday_summary",None)
        elif result.get("feasible") and any(d.get("resolved_again") for d in valid_days):
            _recompute_multiday_summary(result,user)
    elif result.get("meal_plan") is not None:
        checked+=1
        ok,why=check_plan(result["meal_plan"],user,payload)
        if not ok:reasons.extend(why)
        else:soft.update(plan_soft_warnings(result["meal_plan"],user))
    elif result.get("feasible"):
        reasons.append("missing_plan")

    alt_info=None
    if action=="mutate" and (reasons or not result.get("feasible")):
        alt_info=_mutate_alternative(user,payload,history)
        if alt_info:
            result["alternative_plan"]=alt_info["plan"]
            result["alternative_kind"]=alt_info["kind"]
            result["alternative_validation"]={"verified_non_budget":True,"accepted":False,"reasons":[]}

    # Relaxed alternatives are not accepted plans. Validate catalog and non-budget
    # constraints; do not require conflicting craving for fallback recommendations.
    alternative=result.get("alternative_plan")
    if alternative is not None and alt_info is None:
        alt_payload=dict(payload)
        if action=="craving" and result.get("status")=="ConflictWithConstraints":
            alt_payload["action"]="recommend"
        alt_ok,alt_why=check_plan(alternative,user,alt_payload,enforce_budget=False)
        if not alt_ok:
            result["alternative_plan"]=None
            result.pop("alternative_summary",None)
        result["alternative_validation"]={"verified_non_budget":bool(alt_ok),
            "accepted":False,"reasons":alt_why}
    if reasons:
        result["feasible"]=False
        result["status"]="RejectedByValidator"
        result["meal_plan"]=None
        result.pop("summary",None)
        result["message"]="Kết quả chưa đáp ứng đầy đủ ràng buộc; chưa thể chấp nhận thực đơn."
        result["extra_budget"]=None
        if action=="multiday" and rejected_days:
            bad=", ".join(str(r["day"]) for r in rejected_days)
            result["message"]=(f"Ngày {bad} chưa đạt kiểm định nên chưa thể chấp nhận lịch. "
                               f"Các ngày còn lại ({len(result.get('daily_plans') or [])}) vẫn đạt.")
    if alt_info:
        result["message"]=alt_info["message"]
        result["extra_budget"]=alt_info["extra_budget"]
    if soft and result.get("feasible"):
        msgs=[SOFT_CHECK_MESSAGES[k] for k in sorted(soft)]
        result["soft_warnings"]=sorted(soft)
        result["warnings"]=list(result.get("warnings") or [])+msgs
    result["candidate_validation"]={"verified":bool(result.get("feasible") and not reasons and checked>0),
        "checked_plans":checked,"reasons":sorted(set(reasons)),"scope":"catalog_and_engine_constraints",
        "soft_warnings":sorted(soft)}
    return result

def process_request(payload):
    user, history = prepare_user_input(payload)
    action = payload.get("action", "recommend")

    if action == "recommend":
        result = recommend_daily_meal_detailed(
            user=user, history=history,
            slot_category_constraints=payload.get("slot_category_constraints"),
            slot_exclude_categories=payload.get("slot_exclude_categories"),
            slot_taste_constraints=payload.get("slot_taste_constraints"),
            slot_cooking_constraints=payload.get("slot_cooking_constraints"),
            require_snack=bool(payload.get("require_snack", False)),
        )
    elif action == "craving":
        result = recommend_craving(user=user, food_id=payload["food_id"], meal=payload["meal"], history=history)
    elif action == "mutate":
        result = mutate_meal_plan(
            user=user, active_meals=payload.get("active_meals") or [], target_meal=payload["meal"],
            target_food_id=payload.get("food_id"), target_categories=payload.get("target_categories"),
            exclude_categories=payload.get("exclude_categories"), target_tastes=payload.get("target_tastes"),
            target_cookings=payload.get("target_cookings"), pinned_meals=payload.get("pinned_meals"),
            history=history,
        )
    elif action == "multiday":
        result = generate_multiday_plan(user=user, days=int(payload.get("days", 7)), history=history)
    elif action == "substitute":
        substitutions = find_feasible_substitutions(user=user, food_id=payload["food_id"], meal=payload["meal"], history=history)
        result = {"status": "Success" if substitutions else "NoFeasibleSubstitution", "feasible": bool(substitutions), "substitutions": substitutions}
    elif action == "replan":
        result = replan_meals(user=user, consumed_meals=payload.get("consumed_meals", {}), history=history)
    else:
        raise ValueError(f"Unsupported action: {action}")

    result = _apply_candidate_gate(result, user, {**payload, "action": action}, history=history)

    if result.get("meal_plan") is not None:
        result["summary"] = summarize_meal_plan(result["meal_plan"], user)
    if result.get("alternative_plan") is not None:
        result["alternative_summary"] = summarize_meal_plan(result["alternative_plan"], user)

    result["action"] = action
    result["dataset_version"] = _data_source["version"]
    result["dataset_fallback_used"] = _data_source["fallback_used"]
    result["engine_revision"] = ENGINE_REVISION
    result["feature_encoding"] = FEATURE_ENCODING
    result["engine_version"] = ENGINE_VERSION
    result["solver_backend"] = get_active_solver_name()
    result["applied_constraints"] = {
        "allergies": user["allergies"], "dislikes": user["dislikes"], "max_spicy": user["max_spicy"],
        "diet": user["diet"], "no_rice": user["no_rice"], "strict_allergen": user["strict_allergen"],
        "avoid_food_ids_count": len(user["avoid_food_ids"]), "excluded_meals": user["excluded_meals"],
        "forbid_main_meal_repeat": True,
    }
    return to_json_compatible(result)


def initialize_engine(data_path=None):
    global df, mlb, food_matrix, food_id_to_index, _data_source
    if data_path is None:
        # [TV4 nối DAL của TV2] SQLite V4, thiếu file DB thì DAL tự quay về food_master_v3.csv
        import data_access as dal
        source = dal.get_data_source_info()
        data = dal.load_food_catalog()
    else:
        data = pd.read_csv(data_path)
        source = {"version": "CSV-Explicit", "fallback_used": False}
    required_columns = [
        "food_id", "food_name", "serving_size_g", "calories", "protein", "carbs",
        "fat", "price", "category", "ingredients", "cooking_method", "taste_tags", "meal_type",
    ]
    if not set(required_columns).issubset(data.columns):
        raise ValueError("Missing required columns.")
    if data[required_columns].isna().any().any():
        raise ValueError("Missing required values.")
    if not data["food_id"].is_unique:
        raise ValueError("Duplicate food IDs.")

    data["meal_type"] = data["meal_type"].apply(normalize_meal_type)
    if not set(data["meal_type"].str.split("|").explode()).issubset(set(ALL_MEALS)):
        raise ValueError("Invalid meal labels.")

    numeric_columns = ["serving_size_g", "calories", "protein", "carbs", "fat", "price"]
    for col in numeric_columns:
        data[col] = pd.to_numeric(data[col], errors="raise")
    if not np.isfinite(data[numeric_columns].to_numpy()).all() or (data[numeric_columns] < 0).any().any():
        raise ValueError("Invalid numeric values.")
    if (data[["serving_size_g", "calories", "price"]] <= 0).any().any():
        raise ValueError("Invalid serving, energy or price.")

    data["allergens"] = data["allergens"].fillna("Chưa xác định") if "allergens" in data.columns else "Chưa xác định"
    data["spicy_level"] = pd.to_numeric(data["spicy_level"], errors="coerce").fillna(0).astype(int) if "spicy_level" in data.columns else 0

    # Deterministic row order: equal-cost solver ties cannot depend on input row order.
    data = data.sort_values("food_id", kind="stable").reset_index(drop=True)
    encoder, matrix, mapping = build_food_features(data)
    df, mlb, food_matrix, food_id_to_index = data, encoder, matrix, mapping
    _data_source = source

    return {
        "food_records": len(df), "encoded_features": food_matrix.shape[1],
        "engine_version": ENGINE_VERSION, "solver_backend": get_active_solver_name(), "status": "READY",
        "dataset_version": _data_source["version"], "dataset_fallback_used": _data_source["fallback_used"],
        "engine_revision": ENGINE_REVISION, "feature_encoding": FEATURE_ENCODING,
    }
