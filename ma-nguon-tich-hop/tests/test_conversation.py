"""Hội thoại nhiều lượt: 40 kịch bản của TV3 (dùng để sửa lỗi) và 20 kịch bản TV4 viết thêm sau khi sửa."""
import json
import os
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("NB_STATE_DB", str(Path(tempfile.mkdtemp()) / "conv.sqlite3"))
sys.path[:0] = [str(ROOT / "NutriBudget_AI_Backend"), str(ROOT / "tests" / "conversation")]

import chat_context  # noqa: E402
import main  # noqa: E402
import nutribudget_engine as engine  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from judge import bud, judge_tv3, meals, raw  # noqa: E402

client = TestClient(main.app)
DATA = ROOT / "tests" / "conversation"
TV3 = json.loads((DATA / "scenarios_tv3.json").read_text(encoding="utf-8"))
TV4 = json.loads((DATA / "scenarios_tv4.json").read_text(encoding="utf-8"))
CATEGORY = engine.df.set_index("food_id")["category"].to_dict()


def talk(messages, **extra):
    sid = f"t-{uuid.uuid4().hex}"
    out = []
    for m in messages:
        r = client.post("/chat", json={"session_id": sid, "message": m, **extra})
        assert r.status_code == 200, r.text
        out.append(json.loads(json.dumps(r.json())))
    return out


@pytest.mark.parametrize("sc", TV3, ids=[s["scenario_id"] for s in TV3])
def test_tv3_scenarios(sc):
    sid, state = f"tv3-{uuid.uuid4().hex}", {}
    for i, msg in enumerate(sc["messages"], 1):
        check = dict(next(c for c in sc["checks"] if c["turn"] == i))
        lunch = next((m["food_name"] for m in raw(state) if m["meal"] == "lunch"), "")
        msg = msg.replace("{lunch_food}", lunch)
        if "{" in str(check.get("food_name")):
            check["food_name"] = lunch
        r = client.post("/chat", json={"session_id": sid, "message": msg}).json()
        status, why = judge_tv3(check, state, r, msg, CATEGORY)
        if why == "other meals changed":
            # Không có món nào giữ được mọi bữa khác mà vẫn đủ chất: được chỉnh thêm, nhưng phải nói rõ bữa nào
            before, after = meals(state), meals(r["session_state"])
            moved = [m for m in after if m != check["meal"] and after[m] != before.get(m)]
            assert "chỉnh thêm" in r["reply"] and all(chat_context.MEAL_VI[m] in r["reply"] for m in moved), r["reply"]
        else:
            assert status == "PASS", (msg, why, r["reply"])
        state = json.loads(json.dumps(r["session_state"]))


def _ok(rule, before, r):
    state = r["session_state"]
    b, a = meals(before), meals(state)
    kind, _, val = rule.partition(":")
    if kind in ("menu", "menu_snack"):
        return r["intent"] == "recommend" and len(a) >= 3 and (kind == "menu" or "snack" in a)
    if kind == "keep":
        return a == b and not r["meal_card"] and bud(state) == bud(before)
    if kind == "same_menu":
        return a == b
    if kind == "clarify":
        return r["intent"] == "clarify" and a == b
    if kind == "swap":
        others = any(a.get(m) != b.get(m) for m in engine.ALL_MEALS if m != val)
        return r["intent"] == "mutate_slot" and a.get(val) != b.get(val) and (not others or "chỉnh thêm" in r["reply"])
    if kind == "needs_budget":  # không đổi được trong ngân sách: giữ nguyên và nói rõ thiếu bao nhiêu
        return a == b and "cần thêm" in r["reply"]
    if kind == "eaten":
        return {m["meal"] for m in raw(state) if m.get("meal_status") == "consumed"} == set(val.split(","))
    if kind == "budget":
        s = state["active_menu"]["summary"]
        return bud(state) == int(val) == s["budget"] and s["total_cost"] <= int(val)
    if kind == "no_dislike":
        return not state["profile"]["dislikes"]
    if kind == "multiday":
        return bool(r["multiday_cards"])
    return kind == "any"


@pytest.mark.parametrize("sc", TV4, ids=[s["id"] for s in TV4])
def test_tv4_scenarios(sc):
    before = {}
    for turn, r in zip(sc["turns"], talk([t["message"] for t in sc["turns"]])):
        for rule in turn["expect"]:
            assert _ok(rule, before, r), (turn["message"], rule, r["reply"])
        before = r["session_state"]


def test_dislike_not_invented_from_swap():
    last = talk(["Lên thực đơn 90k", "Món trưa không thích lắm, đổi sang cơm gà nhé"])[-1]
    assert last["session_state"]["profile"]["dislikes"] == []
    last = talk(["Lên thực đơn 90k", "Không thích tôm, đổi bữa trưa giúp mình"])[-1]
    assert last["session_state"]["profile"]["dislikes"] == ["tôm"]


def test_spent_is_not_new_budget():
    last = talk(["Lên thực đơn 90k", "Trưa mình ăn cơm sườn mất 40k rồi, tính lại giúp"])[-1]
    assert last["session_state"]["profile"]["budget"] == 90000
    assert last["meal_card"]["summary"]["total_cost"] <= 81000  # trả hơn giá tham khảo 9k
    last = talk(["Lên thực đơn 90k", "Sáng ăn hết 30k rồi, tính lại"])[-1]
    assert last["engine_result"]["summary"]["budget"] == 60000


def test_consumed_only_counts_today(monkeypatch):
    first = talk(["Lên thực đơn 100k", "Sáng mình ăn xôi gà rồi, tính lại"])[-1]
    state = first["session_state"]
    assert chat_context.consumed_meals(state) == {"breakfast": "VPF-000353"}
    state["consumed_on"] = "2000-01-01"
    assert chat_context.consumed_meals(state) == {}


def test_allergen_question_never_claims_safe():
    for fid, food in list(engine.food_id_to_index.items()):
        text = chat_context._allergen_answer([fid], [("đậu phộng", "peanut")])
        assert "an toàn" not in text and "hỏi quán" in text


def test_allergen_question_does_not_register_allergy():
    last = talk(["Lên thực đơn 100k", "Phở gà 24h có đậu phộng không?"])[-1]
    assert last["session_state"]["profile"]["allergies"] == [] and "chưa xác định dị nguyên" in last["reply"]


def test_swap_with_allergy_stays_filtered():
    out = talk(["Mình dị ứng hải sản, lên thực đơn 100k", "Đổi bữa trưa giúp mình"])
    assert out[0]["meal_card"], out[0]["reply"]
    for r in out:
        for m in (r["meal_card"] or {}).get("meals", []):
            label = engine.df.iloc[engine.food_id_to_index[m["food_id"]]]["allergens"]
            assert label != "Chưa xác định" and "Hải sản" not in label
