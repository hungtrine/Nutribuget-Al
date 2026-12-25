"""25/12: "Tối ưu lại" thiếu bữa tối, cảnh báo bệnh lý, hỏi calo/giá theo tên món chung."""
import os
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("NB_STATE_DB", str(Path(tempfile.mkdtemp()) / "fix.sqlite3"))
sys.path.insert(0, str(ROOT / "NutriBudget_AI_Backend"))

import health_guard  # noqa: E402
import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)


def talk(messages, **extra):
    sid = f"t-{uuid.uuid4().hex}"
    out = []
    for m in messages:
        r = client.post("/chat", json={"session_id": sid, "message": m, **extra})
        assert r.status_code == 200, r.text
        out.append(r.json())
    return out


def slots(r):
    return {m["meal"] for m in r["meal_card"]["meals"]}


@pytest.mark.parametrize("msg", ["Tối ưu lại thực đơn bữa còn lại", "Tối ưu lại thực đơn", "toi uu lai thuc don bua con lai"])
def test_replan_keeps_dinner(msg):
    r = talk(["Tối ưu thực đơn hôm nay theo ngân sách", msg])[1]
    assert r["intent"] == "replan"
    assert {"breakfast", "lunch", "dinner"} <= slots(r)


def test_replan_keeps_consumed_breakfast_and_dinner():
    r = talk(["Tối ưu lại thực đơn bữa còn lại"], consumed_meals={"breakfast": "VPF-000293"})[0]
    meals = {m["meal"]: m for m in r["meal_card"]["meals"]}
    assert meals["breakfast"]["food_id"] == "VPF-000293" and {"lunch", "dinner"} <= set(meals)


def test_real_dinner_out_is_still_excluded():
    r = talk(["Bữa tối mình ăn ngoài rồi, tối ưu lại các bữa còn lại"])[0]
    assert "dinner" not in slots(r)


@pytest.mark.parametrize("msg,label", [
    ("Mình bị tiểu đường nên ăn gì", "tiểu đường"),
    ("Lên thực đơn 80k cho người cao huyết áp", "huyết áp"),
    ("toi bi gout thi an gi", "gút"),
    ("Mình đang mang thai, gợi ý thực đơn", "thai kỳ"),
    ("Mình bị đau dạ dày, lên thực đơn giúp", "bệnh dạ dày"),
])
def test_health_condition_warns_before_menu(msg, label):
    first, second = talk([msg, "Lên thực đơn hôm nay 80k"])
    assert first["meal_card"] is None and label in first["reply"] and "bác sĩ" in first["reply"]
    assert second["meal_card"] and "chưa được điều chỉnh cho" in second["reply"] and label in second["reply"]


def test_health_condition_also_remembers_allergy():
    first = talk(["Mình bị tiểu đường và dị ứng tôm, nên ăn gì"])[0]
    assert "tôm" in first["session_state"]["profile"]["allergies"]


def test_health_condition_can_be_withdrawn():
    out = talk(["Mình bị tiểu đường", "Mình không bị tiểu đường, lên thực đơn 80k"])
    assert out[1]["meal_card"] and "điều chỉnh cho" not in out[1]["reply"]


@pytest.mark.parametrize("msg", [
    "Lên thực đơn hôm nay 80k", "Thèm canh bầu", "Thèm dạ dày xào", "Mình muốn ăn gan xào", "Thèm lẩu Thái",
    "Đổi bữa tối thận trọng giúp mình", "Mình không bị tiểu đường",
])
def test_normal_sentences_are_not_health_conditions(msg):
    assert health_guard.extract(msg)["found"] == []


@pytest.mark.parametrize("msg", ["Phở bò bao nhiêu calo?", "Phở bò giá bao nhiêu", "pho bo bao nhieu calo"])
def test_generic_dish_question_lists_similar(msg):
    r = talk([msg])[0]
    assert r["meal_card"] is None
    assert "Phở bò sốt vang" in r["reply"] and "483 kcal" in r["reply"] and "49,000đ" in r["reply"]


@pytest.mark.parametrize("msg", ["Bạn bao nhiêu tuổi", "Thời tiết hôm nay thế nào"])
def test_out_of_scope_still_gets_intro(msg):
    assert "mình là NutriBudget AI" in talk([msg])[0]["reply"]


