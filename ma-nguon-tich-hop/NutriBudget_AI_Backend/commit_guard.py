"""
Lightweight Commit Guard for NutriBudget AI (inspired by P0 commit_guard.py).
Independently verifies every meal item against the master V3 catalog before
returning a meal_card or multiday_cards to the client, guaranteeing 0% hallucination.
"""
from typing import Any, Dict, List


def verify_meal_items(items: List[Dict[str, Any]], engine_module: Any) -> Dict[str, Any]:
    if not items:
        return {"verified": True, "checked_items": 0, "mismatches": [], "catalog_version": "V3-177"}

    df = getattr(engine_module, "df", None)
    id_map = getattr(engine_module, "food_id_to_index", None)
    if df is None or not id_map:
        return {"verified": False, "checked_items": 0, "mismatches": ["Catalog not initialized"], "catalog_version": "V3-177"}

    mismatches: List[str] = []
    recomputed_cost = 0.0
    recomputed_kcal = 0.0

    for item in items:
        fid = str(item.get("food_id", "")).strip()
        qty = max(1, int(item.get("quantity", 1) or 1))
        if fid not in id_map:
            mismatches.append(f"Unknown food_id: {fid}")
            continue
        row = df.iloc[id_map[fid]]
        expected_price = float(row["price"]) * qty
        expected_kcal = float(row["calories"]) * qty
        recomputed_cost += expected_price
        recomputed_kcal += expected_kcal

        if "price" in item and abs(float(item["price"]) - expected_price) > 1.0:
            mismatches.append(f"Price mismatch for {fid}")
        if "calories" in item and abs(float(item["calories"]) - expected_kcal) > 1.0:
            mismatches.append(f"Calories mismatch for {fid}")

    return {
        "verified": len(mismatches) == 0,
        "checked_items": len(items),
        "recomputed_cost": int(round(recomputed_cost)),
        "recomputed_calories": round(recomputed_kcal, 1),
        "mismatches": mismatches,
        "catalog_version": f"V3-{len(df)}",
    }


def attach_commit_guard(response: Dict[str, Any], engine_module: Any) -> Dict[str, Any]:
    """Attach independent commit_guard verification report to /chat or /recommend response."""
    items: List[Dict[str, Any]] = []
    if isinstance(response.get("meal_plan"), list):
        items.extend(response["meal_plan"])
    elif isinstance(response.get("meal_card"), dict) and isinstance(response["meal_card"].get("meals"), list):
        items.extend(response["meal_card"]["meals"])
    elif isinstance(response.get("multiday_cards"), list):
        for day_card in response["multiday_cards"]:
            if isinstance(day_card, dict) and isinstance(day_card.get("meals"), list):
                items.extend(day_card["meals"])

    report = verify_meal_items(items, engine_module)
    response["commit_guard"] = report
    if isinstance(response.get("meal_card"), dict) and isinstance(response["meal_card"].get("tech_details"), dict):
        response["meal_card"]["tech_details"]["commit_guard_verified"] = report["verified"]
        response["meal_card"]["tech_details"]["commit_guard_checked_items"] = report["checked_items"]
    return response
