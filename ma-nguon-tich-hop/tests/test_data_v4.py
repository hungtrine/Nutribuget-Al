"""Test nối dữ liệu SQLite V4 (TV2) qua data_access.py và báo lỗi lưu phiên."""
import os
import sys
import tempfile
import uuid
from pathlib import Path

import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parent.parent / "NutriBudget_AI_Backend"
sys.path.insert(0, str(BACKEND_DIR))
os.environ.setdefault("NB_STATE_DB", str(Path(tempfile.mkdtemp()) / "s.sqlite3"))

from fastapi.testclient import TestClient  # noqa: E402

import data_access as dal  # noqa: E402
import main  # noqa: E402
import session_store  # noqa: E402

client = TestClient(main.app)


def test_app_serves_sqlite_v4():
    h = client.get("/health").json()
    assert h["dataset_version"] == "V4-SQLite" and h["dataset_fallback_used"] is False and h["food_records"] == 177


def test_v4_equals_v3_csv_in_all_30_columns():
    v4 = dal.load_food_catalog().set_index("food_id").sort_index()
    v3 = pd.read_csv(BACKEND_DIR / "food_master_v3.csv", encoding="utf-8-sig").set_index("food_id").sort_index()
    assert list(v4.index) == list(v3.index) and set(v4.columns) == set(v3.columns)
    multi = {"ingredients": ",", "taste_tags": ",", "meal_type": "/", "allergens": ","}
    for col in v3.columns:
        if col in multi:
            split = lambda s: {x.strip().lower() for x in str(s).split(multi[col]) if x.strip()}
            assert v4[col].map(split).tolist() == v3[col].map(split).tolist(), col
        elif pd.api.types.is_numeric_dtype(v3[col]):
            assert ((v4[col] - v3[col]).abs().fillna(0) < 1e-9).all() and (v4[col].isna() == v3[col].isna()).all(), col
        else:
            assert v4[col].fillna("").astype(str).tolist() == v3[col].fillna("").astype(str).tolist(), col


def test_missing_db_falls_back_to_csv(tmp_path):
    missing = tmp_path / "khong_co.db"
    assert dal.get_data_source_info(db_path=missing)["fallback_used"] is True
    assert len(dal.load_food_catalog(db_path=missing)) == 177


def test_session_save_failure_is_reported(monkeypatch):
    body = {"session_id": f"s-{uuid.uuid4()}", "message": "Lên thực đơn hôm nay 80k", "budget": 80000}
    assert client.post("/chat", json=body).json()["session_saved"] is True

    def broken(*_a, **_k):
        raise OSError("đĩa đầy")

    monkeypatch.setattr(session_store, "save_session", broken)
    r = client.post("/chat", json=body)
    assert r.status_code == 200 and r.json()["session_saved"] is False and r.json()["reply"]
