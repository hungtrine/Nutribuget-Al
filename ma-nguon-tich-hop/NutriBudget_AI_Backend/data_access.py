"""
NutriBudget AI - Data Access Layer (DAL) — Version 4.0 (TV2: Data Engineering)
Cung cấp tầng truy xuất dữ liệu dùng chung từ SQLite V4 (NutriBudget_V4.db)
với cơ chế fallback tự động về food_master_v3.csv theo Interface Contract V1.0.

Các hàm chính:
  - load_food_catalog()           -> DataFrame 30 cột tương thích 100% với nutribudget_engine.py
  - get_data_source_info()        -> Báo nguồn dữ liệu đang phục vụ (V4-SQLite / V3-CSV-Fallback)
  - get_all_foods()               -> Danh sách toàn bộ món ăn (list[dict])
  - get_food_by_id(food_id)       -> Chi tiết 1 món theo food_id
  - search_food(keyword)          -> Tìm món theo tên có dấu / không dấu / alias
  - get_food_nutrition(food_id)   -> Thông tin dinh dưỡng 1 khẩu phần của món
  - get_food_price(food_id)       -> Thông tin giá ước tính 1 khẩu phần của món
  - get_food_by_meal_type(meal)   -> Lọc món theo khung bữa (breakfast/lunch/dinner/snack hoặc tiếng Việt)
  - get_user_profile(user_id)     -> Đọc hồ sơ cá nhân theo user_id
  - get_user_preferences(user_id) -> Đọc sở thích cá nhân theo user_id
  - get_user_feedback(user_id)    -> Đọc lịch sử phản hồi (like/dislike/skip/eaten) theo user_id
"""

from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent

DEFAULT_DB_CANDIDATES = [
    BASE_DIR / "database" / "NutriBudget_V4.db",
    BASE_DIR.parent / "database" / "NutriBudget_V4.db",
    BASE_DIR / "NutriBudget_V4.db",
]

DEFAULT_CSV_CANDIDATES = [
    BASE_DIR / "food_master_v3.csv",
    BASE_DIR / "NutriBudget_AI_Backend" / "food_master_v3.csv",
    BASE_DIR.parent / "NutriBudget_AI_Backend" / "food_master_v3.csv",
]

CATALOG_COLUMNS_V3 = [
    "food_id", "food_name", "serving_size_g", "calories", "protein", "carbs", "fat",
    "price", "category", "ingredients", "cooking_method", "taste_tags", "meal_type",
    "nutrition_source", "price_source", "price_date", "fiber", "sodium", "free_sugar",
    "allergens", "spicy_level", "max_servings", "calcium_mg", "iron_mg", "zinc_mg",
    "potassium_mg", "magnesium_mg", "cholesterol_mg", "vitamin_a_mcg", "vitamin_c_mg",
]

MEAL_TYPE_MAP = {
    "breakfast": "breakfast", "sang": "breakfast", "bua sang": "breakfast",
    "lunch": "lunch", "trua": "lunch", "bua trua": "lunch",
    "dinner": "dinner", "toi": "dinner", "bua toi": "dinner",
    "snack": "snack", "phu": "snack", "bua phu": "snack",
}


def normalize_vi(text: Any) -> str:
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return ""
    s = unicodedata.normalize("NFD", str(text).lower())
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.replace("đ", "d")
    return re.sub(r"\s+", " ", s).strip()


def resolve_db_path(db_path: Optional[str | Path] = None) -> Optional[Path]:
    if db_path:
        p = Path(db_path)
        return p if p.is_file() else None
    env_p = os.getenv("NB_FOOD_DB", "").strip()
    if env_p and Path(env_p).is_file():
        return Path(env_p)
    for cand in DEFAULT_DB_CANDIDATES:
        if cand.is_file():
            return cand
    return None


def resolve_csv_path(csv_path: Optional[str | Path] = None) -> Optional[Path]:
    if csv_path:
        p = Path(csv_path)
        return p if p.is_file() else None
    env_p = os.getenv("NB_FOOD_CSV", "").strip()
    if env_p and Path(env_p).is_file():
        return Path(env_p)
    for cand in DEFAULT_CSV_CANDIDATES:
        if cand.is_file():
            return cand
    return None


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _rows_to_dicts(rows: List[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [dict(r) for r in rows]


def _pipe_to_delim(val: Any, delim: str, default: str = "") -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)) or str(val).strip() == "":
        return default
    parts = [p.strip() for p in str(val).split("|") if p.strip()]
    return delim.join(parts) if parts else default


