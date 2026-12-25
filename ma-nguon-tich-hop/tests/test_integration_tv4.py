"""
NutriBudget AI - Test tích hợp phần TV4 (API/UI/session) theo Interface Contract V1.0.

Chạy:
    pytest tests/test_integration_tv4.py -v

Các test đánh dấu xfail(strict=True) là lỗi ĐÃ BIẾT thuộc phần của thành viên khác
(engine TV1, NLP TV3). Khi lỗi được sửa, pytest sẽ báo XPASS -> bỏ dấu xfail đi.
"""
import os
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "NutriBudget_AI_Backend"
sys.path.insert(0, str(BACKEND_DIR))

# Session DB tạm, không đụng file thật
os.environ.setdefault("NB_STATE_DB", str(Path(tempfile.gettempdir()) / f"nb_test_{uuid.uuid4().hex}.sqlite3"))

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

client = TestClient(main.app)

PROFILE = {"age": 21, "gender": "female", "activity": "moderate"}


def sid() -> str:
    return f"test-{uuid.uuid4().hex}"


def plan_ok(body: dict) -> bool:
    """Tiêu chí 'đạt' giống frontend: feasible + validation all_pass + không vượt ngân sách."""
    summary = body.get("summary") or {}
    validation = summary.get("validation") or {}
    return (
        body.get("feasible") is True
        and validation.get("all_pass") is not False
        and float(summary.get("total_cost", 0)) <= float(summary.get("budget", 0))
    )


def first_food(meal: str) -> str:
    foods = client.get("/foods").json()
    for f in foods:
        if meal in str(f.get("meal_type", "")).split("|"):
            return f["food_id"]
    raise AssertionError(f"Không có món cho bữa {meal}")


# ---------- Smoke ----------
def test_smoke_health_foods_docs():
    h = client.get("/health")
    assert h.status_code == 200 and h.json()["status"] == "ready"
    foods = client.get("/foods").json()
    assert len(foods) == 177
    ids = [f["food_id"] for f in foods]
    assert len(ids) == len(set(ids))
    assert client.get("/docs").status_code == 200


def test_frontend_served_same_origin():
    r = client.get("/app/")
    assert r.status_code == 200 and "NutriBudget" in r.text
    assert client.get("/app/js/api.js").status_code == 200


# ---------- 4 luồng lõi qua /recommend ----------
def test_flow_recommend():
    r = client.post("/recommend", json={**PROFILE, "action": "recommend", "budget": 80000})
    assert r.status_code == 200
    body = r.json()
    assert plan_ok(body)
    if "candidate_validation" in body:  # engine V3.3
        assert body["candidate_validation"]["verified"] is True
    assert body["commit_guard"]["verified"] is True and body["commit_guard"]["checked_items"] > 0
    assert body["summary"]["total_cost"] == body["commit_guard"]["recomputed_cost"]


def test_flow_craving():
    fid = first_food("lunch")
    r = client.post("/recommend", json={**PROFILE, "action": "craving", "food_id": fid, "meal": "lunch", "budget": 90000})
    assert r.status_code == 200
    body = r.json()
    if body["feasible"]:
        assert fid in [m["food_id"] for m in body["meal_plan"]]
    else:
        assert body.get("alternative_plan") is not None or body.get("message")


def test_flow_substitute():
    base = client.post("/recommend", json={**PROFILE, "action": "recommend", "budget": 80000}).json()
    item = base["meal_plan"][0]
    r = client.post("/recommend", json={**PROFILE, "action": "substitute", "food_id": item["food_id"], "meal": item["meal"], "budget": 80000})
    assert r.status_code == 200
    body = r.json()
    assert len(body["substitutions"]) <= 3
    for sub in body["substitutions"]:
        assert sub["food_id"] != item["food_id"]
        assert sub["total_daily_cost"] <= 80000


def test_flow_replan_keeps_consumed():
    fid = first_food("breakfast")
    r = client.post("/recommend", json={**PROFILE, "action": "replan", "consumed_meals": {"breakfast": fid}, "budget": 80000})
    assert r.status_code == 200
    body = r.json()
    plan = body.get("meal_plan") or body.get("alternative_plan") or []
    consumed = [m for m in plan if m.get("meal_status") == "consumed"]
    assert consumed and consumed[0]["food_id"] == fid


