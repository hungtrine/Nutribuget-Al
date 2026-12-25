"""
Đổi đúng một bữa (TV4).

Engine khóa các bữa chính khác khi đổi món nhưng được tự thêm hoặc đổi bữa phụ, nên người dùng nhờ đổi bữa sáng
lại thấy bữa phụ đổi theo. Ở đây thử trước phương án chỉ thay món của bữa được yêu cầu, mọi bữa khác giữ nguyên,
và chỉ nhận khi bộ kiểm định của engine (check_plan) cho đạt. Không có món nào đạt thì gọi engine như cũ; nếu engine
phải đổi từ hai bữa chính khác trở lên thì tìm thêm phương án chỉ đổi một bữa chính.

Dùng qua allergy_guard.process_request(payload, run=slot_swap.run) để vẫn qua đủ các lớp chặn dị ứng.
"""
from itertools import combinations
from typing import Any, Dict, List, Optional

import pandas as pd

import nutribudget_engine as engine


def _best(kept, choices, cost, kcal, user, payload):
    """Phương án đạt kiểm định, ưu tiên: không cảnh báo, hợp sở thích, sát mục tiêu năng lượng."""
    best, best_key = None, None
    for new in choices:
        total = kcal + sum(m["calories"] for m in new)
        if cost + sum(m["price"] for m in new) > user["budget"] or not user["calories_min"] <= total <= user["calories_max"]:
            continue
        plan = pd.DataFrame(kept + new)
        if not engine.check_plan(plan, user, {**payload, "action": "mutate"})[0]:
            continue
        soft = engine.plan_soft_warnings(plan, user)
        key = (len(soft), -sum(m["preference_score"] for m in new) / len(new), abs(total - user["calories_target"]),
               [m["food_id"] for m in new])
        if best_key is None or key < best_key:
            best, best_key = (plan, soft), key
    return best


def _exact(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    target = payload.get("meal")
    active = payload.get("active_meals") or []
    others = [m for m in active if m.get("meal") != target]
    if not {m.get("meal") for m in others} >= set(engine.MAIN_MEALS) - {target}:
        return None
    user, history = engine.prepare_user_input(payload)
    data = engine.prepare_personalized_data(history)

    def row_of(food_id: Any):
        idx = engine.food_id_to_index.get(str(food_id))
        return None if idx is None else data.iloc[idx]

    kept = []
    for m in others:
        row = row_of(m.get("food_id") or m.get("dishId"))
        if row is None:
            return None
        kept.append({**engine._format_plan_row(row, m["meal"], int(m.get("quantity") or 1)),
                     "meal_status": m.get("meal_status") or "recommended"})

    old = {str(m.get("food_id") or m.get("dishId")) for m in active if m.get("meal") == target}
    used = {str(m["food_id"]) for m in kept}
    wanted = payload.get("food_id")
    candidates, _ = engine.apply_hard_constraints(data.copy(), user)

    options: List[Dict[str, Any]] = []
    for _, row in candidates.iterrows():
        fid = str(row["food_id"])
        if target not in str(row["meal_type"]).split("|") or (fid != wanted if wanted else fid in old | used):
            continue
        if not wanted and not engine._food_allowed_for_slot_filters(
            row, target,
            slot_category_constraints={target: payload.get("target_categories") or []},
            slot_exclude_categories={target: payload.get("exclude_categories") or []},
            slot_taste_constraints={target: payload.get("target_tastes") or []},
            slot_cooking_constraints={target: payload.get("target_cookings") or []},
        ):
            continue
        options.append({**engine._format_plan_row(row, target, 1), "meal_status": "recommended"})

    cost, kcal = sum(m["price"] for m in kept), sum(m["calories"] for m in kept)
    best = _best(kept, [[o] for o in options], cost, kcal, user, payload)
    if best is None and target == "snack" and not wanted:  # bữa phụ được phép có hai món
        best = _best(kept, [list(p) for p in combinations(options, 2)], cost, kcal, user, payload)
    if best is None:
        return None

    plan, soft = best
    warnings = list(engine._collect_safety_warnings(plan, user) or []) + [engine.SOFT_CHECK_MESSAGES[k] for k in sorted(soft)]
    return engine.to_json_compatible({
        "status": "OptimalDirectSwap", "feasible": True, "meal_plan": plan, "summary": engine.summarize_meal_plan(plan, user),
        "mutation_tier": 0, "preserved_all_others": True, "extra_budget": 0, "warnings": warnings, "soft_warnings": sorted(soft),
        "candidate_validation": {"verified": True, "checked_plans": 1, "reasons": [],
                                 "scope": "catalog_and_engine_constraints", "soft_warnings": sorted(soft)},
        "action": "mutate", "dataset_version": engine._data_source["version"],
        "dataset_fallback_used": engine._data_source["fallback_used"], "engine_revision": engine.ENGINE_REVISION,
        "feature_encoding": engine.FEATURE_ENCODING, "engine_version": engine.ENGINE_VERSION,
        "solver_backend": "exact-slot-search",
        "applied_constraints": {
            "allergies": user["allergies"], "dislikes": user["dislikes"], "max_spicy": user["max_spicy"], "diet": user["diet"],
            "no_rice": user["no_rice"], "strict_allergen": user["strict_allergen"],
            "avoid_food_ids_count": len(user["avoid_food_ids"]), "excluded_meals": user["excluded_meals"],
            "forbid_main_meal_repeat": True,
        },
    })


def _main_changes(payload: Dict[str, Any], result: Dict[str, Any]) -> int:
    new = {m["meal"]: str(m["food_id"]) for m in result.get("meal_plan") or [] if m["meal"] in engine.MAIN_MEALS}
    return sum(
        m["meal"] != payload.get("meal") and new.get(m["meal"]) != str(m.get("food_id") or m.get("dishId"))
        for m in payload.get("active_meals") or [] if m.get("meal") in engine.MAIN_MEALS
    )


def run(payload: Dict[str, Any]) -> Dict[str, Any]:
    exact = _exact(payload)
    if exact:
        return exact
    result = engine.process_request(payload)
    if not result.get("feasible") or _main_changes(payload, result) < 2:
        return result
    locked = {payload.get("meal")} | set(payload.get("pinned_meals") or {})
    for slot in ("breakfast", "dinner", "lunch"):  # thả một bữa, khóa các bữa chính còn lại
        if slot in locked:
            continue
        other = engine.process_request({**payload, "active_meals": [m for m in payload["active_meals"] if m.get("meal") != slot]})
        if other.get("feasible") and _main_changes(payload, other) < 2:
            other["preserved_all_others"] = False
            return other
    return result
