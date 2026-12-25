"""
NutriBudget AI - FastAPI Backend (V3.2 Final)
Tích hợp:
- Adaptive MILP (engine V3.3 Candidate, solver chốt: SciPy-HiGHS; requirements không cài pulp)
- Kiến trúc hội thoại lai 5 tầng (Safety Guardrail -> Session Memory -> 5-Branch Router -> Meal Card)
- Kỹ thuật Backend trích lọc từ P0: SQLite Session Persistence, Pydantic v2 Contracts, Independent Commit Guard
"""

import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

import data_access as dal
import nutribudget_engine as engine
import allergy_guard
import nlu_adapter
import dialogue_manager as dm
import session_store
import commit_guard
from schemas_api import RecommendRequest, NLUParseRequest, ChatRequest, SessionResetRequest

app = FastAPI(
    title="NutriBudget AI API",
    version=engine.ENGINE_VERSION,
    description="Stateful Vietnamese Dialogue + Adaptive MILP Diet Optimization API (Dataset V3 + SQLite + Commit Guard)",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

init_info = engine.initialize_engine()
data_source = init_info
session_store.init_db()

_base_dir = Path(__file__).resolve().parent
for _candidate in (
    _base_dir / "frontend",
    _base_dir / "nutribudget-chatbot",
    _base_dir.parent / "nutribudget-chatbot",
):
    if _candidate.is_dir() and (_candidate / "index.html").is_file():
        app.mount("/app", StaticFiles(directory=str(_candidate), html=True), name="frontend")
        break


@app.get("/")
def home():
    return {
        "system": "NutriBudget AI",
        "version": engine.ENGINE_VERSION,
        "status": "running",
        "solver_backend": engine.get_active_solver_name(),
        "sqlite_persistence": True,
        "pydantic_contracts": True,
        "commit_guard_enabled": True,
        "docs": "/docs",
        "web_app": "/app",
        "endpoints": [
            "GET /health",
            "GET /foods",
            "POST /recommend",
            "POST /nlu/parse",
            "POST /chat",
            "GET /session/{session_id}",
            "POST /session/reset",
        ],
    }


@app.get("/health")
def health():
    return {
        "status": "ready",
        "food_records": len(engine.df),
        "encoded_features": int(engine.food_matrix.shape[1]),
        "dataset_version": data_source["dataset_version"],
        "dataset_fallback_used": data_source["dataset_fallback_used"],
        "engine_version": engine.ENGINE_VERSION,
        "solver_backend": engine.get_active_solver_name(),
        "nlu_enabled": True,
        "nlp_engine": nlu_adapter.get_status(),
        "engine_revision": engine.ENGINE_REVISION,
        "feature_encoding": engine.FEATURE_ENCODING,
        "stateful_dialogue": True,
        "multiday_enabled": True,
        "sqlite_persistence": True,
        "pydantic_contracts": True,
        "commit_guard_enabled": True,
    }


@app.get("/foods")
def get_foods():
    columns = [
        "food_id", "food_name", "serving_size_g", "price", "calories", "protein",
        "carbs", "fat", "category", "meal_type", "ingredients", "taste_tags",
        "allergens", "spicy_level",
    ]
    available_cols = [c for c in columns if c in engine.df.columns]
    return engine.to_json_compatible(engine.df[available_cols])


@app.post("/recommend")
def recommend(payload: RecommendRequest):
    t0 = time.perf_counter()
    try:
        res = allergy_guard.process_request(payload.model_dump(exclude_none=True))
        res["latency_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        return commit_guard.attach_commit_guard(res, engine)
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.post("/nlu/parse")
def parse_nlu(payload: NLUParseRequest):
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Trường 'message' không được để trống.")
    return nlu_adapter.parse(message, df_foods=engine.df, use_gemini=payload.use_gemini)


@app.post("/chat")
def chat(payload: ChatRequest):
    try:
        return dm.handle_chat_turn(payload.model_dump(exclude_none=True))
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.get("/session/{session_id}")
def get_session(session_id: str):
    state = session_store.load_session(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên hội thoại trong SQLite.")
    return {
        "session_id": session_id,
        "revision": state.get("_revision", 1),
        "updated_at": state.get("_updated_at"),
        "session_state": state,
    }


@app.post("/session/reset")
def reset_session(payload: SessionResetRequest):
    dm.reset_session_state(payload.session_id)
    return {"status": "reset", "session_id": payload.session_id}