# ---------- 4 luồng qua /chat ----------
@pytest.mark.parametrize(
    "message",
    ["Lên thực đơn hôm nay 70k", "Hôm nay tôi thèm cơm gà", "Đổi món bữa tối giúp mình", "Tôi vừa ăn bánh mì, tối ưu lại"],
)
def test_chat_flows_return_contract_fields(message):
    s = sid()
    client.post("/chat", json={**PROFILE, "session_id": s, "message": "Lên thực đơn hôm nay 70k", "budget": 70000})
    r = client.post("/chat", json={**PROFILE, "session_id": s, "message": message, "budget": 70000})
    assert r.status_code == 200
    body = r.json()
    for key in ("reply", "meal_card", "multiday_cards", "engine_result", "session_state", "session_revision",
                "intent", "router_branch", "parsed", "latency_ms", "commit_guard"):
        assert key in body, key
    assert isinstance(body["reply"], str) and body["reply"]
    assert body["session_id"] == s


# ---------- Lỗi 400 / 422 / 404 ----------
@pytest.mark.parametrize(
    "path,payload",
    [
        ("/chat", {"message": ""}),
        ("/chat", {"message": "hi", "budget": -5}),
        ("/chat", {"message": "hi", "age": 5}),
        ("/recommend", {"action": "recommend", "budget": 0}),
        ("/recommend", {"action": "recommend", "budget": "abc"}),
        ("/nlu/parse", {}),
    ],
)
def test_validation_errors_422(path, payload):
    r = client.post(path, json=payload)
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], list)  # frontend formatApiError đọc dạng mảng


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "abc"},
        {"action": "craving"},  # thiếu food_id
        {"action": "substitute", "food_id": "KHONG-TON-TAI", "meal": "lunch"},
    ],
)
def test_business_errors_400(payload):
    r = client.post("/recommend", json={**PROFILE, **payload})
    assert r.status_code == 400
    assert isinstance(r.json()["detail"], str)


def test_session_not_found_404():
    assert client.get(f"/session/{sid()}").status_code == 404


# ---------- Session riêng ----------
def test_sessions_are_isolated():
    a, b = sid(), sid()
    client.post("/chat", json={**PROFILE, "session_id": a, "message": "Lên thực đơn hôm nay 70k", "budget": 70000})
    client.post("/chat", json={**PROFILE, "session_id": b, "message": "Lên thực đơn hôm nay 120k", "budget": 120000})
    sa = client.get(f"/session/{a}").json()["session_state"]
    sb = client.get(f"/session/{b}").json()["session_state"]
    assert sa["profile"]["budget"] == 70000
    assert sb["profile"]["budget"] == 120000


def test_session_reset():
    s = sid()
    client.post("/chat", json={**PROFILE, "session_id": s, "message": "Lên thực đơn hôm nay 70k"})
    assert client.get(f"/session/{s}").status_code == 200
    r = client.post("/session/reset", json={"session_id": s})
    assert r.status_code == 200 and r.json()["status"] == "reset"
    assert client.get(f"/session/{s}").status_code == 404


@pytest.mark.parametrize("shared", [{}, {"session_id": None}, {"session_id": ""}, {"session_id": "  "}, {"session_id": "default_session"}])
def test_missing_session_id_gets_private_session(shared):
    """Hai người cùng gọi API không kèm mã phiên thì không được thấy dữ liệu của nhau."""
    a = client.post("/chat", json={"message": "Mình bị dị ứng tôm, lên thực đơn 70k", **shared}).json()
    b = client.post("/chat", json={"message": "Lên thực đơn hôm nay", **shared}).json()
    assert a["session_id"] != b["session_id"]
    assert "default_session" not in (a["session_id"], b["session_id"])
    assert a["session_state"]["profile"]["allergies"] and a["session_state"]["profile"]["budget"] == 70000
    assert not b["session_state"]["profile"]["allergies"] and b["session_state"]["profile"]["budget"] == 80000
    assert client.get("/session/default_session").status_code == 404