@pytest.mark.parametrize("msgs", [
    ["Mình dị ứng tôm", "món có hải sản"],
    ["Mình dị ứng tôm", "muốn ăn hải sản"],
    ["Tôi dị ứng tôm nhưng muốn ăn có hải sản"],
    ["mình dị ứng tôm muốn ăn hải sản"],
    ["toi di ung tom nhung muon an hai san"],
    ["Mình dị ứng tôm", "Lên thực đơn 7 ngày có hải sản"],
])
def test_seafood_request_with_shrimp_allergy_explains(msgs):
    r = talk(msgs)[-1]
    assert r["meal_card"] is None and not r["multiday_cards"]
    assert "dị ứng tôm" in r["reply"] and "Hải sản / Cá" in r["reply"]
    assert "tôm" in r["session_state"]["profile"]["allergies"]


@pytest.mark.parametrize("msg", ["món có hải sản", "Lên thực đơn 80k có hải sản", "muốn ăn hải sản"])
def test_seafood_request_without_allergy_gets_seafood(msg):
    r = talk([msg])[0]
    assert r["intent"] == "craving" and any("hải sản" in m["food_name"].lower() for m in r["meal_card"]["meals"])


@pytest.mark.parametrize("msg,word", [("món có thịt bò", "bò"), ("món có thịt bò nhé", "bò"), ("món có trứng", "trứng"), ("món có mực", "mực")])
def test_named_ingredient_is_not_ignored(msg, word):
    r = talk([msg], budget=120000)[0]
    assert r["intent"] == "craving" and word in r["parsed"]["food_name"].lower()


@pytest.mark.parametrize("msg", ["món có rau", "món có ít dầu mỡ", "món có giá rẻ", "Lên thực đơn 80k"])
def test_vague_dish_request_still_builds_a_menu(msg):
    assert talk([msg])[0]["intent"] == "recommend"


def test_egg_allergy_still_wins_over_egg_request():
    r = talk(["Mình dị ứng trứng", "món có trứng"])[1]
    assert "dị ứng trứng" in r["reply"]
    assert all("trứng" not in m["food_name"].lower() for m in (r["meal_card"] or {}).get("meals", []))


NOT_ASKING = """Mình ăn hải sản bị ngứa|ăn hải sản là nổi mẩn|Mình ăn đồ biển hay bị đau bụng|Thực đơn bớt hải sản
Lên thực đơn ít hải sản thôi|Mình ngán ăn hải sản rồi|Hạn chế ăn hải sản|Thay món hải sản bằng món thịt|Mình sợ ăn hải sản
Hôm qua mình ăn hải sản rồi|Ăn hải sản có tốt không?|Món hải sản bao nhiêu tiền?|chán món hải sản|thuc don khong hai san
Lên thực đơn không có hải sản|Món này có hải sản không?|Món này có hải sản|Mình không ăn hải sản|minh khong muon an hai san
Mình dị ứng hải sản, lên thực đơn 80k|Gợi ý món cho người dị ứng hải sản|Thực đơn cho người dị ứng với hải sản|bo mon hai san
Lên thực đơn hôm nay 80k|Tìm quán hải sản gần đây|muốn bỏ hải sản|Món hải sản nào gây dị ứng?|thực đơn này có hải sản không
Mình bị dị ứng hải sản muốn ăn thịt|Mình ăn hải sản bị dị ứng|không muốn ăn món có hải sản"""
ASKING = """món có hải sản|Có món hải sản nào không?|có món nào có hải sản không|có hải sản gì không|Tối nay muốn ăn hải sản
thèm đồ biển|Gợi ý món hải sản|mình ít tiền, muốn ăn hải sản|cho mình thực đơn có hải sản|muon an hai san|mon co hai san
tôi có nói dị ứng tôm nhưng muốn ăn có hải sản|mình bị dị ứng tôm muốn ăn hải sản|muốn ăn hải sản bị dị ứng tôm
Món hải sản cho người dị ứng tôm|Lên thực đơn 80k có hải sản|Lên thực đơn 7 ngày có hải sản|cho em món hải sản giá rẻ"""


@pytest.mark.parametrize("msg,expected", [
    (m, want) for text, want in ((NOT_ASKING, False), (ASKING, True)) for line in text.splitlines() for m in line.split("|")
])
def test_who_is_asking_for_seafood(msg, expected):
    import nlu_adapter
    assert nlu_adapter.wants_seafood(msg) is expected


def test_bad_reaction_to_seafood_is_not_a_craving():
    r = talk(["Mình ăn hải sản bị ngứa"])[0]
    assert r["intent"] != "craving" and r["meal_card"] is None


def test_menu_after_conflict_has_no_seafood():
    import nutribudget_engine as engine
    r = talk(["Mình dị ứng tôm, muốn ăn hải sản", "Lên thực đơn hôm nay"])[1]
    for m in r["meal_card"]["meals"]:
        assert "Hải sản" not in engine.df.iloc[engine.food_id_to_index[m["food_id"]]]["allergens"]
