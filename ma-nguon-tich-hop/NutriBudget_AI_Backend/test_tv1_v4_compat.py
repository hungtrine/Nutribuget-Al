"""Standalone integration checks for TV1 patch; no real user sessions."""
import os
import tempfile
from pathlib import Path
import numpy as np

def run():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["NB_STATE_DB"] = str(Path(tmp) / "audit.sqlite3")
        import nutribudget_engine as engine
        import main
        from fastapi.testclient import TestClient
        c = TestClient(main.app)
        health = c.get("/health").json()
        assert health["dataset_version"] == "V4-SQLite"
        assert health["dataset_fallback_used"] is False
        reference = engine.food_matrix.copy()
        classes = engine.mlb.classes_.copy()
        ids = list(engine.food_id_to_index)
        engine.initialize_engine(Path(__file__).with_name("food_master_v3.csv"))
        assert list(engine.food_id_to_index) == ids
        assert np.array_equal(engine.food_matrix, reference)
        assert np.array_equal(engine.mlb.classes_, classes)
        print("PASS V3/V4 exact aligned CBF parity:", reference.shape)
        engine.initialize_engine()
        r = c.post("/recommend", json={"budget": 90000})
        assert r.status_code == 200 and r.json()["dataset_version"] == "V4-SQLite"
        assert r.json()["dataset_fallback_used"] is False
        assert r.json()["engine_revision"] == engine.ENGINE_REVISION
        print("PASS API source provenance")
        for action in ("recommend", "craving", "substitute", "replan", "mutate", "multiday"):
            r = c.post("/recommend", json={"budget": 90000, "calories_target": 800, "action": action})
            assert r.status_code == 400, (action, r.status_code)
        print("PASS unsafe-energy guard on all six actions")
        print("TV1 V4 COMPAT: all checks passed")

if __name__ == "__main__":
    run()
