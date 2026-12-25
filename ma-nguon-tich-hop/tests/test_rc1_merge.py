"""Kiểm thử phần ghép bản vá RC1 của TV1 vào V3.4.1: chặn mục tiêu kcal và phần chặn dị ứng cùng chạy."""
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "NutriBudget_AI_Backend"))

import dialogue_manager as dm
import main
import nutribudget_engine as engine
import session_store

client = TestClient(main.app)
PROFILE = {"age": 21, "gender": "female", "activity": "moderate", "budget": 80000}


def say(sid, message, **extra):
    r = client.post("/chat", json={**PROFILE, **extra, "session_id": sid, "message": message})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def sid():
    return f"rc1-{uuid.uuid4()}"


@pytest.mark.parametrize("message", [
    "Lên thực đơn 800 kcal với 80k",
    "Tôi muốn ăn 1000 kcal mỗi ngày, lên thực đơn 80k",
    "Lên thực đơn 7 ngày 1000 kcal 80k",
    "lên thực đơn 6000 kcal với 80k",
])
def test_out_of_range_calories_explained_and_next_turn_works(sid, message):
    first = say(sid, message)
    assert first["router_branch"] == "calories_out_of_range"
    assert first["meal_card"] is None and first["multiday_cards"] is None
    assert "1.200" in first["reply"] and "5.000" in first["reply"]
    assert first["session_state"]["profile"]["calories_target"] is None
    second = say(sid, "Lên thực đơn 80k hôm nay")
    assert second["meal_card"]["summary"]["total_calories"] > 1200


def test_reply_range_matches_engine_limits():
    for ok in (1200, 5000):
        assert dm._calories_supported(ok)
    for bad in (1199, 5001, float("nan")):
        assert not dm._calories_supported(bad)


def test_rejected_target_keeps_previous_good_one(sid):
    say(sid, "Lên thực đơn 1800 kcal với 80k")
    out = say(sid, "Lên thực đơn 800 kcal với 80k")
    assert out["session_state"]["profile"]["calories_target"] == 1800


def test_session_saved_by_older_version_recovers(sid):
    state = dm._default_session_state({**PROFILE, "calories_target": 800})
    session_store.save_session(sid, state)
    assert say(sid, "Lên thực đơn 80k hôm nay")["router_branch"] == "calories_out_of_range"
    assert say(sid, "Lên thực đơn 80k hôm nay")["meal_card"] is not None


def test_eaten_calories_are_not_a_daily_target(sid):
    say(sid, "Lên thực đơn 1800 kcal với 80k")
    out = say(sid, "Sáng nay tôi đã ăn 800 kcal, tính lại phần còn lại")
    assert out["router_branch"] != "calories_out_of_range"
    assert out["session_state"]["profile"]["calories_target"] == 1800


def test_deficit_request_is_not_a_target(sid):
    out = say(sid, "giảm 700 kcal so với duy trì, lên thực đơn")
    assert out["router_branch"] != "calories_out_of_range"
    assert out["session_state"]["profile"]["calories_target"] >= 1200


def test_allergy_guard_still_active_on_rc1_engine():
    r = client.post("/recommend", json={**PROFILE, "budget": 120000, "allergies": ["tôm"]}).json()
    assert r["engine_revision"] == engine.ENGINE_REVISION
    assert r["feasible"] is True
    labels = engine.df.set_index("food_id")["allergens"]
    for m in r["meal_plan"]:
        assert "Chưa xác định" not in labels[m["food_id"]] and "Hải sản" not in labels[m["food_id"]]