def get_data_source_info(
    db_path: Optional[str | Path] = None,
    fallback_csv: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Báo rõ nguồn dữ liệu hiện đang sẵn sàng phục vụ (V4-SQLite hay V3-CSV-Fallback)."""
    db = resolve_db_path(db_path)
    if db is not None:
        return {"version": "V4-SQLite", "path": str(db), "fallback_used": False}
    csv = resolve_csv_path(fallback_csv)
    if csv is not None:
        return {"version": "V3-CSV-Fallback", "path": str(csv), "fallback_used": True}
    return {"version": "Unavailable", "path": None, "fallback_used": False}


def load_food_catalog(
    db_path: Optional[str | Path] = None,
    fallback_csv: Optional[str | Path] = None,
) -> pd.DataFrame:
    """
    Adapter chuẩn theo Interface Contract V1.0:
    Trả về DataFrame 30 cột tương thích 100% với food_master_v3.csv cho nutribudget_engine.py.
    Ưu tiên đọc từ SQLite V4 (NutriBudget_V4.db); tự động fallback về CSV V3 nếu DB chưa sẵn sàng.
    """
    db = resolve_db_path(db_path)
    if db is not None:
        conn = _connect(db)
        try:
            sql = """
            SELECT
                c.food_id,
                c.food_name,
                c.serving_size_g,
                c.calories,
                c.protein,
                c.carbs,
                c.fat,
                c.price,
                c.category_name AS category,
                f.ingredients_names,
                c.cooking_method,
                f.tastes_names,
                f.meal_types_names,
                c.nutrition_source,
                c.price_source,
                c.price_date,
                c.fiber,
                c.sodium,
                c.free_sugar,
                f.allergens_names,
                c.spicy_level,
                c.max_servings,
                c.calcium_mg,
                c.iron_mg,
                c.zinc_mg,
                c.potassium_mg,
                c.magnesium_mg,
                c.cholesterol_mg,
                c.vitamin_a_mcg,
                c.vitamin_c_mg
            FROM vw_food_core AS c
            LEFT JOIN vw_food_features AS f
                ON c.food_id = f.food_id
            ORDER BY c.food_id
            """
            df = pd.read_sql_query(sql, conn)
        finally:
            conn.close()

        # Tái tạo đúng định dạng chuỗi đa trị mà nutribudget_engine.py đang đọc
        df["ingredients"] = df["ingredients_names"].apply(lambda x: _pipe_to_delim(x, ", ", ""))
        df["taste_tags"] = df["tastes_names"].apply(lambda x: _pipe_to_delim(x, ", ", ""))
        df["meal_type"] = df["meal_types_names"].apply(lambda x: _pipe_to_delim(x, " / ", ""))
        df["allergens"] = df["allergens_names"].apply(lambda x: _pipe_to_delim(x, ", ", "Chưa xác định"))

        df = df[CATALOG_COLUMNS_V3].reset_index(drop=True)
        return df

    csv = resolve_csv_path(fallback_csv)
    if csv is not None:
        return pd.read_csv(csv, encoding="utf-8-sig")

    raise FileNotFoundError("Không tìm thấy cả NutriBudget_V4.db lẫn food_master_v3.csv.")


def get_all_foods(db_path: Optional[str | Path] = None) -> List[Dict[str, Any]]:
    """Trả về danh sách toàn bộ món ăn (mỗi món 1 dict chuẩn schema)."""
    df = load_food_catalog(db_path=db_path)
    return df.where(pd.notna(df), None).to_dict(orient="records")


def get_food_by_id(food_id: str, db_path: Optional[str | Path] = None) -> Optional[Dict[str, Any]]:
    """Trả về thông tin chi tiết 1 món theo food_id (None nếu không tồn tại)."""
    fid = str(food_id or "").strip()
    if not fid:
        return None
    df = load_food_catalog(db_path=db_path)
    match = df[df["food_id"] == fid]
    if match.empty:
        return None
    return match.where(pd.notna(match), None).iloc[0].to_dict()


def search_food(
    keyword: str,
    limit: int = 20,
    db_path: Optional[str | Path] = None,
) -> List[Dict[str, Any]]:
    """Tìm món theo từ khóa tiếng Việt có dấu / không dấu (khai thác vw_food_search + alias trong V4)."""
    q_norm = normalize_vi(keyword)
    if not q_norm:
        return []

    db = resolve_db_path(db_path)
    if db is not None:
        conn = _connect(db)
        try:
            like_pat = f"%{q_norm}%"
            sql = """
            SELECT DISTINCT
                food_id, food_name, category_name AS category,
                price, calories, protein, carbs, fat,
                serving_size_g, spicy_level, allergen_status,
                search_text, search_type, search_priority
            FROM vw_food_search
            WHERE search_normalized LIKE ?
            ORDER BY
                CASE WHEN search_normalized = ? THEN 0 ELSE 1 END,
                search_priority ASC,
                food_name ASC
            LIMIT ?
            """
            rows = conn.execute(sql, (like_pat, q_norm, int(limit))).fetchall()
            # Deduplicate by food_id preserving best match order
            seen = set()
            out = []
            for r in rows:
                d = dict(r)
                if d["food_id"] not in seen:
                    seen.add(d["food_id"])
                    out.append(d)
            return out
        finally:
            conn.close()

    # Fallback CSV
    df = load_food_catalog(db_path=None)
    mask = df["food_name"].apply(lambda x: q_norm in normalize_vi(x))
    res = df[mask].head(int(limit))
    return res.where(pd.notna(res), None).to_dict(orient="records")


def get_food_nutrition(food_id: str, db_path: Optional[str | Path] = None) -> Optional[Dict[str, Any]]:
    """Trả về thông tin dinh dưỡng 1 khẩu phần của món."""
    fid = str(food_id or "").strip()
    if not fid:
        return None
    db = resolve_db_path(db_path)
    if db is not None:
        conn = _connect(db)
        try:
            row = conn.execute("SELECT * FROM food_nutrition WHERE food_id = ?", (fid,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    item = get_food_by_id(fid, db_path=None)
    if not item:
        return None
    cols = [
        "food_id", "calories", "protein", "carbs", "fat", "fiber", "sodium", "free_sugar",
        "calcium_mg", "iron_mg", "zinc_mg", "potassium_mg", "magnesium_mg",
        "cholesterol_mg", "vitamin_a_mcg", "vitamin_c_mg", "nutrition_source",
    ]
    out = {c: item.get(c) for c in cols}
    out["nutrition_basis"] = "per_serving"
    return out


def get_food_price(food_id: str, db_path: Optional[str | Path] = None) -> Optional[Dict[str, Any]]:
    """Trả về thông tin giá ước tính 1 khẩu phần (VND) của món."""
    fid = str(food_id or "").strip()
    if not fid:
        return None
    db = resolve_db_path(db_path)
    if db is not None:
        conn = _connect(db)
        try:
            row = conn.execute(
                "SELECT * FROM food_prices WHERE food_id = ? ORDER BY price_date DESC LIMIT 1",
                (fid,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    item = get_food_by_id(fid, db_path=None)
    if not item:
        return None
    return {
        "food_id": fid,
        "price": item["price"],
        "currency": "VND",
        "price_basis": "per_serving",
        "price_type": "estimated",
        "price_source": item.get("price_source"),
        "price_date": item.get("price_date"),
    }


def get_food_by_meal_type(meal_type: str, db_path: Optional[str | Path] = None) -> List[Dict[str, Any]]:
    """Lọc danh sách món phù hợp với khung bữa (breakfast/lunch/dinner/snack hoặc Sáng/Trưa/Tối/Bữa phụ)."""
    code = MEAL_TYPE_MAP.get(normalize_vi(meal_type))
    if not code:
        raise ValueError(f"Khung bữa không hợp lệ: {meal_type}")

    db = resolve_db_path(db_path)
    if db is not None:
        conn = _connect(db)
        try:
            sql = """
            SELECT c.*
            FROM vw_food_core AS c
            INNER JOIN food_meal_types AS fmt ON c.food_id = fmt.food_id
            INNER JOIN meal_types AS mt ON fmt.meal_type_id = mt.meal_type_id
            WHERE mt.meal_type_code = ?
            ORDER BY c.food_id
            """
            rows = conn.execute(sql, (code,)).fetchall()
            return _rows_to_dicts(rows)
        finally:
            conn.close()

    df = load_food_catalog(db_path=None)
    vi_map = {"breakfast": "sang", "lunch": "trua", "dinner": "toi", "snack": "phu"}
    kw = vi_map[code]
    res = df[df["meal_type"].apply(lambda x: kw in normalize_vi(x))]
    return res.where(pd.notna(res), None).to_dict(orient="records")


# =============================================================================
# USER DATA ACCESS (Tách biệt theo user_id — không sửa dữ liệu món chung)
# =============================================================================
def get_user_profile(user_id: str, db_path: Optional[str | Path] = None) -> Optional[Dict[str, Any]]:
    """Đọc hồ sơ cá nhân và danh sách dị nguyên của user theo user_id."""
    uid = str(user_id or "").strip()
    if not uid:
        return None
    db = resolve_db_path(db_path)
    if db is None:
        return None
    conn = _connect(db)
    try:
        row = conn.execute("SELECT * FROM vw_user_profile WHERE user_id = ?", (uid,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_preferences(user_id: str, db_path: Optional[str | Path] = None) -> List[Dict[str, Any]]:
    """Đọc danh sách sở thích đã lưu của user theo user_id."""
    uid = str(user_id or "").strip()
    if not uid:
        return []
    db = resolve_db_path(db_path)
    if db is None:
        return []
    conn = _connect(db)
    try:
        rows = conn.execute(
            "SELECT * FROM vw_user_preferences WHERE user_id = ? ORDER BY preference_score DESC",
            (uid,),
        ).fetchall()
        return _rows_to_dicts(rows)
    finally:
        conn.close()


def get_user_feedback(user_id: str, db_path: Optional[str | Path] = None) -> List[Dict[str, Any]]:
    """Đọc lịch sử phản hồi (like/dislike/skip/eaten) của user theo user_id."""
    uid = str(user_id or "").strip()
    if not uid:
        return []
    db = resolve_db_path(db_path)
    if db is None:
        return []
    conn = _connect(db)
    try:
        rows = conn.execute(
            "SELECT * FROM vw_user_feedback WHERE user_id = ? ORDER BY created_at DESC",
            (uid,),
        ).fetchall()
        return _rows_to_dicts(rows)
    finally:
        conn.close()
