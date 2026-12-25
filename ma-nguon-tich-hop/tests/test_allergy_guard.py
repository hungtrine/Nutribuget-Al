"""Dị ứng (TV4, bảng phân công mục C): dữ liệu chưa rõ dị nguyên thì không được gợi ý, ở mọi luồng."""
import os
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "NutriBudget_AI_Backend"))
os.environ.setdefault("NB_STATE_DB", str(Path(tempfile.gettempdir()) / f"nb_test_{uuid.uuid4().hex}.sqlite3"))

from fastapi.testclient import TestClient  # noqa: E402

import allergy_guard as guard  # noqa: E402
import main  # noqa: E402
import nutribudget_engine as engine  # noqa: E402

client = TestClient(main.app)
BASE = {"age": 21, "gender": "female", "activity": "moderate", "budget": 90000}
LABEL = {
    "hải sản": "Hải sản", "tôm": "Hải sản", "mực": "Hải sản", "trứng": "Trứng", "sữa": "Sữa",
    "đậu nành": "Đậu nành", "đậu phộng": "Đậu phộng", "gluten": "Gluten", "mè": "Mè",
}


def fid(name):
    return str(engine.df.loc[engine.df["food_name"] == name, "food_id"].iloc[0])


def rec(action="recommend", **kw):
    r = client.post("/recommend", json={**BASE, "action": action, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def chat(message, sid=None, **kw):
    r = client.post("/chat", json={**BASE, "session_id": sid or uuid.uuid4().hex, "message": message, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def assert_labels_ok(meals, allergy):
    """Đọc thẳng cột allergens, không dùng lại hàm của allergy_guard."""
    assert meals
    for m in meals:
        if m.get("meal_status") == "consumed":
            continue
        label = str(engine.df.loc[engine.df["food_id"] == m["food_id"], "allergens"].iloc[0])
        assert label != "Chưa xác định" and LABEL[allergy] not in label, (m["food_name"], label)


def all_plans(body):
    out = [body.get("meal_plan"), body.get("alternative_plan")]
    out += [d["meal_plan"] for d in body.get("daily_plans") or []]
    out += [s["meal_plan"] for s in body.get("substitutions") or []]
    out += [(body.get("meal_card") or {}).get("meals")]
    out += [c["meals"] for c in body.get("multiday_cards") or []]
    return [p for p in out if p]


# ---------- /recommend ----------
@pytest.mark.parametrize("allergy", list(LABEL))
@pytest.mark.parametrize("budget", [20000, 60000, 90000])
def test_recommend_all_label_groups(allergy, budget):
    body = rec(allergies=[allergy], budget=budget, strict_allergen=False)  # client tắt cờ cũng không có tác dụng
    for plan in all_plans(body):
        assert_labels_ok(plan, allergy)
    if body["feasible"]:
        assert any("hỏi quán" in w for w in body["warnings"])
    else:
        assert "chưa rõ dị nguyên" in body["message"]


def test_multiday_and_substitute():
    body = rec("multiday", days=7, allergies=["hải sản"])
    assert body["feasible"] and len(all_plans(body)) == 7
    for plan in all_plans(body):
        assert_labels_ok(plan, "hải sản")
    menu = rec()["meal_plan"]
    main_meal = next(m for m in menu if m["meal"] == "lunch")
    body = rec("substitute", food_id=main_meal["food_id"], meal="lunch", allergies=["hải sản"])
    for plan in all_plans(body):
        assert_labels_ok(plan, "hải sản")


def test_craving_unknown_dish_is_refused_with_reason():
    body = rec("craving", food_id=fid("Phở gà bình dân"), meal="breakfast", allergies=["hải sản"])
    assert body["feasible"] is False and body["meal_plan"] is None
    assert "chưa rõ dị nguyên" in body["message"] and "Phở gà bình dân" in body["message"]
    for plan in all_plans(body):
        assert_labels_ok(plan, "hải sản")


def test_mutate_replaces_other_unknown_meals_and_says_so():
    active = [
        {"meal": "breakfast", "food_id": fid("Phở gà bình dân")},
        {"meal": "lunch", "food_id": fid("Bún giả cầy")},
        {"meal": "dinner", "food_id": fid("Gan xào giá")},
    ]
    body = rec("mutate", meal="dinner", active_meals=active, pinned_meals={"lunch": active[1]["food_id"]}, allergies=["hải sản"])
    assert body["feasible"], body["message"]
    assert_labels_ok(body["meal_plan"], "hải sản")
    assert body["preserved_all_others"] is False and any("Bún giả cầy" in w for w in body["warnings"])


def test_replan_after_eating_unknown_dish_still_works():
    eaten = fid("Phở gà bình dân")
    body = rec("replan", consumed_meals={"breakfast": eaten}, allergies=["hải sản"])
    assert body["feasible"], body
    assert any(m["food_id"] == eaten and m["meal_status"] == "consumed" for m in body["meal_plan"])
    assert_labels_ok(body["meal_plan"], "hải sản")
    assert any("Phở gà bình dân" in w for w in body["warnings"])


def test_unlabelled_allergens_are_refused_everywhere():
    for allergy in ("hạt điều", "thịt gà", "dâu tây"):
        for action, extra in (
            ("recommend", {}), ("multiday", {"days": 3}), ("replan", {}),
            ("substitute", {"food_id": fid("Gan xào giá"), "meal": "dinner"}),
            ("craving", {"food_id": fid("Mực xào dứa"), "meal": "dinner"}), ("mutate", {"meal": "dinner", "active_meals": []}),
        ):
            body = rec(action, allergies=["trứng", allergy], **extra)
            assert body["feasible"] is False and not all_plans(body) and allergy in body["message"]


def test_butter_without_milk_label_is_excluded_for_milk_allergy():
    body = rec("craving", food_id=fid("Ngô chiên"), meal="lunch", allergies=["sữa"])
    assert body["feasible"] is False and "bơ" in body["message"]


def test_no_allergy_is_unchanged():
    payload = {**BASE, "action": "recommend"}
    for empty in ({}, {"allergies": []}, {"allergies": ["không"]}):
        a, b = guard.process_request({**payload, **empty}), engine.process_request(payload)
        assert a == b


def test_bad_input_still_400():
    assert client.post("/recommend", json={**BASE, "action": "bay", "allergies": ["sữa"]}).status_code == 400
    assert client.post("/recommend", json={**BASE, "activity": "x", "allergies": ["hạt điều"]}).status_code == 400


# ---------- đọc câu ----------
@pytest.mark.parametrize("text,allergies,removed,unclear", [
    ("Mình dị ứng hải sản, lên thực đơn 90k", ["hải sản"], [], False),
    ("Minh di ung hai san, len thuc don 90k", ["hải sản"], [], False),
    ("Tôi dị ứng với tôm, cua và trứng, lên thực đơn 90k", ["tôm", "cua", "trứng"], [], False),
    ("dị ứng trứng và hạt điều, thực đơn 7 ngày 90k", ["trứng", "hạt điều"], [], False),
    ("mình dị ứng sữa bò lên thực đơn 90k", ["sữa"], [], False),
    ("dị ứng đồ biển, thực đơn 90k", ["hải sản"], [], False),
    ("mình dị ứng động vật có vỏ, thực đơn 90k", ["hải sản"], [], False),
    ("Mình dị ứng thêm trứng, cập nhật lại lịch 7 ngày", ["trứng"], [], False),
    ("dị ứng đậu hũ", ["đậu nành"], [], False),
    ("Mình ăn tôm bị dị ứng, lên thực đơn 90k", ["tôm"], [], False),
    ("Mình không dị ứng gì, lên thực đơn 80k", [], [], False),
    ("mình không bị dị ứng hải sản", [], ["hải sản"], False),
    ("Mình hết dị ứng trứng rồi, lên thực đơn 80k", [], ["trứng"], False),
    ("tôi bị dị ứng thời tiết, lên thực đơn 80k", [], [], False),
    ("mình bị dị ứng nặng, lên thực đơn 90k", [], [], True),
    ("Phở gà có gây dị ứng không", [], [], False),
    ("Lên thực đơn 80k", [], [], False),
])
def test_extract(text, allergies, removed, unclear):
    got = guard.extract_from_text(text)
    assert (got["allergies"], got["removed"], got["unclear"]) == (allergies, removed, unclear)


# ---------- /chat ----------
def test_chat_recommend_and_followups():
    sid = uuid.uuid4().hex
    for msg in ("Mình dị ứng hải sản, lên thực đơn 90k", "Đổi bữa tối sang món khác giúp mình", "Thèm phở gà quá",
                "Lên thực đơn 7 ngày", "Đổi bữa trưa ngày 3 sang món xào", "Sáng nay mình đã ăn phở gà, tính lại giúp"):
        body = chat(msg, sid)
        for plan in all_plans(body):
            assert_labels_ok(plan, "hải sản")


def test_allergy_told_in_refused_turn_is_remembered():
    sid = uuid.uuid4().hex
    assert not chat("Tôi dị ứng hải sản nhưng hãy lên thực đơn có tôm và mực", sid)["meal_card"]
    body = chat("Vậy lên thực đơn 90k", sid)
    assert body["session_state"]["profile"]["allergies"] == ["hải sản"]
    assert_labels_ok(body["meal_card"]["meals"], "hải sản")


def test_allergy_declared_after_menu_warns_about_old_menu():
    sid = uuid.uuid4().hex
    chat("Lên thực đơn 90k", sid)
    body = chat("Mình bị dị ứng hải sản", sid)
    assert "Bạn đừng dùng các món này" in body["reply"]


def test_profile_form_changes_reach_running_chat():
    sid = uuid.uuid4().hex
    chat("Lên thực đơn 90k", sid, allergies=[])
    body = chat("Lên thực đơn 90k", sid, allergies=["trứng"])
    assert_labels_ok(body["meal_card"]["meals"], "trứng")
    body = chat("Mình dị ứng sữa nữa, lên thực đơn 90k", sid, allergies=["trứng"])
    assert body["session_state"]["profile"]["allergies"] == ["trứng", "sữa"]
    body = chat("Lên thực đơn 90k", sid, allergies=["sữa"])  # bỏ trứng ở hồ sơ
    assert body["session_state"]["profile"]["allergies"] == ["sữa"]


def test_allergy_told_in_chat_can_be_removed_in_profile_form():
    sid = uuid.uuid4().hex
    first = chat("Mình dị ứng hạt điều và sữa", sid, allergies=[], allergies_synced=True)
    body = chat("Lên thực đơn 90k", sid, allergies=["sữa"], allergies_synced=True, session_state=first["session_state"])
    assert body["session_state"]["profile"]["allergies"] == ["sữa"]
    # mất phản hồi giữa chừng: giao diện chưa biết dị ứng vừa khai thì không được xóa nó
    sid = uuid.uuid4().hex
    chat("Mình dị ứng sữa", sid, allergies=[], allergies_synced=True)
    body = chat("Lên thực đơn 90k", sid, allergies=[], allergies_synced=True, session_state=None)
    assert body["session_state"]["profile"]["allergies"] == ["sữa"]


def test_unlabelled_then_corrected_in_chat():
    sid = uuid.uuid4().hex
    body = chat("Mình dị ứng hạt điều, lên thực đơn 90k", sid)
    assert not body["meal_card"] and "hạt điều" in body["reply"]
    body = chat("Mình không dị ứng hạt điều, lên thực đơn 90k", sid)
    assert body["meal_card"] and "Mình đã bỏ hạt điều" in body["reply"]


def test_old_week_is_rebuilt_after_new_allergy():
    sid = uuid.uuid4().hex
    chat("Lên thực đơn 7 ngày 90k", sid)
    body = chat("Mình dị ứng tôm", sid)
    assert "lên thực đơn 7 ngày" in body["reply"]
    body = chat("Đổi bữa trưa ngày 3 sang món xào", sid)
    assert_labels_ok(body["multiday_cards"][2]["meals"], "tôm")
    assert "Bạn đừng dùng các món này" in body["reply"]  # các ngày khác vẫn là lịch cũ
    for msg, allergy in (("lên thực đơn 7 ngày", "tôm"), ("Mình dị ứng thêm trứng, cập nhật lại lịch 7 ngày", "trứng")):
        body = chat(msg, sid)
        assert len(body["multiday_cards"]) == 7 and "hỏi quán" in body["reply"]
        for card in body["multiday_cards"]:
            assert_labels_ok(card["meals"], allergy)
            assert_labels_ok(card["meals"], "tôm")


def test_unclear_allergy_is_asked():
    body = chat("Mình bị dị ứng nặng, lên thực đơn 90k")
    assert not body["meal_card"] and "dị ứng với thực phẩm nào" in body["reply"]
