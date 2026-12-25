"""Đổi món bằng nút (qua /recommend) rồi đổi bữa khác qua chat: chat phải dựa trên thực đơn đang hiển thị."""
import copy
import sys
import uuid
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "NutriBudget_AI_Backend"))

import nutribudget_engine as engine
import dialogue_manager as dm

engine.initialize_engine()
BASE = {"age": 21, "gender": "female", "activity": "moderate", "budget": 80000}


def _ids(card, meal):
    return sorted(m["food_id"] for m in card["meals"] if m["meal"] == meal)


def _start(message="Lên thực đơn hôm nay 80k"):
    sid = f"pytest_sync_{uuid.uuid4().hex}"
    r = dm.handle_chat_turn({**BASE, "session_id": sid, "message": message})
    return sid, copy.deepcopy(r["session_state"]["active_menu"])


def _swap_by_button(card, meal):
    old = _ids(card, meal)[0]
    res = engine.process_request({**BASE, "action": "substitute", "food_id": old, "meal": meal})
    plan = res["substitutions"][0]["meal_plan"]
    return {**card, "meals": [dict(m) for m in plan]}


def test_chat_swap_keeps_dish_swapped_by_button():
    sid, card = _start()
    shown = _swap_by_button(card, "lunch")
    assert _ids(shown, "lunch") != _ids(card, "lunch")
    r = dm.handle_chat_turn({**BASE, "session_id": sid, "message": "Đổi món bữa sáng giúp mình", "active_menu": shown})
    assert r["engine_result"]["feasible"] is True
    assert _ids(r["meal_card"], "lunch") == _ids(shown, "lunch")
    assert _ids(r["meal_card"], "breakfast") != _ids(shown, "breakfast")


def test_unknown_or_malformed_menu_is_ignored():
    sid, card = _start()
    for bad in ({"meals": [{"meal": "lunch", "food_id": "KHONG-CO"}]}, {"meals": [{"meal": "lunch"}]}, {"meals": ["x"]}):
        state = dm.get_or_load_session(sid, {**BASE, "active_menu": bad})
        assert state["active_menu"]["meals"] == card["meals"]


def test_pin_dropped_only_when_dish_left_the_menu():
    sid, card = _start()
    state = dm.get_or_load_session(sid, BASE)
    lunch, dinner = _ids(card, "lunch")[0], _ids(card, "dinner")[0]
    state["pinned_meals"] = {"lunch": lunch, "dinner": dinner}
    dm.get_or_load_session(sid, {**BASE, "active_menu": copy.deepcopy(card)})
    assert state["pinned_meals"] == {"lunch": lunch, "dinner": dinner}
    shown = copy.deepcopy(card)
    other = next(f for f in engine.df["food_id"] if f != lunch)
    next(m for m in shown["meals"] if m["meal"] == "lunch")["food_id"] = other
    dm.get_or_load_session(sid, {**BASE, "active_menu": shown})
    assert state["pinned_meals"] == {"dinner": dinner}