def test_returned_session_id_continues_the_chat():
    first = client.post("/chat", json={"message": "Mình bị dị ứng tôm, lên thực đơn 70k"}).json()
    again = client.post("/chat", json={"session_id": first["session_id"], "message": "Ngân sách của mình bao nhiêu?"}).json()
    assert again["session_id"] == first["session_id"]
    assert again["session_state"]["turn_count"] == 2 and again["session_state"]["profile"]["budget"] == 70000


@pytest.mark.parametrize("payload", [{}, {"session_id": ""}, {"session_id": " "}, {"session_id": "default_session"}])
def test_reset_requires_own_session_id(payload):
    r = client.post("/session/reset", json=payload)
    assert r.status_code == 422 and isinstance(r.json()["detail"], list)


def test_frontend_never_sends_default_session():
    src = (ROOT_DIR / "nutribudget-chatbot" / "js" / "api.js").read_text(encoding="utf-8")
    app_src = (ROOT_DIR / "nutribudget-chatbot" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'sessionId || "default_session"' not in src
    assert "::${sess?.id" not in app_src
    assert "randomUUID" in app_src


def test_frontend_feasible_not_hardcoded():
    src = (ROOT_DIR / "nutribudget-chatbot" / "js" / "api.js").read_text(encoding="utf-8")
    assert "feasible: true," not in src


def test_offline_demo_disabled_by_default():
    cfg = (ROOT_DIR / "nutribudget-chatbot" / "js" / "config.js").read_text(encoding="utf-8")
    assert "ALLOW_OFFLINE_DEMO: false" in cfg


# ---------- Ngân sách thấp / vô nghiệm ----------
def test_solver_is_highs():
    """Nhóm chốt SciPy-HiGHS (21/12). Nếu máy còn cài pulp, engine sẽ tự chuyển sang CBC -> test này báo lỗi."""
    assert client.get("/health").json()["solver_backend"] == "SciPy-HiGHS"


def test_health_reports_engine_version_consistently():
    h = client.get("/health").json()
    assert client.get("/openapi.json").json()["info"]["version"] == h["engine_version"]


def test_low_budget_is_infeasible_not_fake_plan():
    r = client.post("/recommend", json={**PROFILE, "action": "recommend", "budget": 20000})
    assert r.status_code == 200
    body = r.json()
    assert body["feasible"] is False
    assert body["meal_plan"] is None
    assert body.get("alternative_plan")
    assert body["alternative_summary"]["total_cost"] > 20000  # phải hiển thị là phương án tham khảo


def test_low_budget_chat_card_marked_not_passing():
    r = client.post("/chat", json={**PROFILE, "session_id": sid(), "message": "Lên thực đơn hôm nay 20k", "budget": 20000})
    body = r.json()
    card = body["meal_card"]
    if card:  # backend có trả thẻ tham khảo -> UI phải biết là chưa đạt
        assert body["engine_result"]["feasible"] is False
        assert card["tech_details"]["validation"]["all_pass"] is False


# ---------- Lỗi đã biết của phần khác (giữ để theo dõi) ----------
def test_mutate_tier3_over_budget_is_blocked():
    """Đã sửa ở engine V3.3: tier 3 vượt ngân sách không còn được báo feasible."""
    base = client.post("/recommend", json={**PROFILE, "action": "recommend", "budget": 80000}).json()
    active = [{"meal": m["meal"], "food_id": m["food_id"], "quantity": m["quantity"]} for m in base["meal_plan"]]
    body = client.post("/recommend", json={**PROFILE, "action": "mutate", "meal": "dinner", "active_meals": active, "budget": 45000}).json()
    assert not (body.get("feasible") is True and body.get("mutation_tier") == 3 and not plan_ok(body))


def test_known_recommend_unsafe_calorie_target():
    r = client.post("/recommend", json={**PROFILE, "action": "recommend", "calories_target": 800})
    assert r.status_code == 400 or r.json().get("feasible") is False


def test_nlu_no_default_dinner():
    r = client.post("/nlu/parse", json={"message": "Tối ưu thực đơn với 80000 đồng"})
    assert r.json().get("meal") in (None, "")
