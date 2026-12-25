"""Tạo entity_dictionary.json của V2 = từ điển V1 (TV3) + alias SQLite V4 (TV2, data/*.csv) + biến thể chính tả.

Chạy lại khi TV2 cập nhật alias:  python build_dictionary.py
"""
import csv
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
# Cách viết tương đương, áp dụng trên tên không dấu có từ hai từ trở lên
SWAPS = [("my", "mi"), ("lon", "heo"), ("dau phu", "dau hu")]


def norm(text, fold=False):
    text = unicodedata.normalize("NFC", str(text)).lower().strip()
    if fold:
        text = "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn").replace("đ", "d")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def rows(name):
    with open(DATA / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def build():
    d = json.loads((DATA / "entity_dictionary_v1.json").read_text(encoding="utf-8"))
    exact, folded, catalog = d["food_index_exact"], d["food_index_no_accent"], d["food_catalog"]

    def add(index, key, fid):
        if fid not in index.setdefault(key, []):
            index[key].append(fid)

    for r in rows("food_aliases_v4_enriched.csv"):
        if r["food_id"] not in catalog:
            raise ValueError(f"food_id lạ trong alias: {r['food_id']}")
        add(exact, norm(r["alias_name"]), r["food_id"])
        add(folded, norm(r["alias_name"], True), r["food_id"])

    for a, b in SWAPS:
        for x, y in ((a, b), (b, a)):
            for key in list(folded):
                new = re.sub(rf"\b{x}\b", y, key)
                if new != key and " " in new and new not in folded:
                    folded[new] = list(folded[key])

    for r in rows("category_aliases.csv"):
        add(d["category_index"], norm(r["alias_name"], True), r["category_id"])
    d["max_alias_words"] = max(d["max_alias_words"], max(len(k.split()) for k in folded))
    return d


if __name__ == "__main__":
    out = build()
    (HERE / "entity_dictionary.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("exact", len(out["food_index_exact"]), "| không dấu", len(out["food_index_no_accent"]))
