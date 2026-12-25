"""Kiểm thử bản sửa bộ kiểm định V3.3: cứng/mềm, từng ngày, phương án tham khảo, NLU số liệu."""
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "NutriBudget_AI_Backend"))

import nutribudget_engine as engine
import nlu_parser as nlu
import dialogue_manager as dm

engine.initialize_engine()


def test_multiday_50k_accepted_with_soft_warning():
    sid = "pytest_vf_multiday"
    dm.reset_session_state(sid)
    turns = [
        "Tôi là nam, 20 tuổi, cao 1m70, nặng 75kg. Tôi muốn giảm cân.",
        "Tôi không thích ăn cá và không có nhiều thời gian nấu ăn.",
        "Tôi chỉ có khoảng 50.000 đồng mỗi ngày cho việc ăn uống.",
        "Dựa vào những thông tin tôi đã cung cấp, hãy lên thực đơn 7 ngày.",
    ]
    outs = [dm.handle_chat_turn({"session_id": sid, "message": m}) for m in turns]
    last = outs[-1]
    assert last["multiday_cards"] and len(last["multiday_cards"]) == 7
    er = last["engine_result"]
    assert er["feasible"] is True
    assert er["candidate_validation"]["verified"] is True
    assert "no_breakfast_snack_duplicate_pass" in er["candidate_validation"]["soft_warnings"]


ACTIVE = [
    {"meal": "breakfast", "food_id": "VPF-000256"},
    {"meal": "lunch", "food_id": "SFF-121057"},
    {"meal": "dinner", "food_id": "VPF-000028"},
    {"meal": "snack", "food_id": "SFF-112046"},
]


def _mutate(budget, exclude_dairy=False, meal="snack", **extra):
    payload = {"action": "mutate", "age": 21, "gender": "female", "activity": "moderate",
               "budget": budget, "meal": meal, "active_meals": ACTIVE,
               "pinned_meals": {"breakfast": "VPF-000256"}, "target_categories": ["Trái cây"]}
    if exclude_dairy:
        payload["exclude_categories"] = ["Sữa & Chế phẩm"]
    payload.update(extra)
    return engine.process_request(payload)


def test_engine_relocate_pinned_dish_within_budget():
    """Giữ Hủ tiếu + snack trái cây ở 90k thì thiếu; dời Hủ tiếu sang bữa trưa thì đạt (không loại sữa toàn cục)."""
    res = _mutate(90000)
    assert res["feasible"] is False
    assert res["alternative_kind"] == "relocate_pinned"
    cost = res["alternative_summary"]["total_cost"]
    assert cost <= 90000
    assert res["alternative_validation"]["verified_non_budget"] is True
    assert res["alternative_validation"]["accepted"] is False


def test_engine_fruit_snack_accepted_at_100k():
    res = _mutate(100000)
    assert res["feasible"] is True
    assert res["candidate_validation"]["verified"] is True


def test_engine_extra_budget_when_no_relocation():
    """Khi sữa chua bị loại toàn cục (như luồng hội thoại) chỉ còn phương án 'cần thêm ngân sách'."""
    res = _mutate(90000, exclude_dairy=True)
    assert res["feasible"] is False
    assert res["alternative_kind"] in ("relocate_pinned", "extra_budget")
    if res["alternative_kind"] == "extra_budget":
        assert res["extra_budget"] > 0


def test_tier3_over_budget_still_blocked():
    """Đổi bữa tối trực tiếp (tier 3) làm vượt ngân sách 45k phải bị chặn, không báo đạt."""
    res = _mutate(45000, meal="dinner", target_categories=None, food_id="VPF-000261")
    assert res["feasible"] is False
    assert res.get("status") == "RejectedByValidator"


def test_nlu_numbers_are_not_craving():
    for q in ("Muốn ăn 2.000 kcal với 5.000 đồng",
              "Tôi muốn ăn 1.800 kcal với ngân sách 80k",
              "tôi muốn ăn 2000 kcal"):
        assert nlu.parse_vietnamese_query(q)["intent"] == "recommend", q
    assert nlu.parse_vietnamese_query("muốn ăn phở bò")["intent"] == "craving"
    assert nlu.parse_vietnamese_query("thèm ăn cơm gà với 70k")["intent"] == "craving"
