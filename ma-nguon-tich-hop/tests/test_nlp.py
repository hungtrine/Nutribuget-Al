"""Test tích hợp NLP (V2, phát triển từ V1 của TV3) qua nlu_adapter. Khi thay bản NLP mới, chạy lại file này."""
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent / "NutriBudget_AI_Backend"
sys.path.insert(0, str(BACKEND_DIR))
os.environ.setdefault("NB_STATE_DB", str(Path(tempfile.mkdtemp()) / "s.sqlite3"))

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
import nlu_adapter  # noqa: E402

client = TestClient(main.app)


def parse(msg):
    return client.post("/nlu/parse", json={"message": msg}).json()


def chat(msg, session=None, **extra):
    r = client.post("/chat", json={"session_id": session or f"nlp-{uuid.uuid4()}", "message": msg, "budget": 80000, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def test_health_reports_nlp_engine():
    assert client.get("/health").json()["nlp_engine"] == "hybrid:nlp_v3"


@pytest.mark.parametrize("msg,meal", [
    ("Tối ưu thực đơn với 80000 đồng", None),
    ("toi uu thuc don voi 80000 dong", None),
    ("Gợi ý bữa tối 30k", "dinner"),
    ("Gợi ý món cho tối nay", "dinner"),
])
def test_dinner_only_when_said(msg, meal):
    assert parse(msg)["meal"] == meal


@pytest.mark.parametrize("msg", ["Xin chào", "hello", "Hôm nay trời đẹp", "Cảm ơn bạn", "Bạn là ai?"])
def test_small_talk_does_not_build_a_menu(msg):
    body = chat(msg)
    assert body["intent"] == "other" and not body["meal_card"] and body["reply"]


@pytest.mark.parametrize("msg", ["Chào bạn, lên thực đơn 70k", "Hôm nay ăn gì với 60k", "Gợi ý thực đơn hôm nay", "70k"])
def test_menu_requests_still_work(msg):
    body = chat(msg)
    assert body["intent"] in ("recommend", "profile_update")


def test_negated_request_is_respected():
    body = chat("Đừng tối ưu thực đơn")
    assert body["intent"] == "clarify" and not body["meal_card"]


def test_replan_uses_eaten_food_or_asks():
    known = chat("Sáng nay tôi đã ăn cháo trai, tính lại giúp")
    assert known["intent"] == "replan"
    eaten = [m for m in known["meal_card"]["meals"] if m["meal"] == "breakfast"]
    assert eaten and eaten[0]["food_id"] == "VPF-000250"
    unknown = chat("Vừa ăn bánh mì, tính lại")
    assert unknown["intent"] == "clarify" and not unknown["meal_card"]


def test_allergy_from_old_parser_is_kept():
    body = chat("Tôi dị ứng tôm, lên thực đơn 80k")
    assert "tôm" in body["session_state"]["profile"]["allergies"] and body["meal_card"]


@pytest.mark.parametrize("env,status", [({"NLP_MODEL_DIR": "nlp_v1"}, "hybrid:nlp_v1"), ({"NLU_ENGINE": "rules"}, "rules"), ({"NLP_MODEL_DIR": "khong_co"}, "rules_fallback")])
def test_switch_and_fallback(env, status):
    code = "import nlu_adapter as a, nutribudget_engine as e; e.initialize_engine(); print(a.get_status(), a.parse('Lên thực đơn 70k', df_foods=e.df)['budget'])"
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, env={**os.environ, **env}, capture_output=True, text=True)
    assert out.stdout.split() == [status, "70000"], out.stderr


# ---------- Phần nâng cấp V2 ----------
@pytest.mark.parametrize("msg,food_id", [
    ("Trưa nay cho mình bún riêu", "VPF-000233"),
    ("Thèm bún bò huế quá", "VPF-000219"),
    ("thèm chuối", "VPF-000401"),
    ("Muốn ăn đậu hũ kho nấm", "VPF-000048"),
])
def test_tv2_aliases_reach_the_menu(msg, food_id):
    body = chat(msg)
    assert body["intent"] == "craving" and body["parsed"]["food_id"] == food_id


@pytest.mark.parametrize("msg", ["Tạo thực đơn với 70k", "tao thuc don voi 70k", "Tôi bị táo bón nên ăn gì", "Ăn gì cho no lâu"])
def test_short_aliases_are_not_false_foods(msg):
    p = parse(msg)
    assert p["intent"] == "recommend" and not p["food_id"]


@pytest.mark.parametrize("msg,budget", [("Lên thực đơn 7 chục", 70000), ("Lập thực đơn tầm 1 trăm nghìn", 100000), ("Lên menu tối đa 80k", 80000)])
def test_spoken_budget(msg, budget):
    assert parse(msg)["budget"] == budget


def test_swap_asks_which_meal_or_finds_it():
    s = f"nlp-{uuid.uuid4()}"
    menu = chat("Lên thực đơn hôm nay 80k", s)["meal_card"]["meals"]
    asked = chat("Đổi món giúp mình", s)
    assert asked["intent"] == "clarify" and not asked["meal_card"]
    lunch = next(m for m in menu if m["meal"] == "lunch")
    swapped = chat(f"Ngán {lunch['food_name']} rồi, đổi giúp mình", s)
    assert swapped["intent"] == "mutate_slot" and swapped["parsed"]["meal"] == "lunch"
    if swapped["engine_result"].get("feasible"):
        new = {m["meal"]: m["food_id"] for m in swapped["meal_card"]["meals"]}
        assert new["lunch"] != lunch["food_id"]
        assert all(new[m["meal"]] == m["food_id"] for m in menu if m["meal"] != "lunch")


def test_swap_to_named_dish_keeps_dislikes_clean():
    s = f"nlp-{uuid.uuid4()}"
    chat("Lên thực đơn hôm nay 90k", s)
    body = chat("Không thích món tối, kiếm món khác", s)
    assert body["intent"] == "mutate_slot" and body["parsed"]["meal"] == "dinner"
    assert not body["session_state"]["profile"].get("dislikes")


def test_yesterday_and_budget_change_are_not_replan_or_swap():
    assert parse("Hôm qua ăn phở gà rồi, hôm nay món gì khác")["nlp"]["intent"] != "replan"
    assert parse("Đổi sang 90k")["nlp"]["intent"] == "recommend"


def test_hungry_is_not_swap_and_budget_change_gives_a_menu():
    assert chat("đói quá")["intent"] != "mutate_slot"
    body = chat("Đổi sang 90k")
    assert body["intent"] == "recommend" and body["session_state"]["profile"]["budget"] == 90000
    body = chat("Hôm qua ăn phở gà rồi, hôm nay món gì khác")
    assert body["intent"] == "recommend"


def test_food_question_is_answered_from_catalog():
    body = chat("Phở gà bao nhiêu calo")
    row = main.engine.df.set_index("food_id").loc["VPF-000278"]
    assert body["intent"] == "other" and f"{row['calories']:.0f} kcal" in body["reply"] and not body["meal_card"]


def test_eaten_food_told_in_chat_is_added_to_diary_meals():
    body = chat("Sáng nay tôi đã ăn cháo trai, tính lại giúp", consumed_meals={"lunch": "VPF-000013"})
    eaten = {m["meal"]: m["food_id"] for m in body["engine_result"].get("meal_plan") or body["engine_result"]["alternative_plan"]
             if m.get("meal_status") == "consumed"}
    assert eaten == {"breakfast": "VPF-000250", "lunch": "VPF-000013"}
