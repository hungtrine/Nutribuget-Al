"""
Allergy Guard (TV4): chặn gợi ý món khi người dùng khai dị ứng mà dữ liệu chưa đủ cơ sở.

Bảng phân công TV4, mục C: "Khi người dùng khai dị ứng mà dữ liệu chưa xác minh, không khẳng định thực đơn
an toàn; từ chối gợi ý phù hợp dị ứng nếu chưa có cơ sở."

/recommend và /chat đều gọi engine qua process_request() ở đây, không gọi thẳng engine.process_request():
- Có khai dị ứng: luôn bật cờ strict_allergen có sẵn của engine (loại món nhãn "Chưa xác định").
- Dị ứng nằm ngoài 7 nhóm nhãn trong dữ liệu (vd. hạt điều, thịt gà): từ chối, vì không có nhãn để kiểm tra.
- Kết quả của engine được soi lại lần nữa; còn món không đạt thì bỏ cả phương án.
- Không khai dị ứng: chuyển thẳng cho engine, không đổi gì.
"""
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Tuple

import nutribudget_engine as engine

UNKNOWN_LABEL = "chua xac dinh"
MEAL_VI = {"breakfast": "bữa sáng", "lunch": "bữa trưa", "dinner": "bữa tối", "snack": "bữa phụ"}

# Nhóm nhãn trong dữ liệu -> (chữ nhận ra nhóm trong cột allergens, từ khóa chuyển cho engine)
GROUPS = {
    "seafood": ("hai san", "hải sản"),
    "milk": ("sua", "sữa"),
    "egg": ("trung", "trứng"),
    "peanut": ("dau phong", "đậu phộng"),
    "soy": ("dau nanh", "đậu nành"),
    "gluten": ("gluten", "gluten"),
    "sesame": ("me", "mè"),
}
GROUPS_VI = "hải sản/cá, sữa, trứng, gluten, đậu nành, đậu phộng, mè"

# (tên hiển thị, nhóm, cách gọi). group=None: không có nhãn dị nguyên trong dữ liệu nên không kiểm tra được.
TERMS: List[Tuple[str, Optional[str], Tuple[str, ...]]] = [
    ("hải sản", "seafood", ("hải sản", "đồ biển", "thủy sản", "thuỷ sản", "giáp xác", "nhuyễn thể", "động vật có vỏ")),
    ("tôm", "seafood", ("tôm", "tép")),
    ("cua", "seafood", ("cua", "ghẹ")),
    ("cá", "seafood", ("cá",)),
    ("mực", "seafood", ("mực", "bạch tuộc")),
    ("ốc", "seafood", ("ốc",)),
    ("sò", "seafood", ("sò", "ngao", "nghêu", "hàu", "hến", "trai", "con trai")),
    ("lươn", "seafood", ("lươn",)),
    ("ếch", "seafood", ("ếch",)),
    ("trứng", "egg", ("trứng", "trứng gà", "trứng vịt", "trứng cút", "lòng trắng trứng", "lòng đỏ trứng")),
    ("sữa", "milk", ("sữa", "sữa bò", "sữa tươi", "sữa chua", "lactose", "phô mai", "pho mát", "bơ sữa")),
    ("đậu phộng", "peanut", ("đậu phộng", "đậu phụng", "đậu lạc", "lạc", "hạt lạc", "dầu đậu phộng", "dầu lạc")),
    ("đậu nành", "soy", ("đậu nành", "đậu tương", "đậu phụ", "đậu hũ", "đậu hủ", "tàu hũ", "sữa đậu nành")),
    ("gluten", "gluten", ("gluten", "lúa mì", "bột mì", "bột mỳ", "bánh mì", "bánh mỳ", "mì", "mỳ")),
    ("mè", "sesame", ("mè", "vừng", "hạt mè", "hạt vừng", "dầu mè", "mè đen")),
    ("thịt gà", None, ("thịt gà", "gà")),
    ("thịt bò", None, ("thịt bò", "bò")),
    ("thịt heo", None, ("thịt heo", "thịt lợn", "heo", "lợn")),
    ("nội tạng", None, ("nội tạng",)),
    ("rau", None, ("rau", "rau củ", "rau xanh")),
]
# Từ chứa chữ trùng với cách gọi ở trên nhưng là thứ khác
NOT_A_TERM = ("cà chua", "cà phê", "cà rốt", "cà tím", "cà ri", "cá nhân", "trái cây", "trái thơm", "mì chính", "mỳ chính")
EMPTY_TERMS = {"", "khong", "khong co", "khong co gi", "khong biet", "ko", "k", "none", "no", "chua co", "chua xac dinh", "chua ro", "gi"}
NON_FOOD = ("thoi tiet", "phan hoa", "thuoc", "my pham", "long meo", "long cho", "bui", "nuoc hoa", "khang sinh", "lanh")

STOP_WORDS = set(
    "len lap xep tao soan goi thuc hay giup nhung ma muon thich them nen de hom bua thi vay gia tam khoang dang tim tu "
    "khong ko k vi doi thay tang giam tranh minh toi em anh chi ban con budget moi ngay tuan toi_uu nho nhe nha roi nua "
    "duoc co cho ngan uu day la cap tinh chinh xem".split()
)
FILLER = set("voi cac loai nang nhe lam qua rat a tuoi song moi tat do thuc pham mon bi mot so chut it hoi an them".split())
FOOD_HEADS = {"hat", "dau", "nam", "thit", "rau", "qua", "trai", "bot"}


def _nfc(s: Any) -> str:
    return unicodedata.normalize("NFC", str(s)).lower()


def _tokens(text: str) -> List[str]:
    return re.findall(r"[^\W_]+|[,.;:!?\n/+&]", _nfc(text))


def _same(tok: str, alias: str) -> bool:
    """Có dấu thì phải đúng dấu ("cả" không phải "cá"); gõ không dấu thì so không dấu."""
    if tok == alias:
        return True
    plain = engine.normalize_vi(alias)
    return tok == plain


_ALIASES = sorted(
    [(alias.split(), name, group) for name, group, aliases in TERMS for alias in aliases]
    + [(p.split(), None, None) for p in NOT_A_TERM],
    key=lambda x: -len(x[0]),
)


def _match_terms(words: List[str]) -> Tuple[List[Tuple[str, Optional[str]]], List[str]]:
    """Trả (các dị nguyên nhận ra, các từ còn dư). Ưu tiên cụm dài: "sữa bò" là sữa, không phải thịt bò."""
    found, rest, i = [], [], 0
    while i < len(words):
        for alias, name, group in _ALIASES:
            n = len(alias)
            if len(words) - i >= n and all(_same(words[i + j], alias[j]) for j in range(n)):
                if name is None:
                    rest.extend(words[i:i + n])
                elif (name, group) not in found:
                    found.append((name, group))
                i += n
                break
        else:
            rest.append(words[i])
            i += 1
    return found, rest


def _norm_list(words: Iterable[str]) -> List[str]:
    return [engine.normalize_vi(w) for w in words]


def _part_terms(words: List[str], first: bool) -> List[str]:
    """Một vế ("tôm", "hạt điều") -> danh sách tên dị nguyên; tên lạ được giữ nguyên để từ chối, không bỏ qua."""
    norm = " ".join(_norm_list(words))
    if norm in EMPTY_TERMS or any(re.search(rf"\b{n}\b", norm) for n in NON_FOOD):
        return []
    found, rest = _match_terms(words)
    names = [n for n, _ in found]
    rest = [w for w in rest if engine.normalize_vi(w) not in FILLER]
    if rest and (not names or engine.normalize_vi(rest[0]) in FOOD_HEADS) and (first or len(rest) <= 3):
        names.append(" ".join(rest))
    return names


def clean_terms(raw_list: Any) -> List[str]:
    """Chuẩn hóa danh sách dị ứng gõ tự do ở hồ sơ hoặc API."""
    if not raw_list:
        return []
    items = [raw_list] if isinstance(raw_list, str) else list(raw_list)
    out: List[str] = []
    for item in items:
        for part in re.split(r"[,;/+&\n]|\bvà\b|\bva\b|\bhoặc\b", _nfc(item)):
            for name in _part_terms(re.findall(r"[^\W_]+", part), first=True):
                if name not in out:
                    out.append(name)
    return out


def extract_from_text(text: str) -> Dict[str, Any]:
    """Đọc dị ứng trong câu chat. unclear=True: có nói dị ứng nhưng không rõ với gì."""
    toks = _tokens(text)
    norm = _norm_list(toks)
    added: List[str] = []
    removed: List[str] = []
    unclear = False
    mentioned = False
    for i in range(len(toks) - 1):
        if norm[i:i + 2] != ["di", "ung"]:
            continue
        j = i - 1
        while j >= 0 and norm[j] in ("bi", "co", "con", "he", "phai"):
            j -= 1
        before = norm[j] if j >= 0 else ""
        if before == "gay":  # "món này có gây dị ứng không": hỏi về món, không phải khai báo
            continue
        mentioned = True
        negated = before in ("khong", "ko", "k", "chua", "chang", "het")

        parts: List[List[str]] = [[]]
        for k in range(i + 2, len(toks)):
            t, n = toks[k], norm[k]
            if t in ".;:!?\n" or t[0].isdigit():
                break
            if t in ",/+&" or n in ("va", "hoac", "lan"):
                parts.append([])
                continue
            pair = f"{n} {norm[k + 1]}" if k + 1 < len(toks) else n
            if pair == "thuc don":
                break
            if pair in ("dong vat", "con trai"):  # giữ "động vật có vỏ", "con trai"
                parts[-1].append(t)
                continue
            if n in STOP_WORDS and not (n == "co" and norm[k + 1:k + 2] == ["vo"]):
                if parts[-1] or n not in FILLER:
                    break
            parts[-1].append(t)
        names: List[str] = []
        for idx, words in enumerate(parts):
            for name in _part_terms(words, first=idx == 0):
                if name not in names:
                    names.append(name)
        spoken = " ".join(engine.normalize_vi(w) for p in parts for w in p)
        if not names and not negated and not any(re.search(rf"\b{n}\b", spoken) for n in NON_FOOD):
            # "Mình ăn tôm bị dị ứng": món đứng trước
            start = max([x for x in range(i) if toks[x] in ",.;:!?\n"], default=-1) + 1
            names = [n for n, _ in _match_terms(toks[start:i])[0]]
            unclear = unclear or not names
        target = removed if negated else added
        target.extend(n for n in names if n not in target)
    return {
        "mentioned": mentioned, "allergies": added,
        "removed": [r for r in removed if r not in added], "unclear": unclear and not added,
    }


def _groups_of(terms: List[str]) -> Tuple[List[str], List[str]]:
    """(nhóm nhãn kiểm tra được, dị nguyên không có nhãn trong dữ liệu)."""
    groups, unsupported = [], []
    for term in terms:
        found, _ = _match_terms(re.findall(r"[^\W_]+", _nfc(term)))
        group = found[0][1] if found else None
        if group is None:
            unsupported.append(term)
        elif group not in groups:
            groups.append(group)
    return groups, unsupported


def _row(food_id: Any):
    idx = (engine.food_id_to_index or {}).get(str(food_id))
    return None if idx is None else engine.df.iloc[idx]


def _butter_without_milk_label(row) -> bool:
    """Nguyên liệu ghi "bơ" nhưng nhãn không ghi sữa (vd. Ngô chiên)."""
    parts = [p.strip() for p in re.split(r"[,/]", _nfc(row.get("ingredients", "")))]
    return "bơ" in parts and "sua" not in engine.normalize_vi(row.get("allergens", ""))


def food_problem(food_id: Any, allergies: List[str]) -> Optional[str]:
    """Vì sao món này không được gợi ý cho người dị ứng (None nếu nhãn hiện có cho phép)."""
    if not allergies:
        return None
    row = _row(food_id)
    if row is None:
        return "không có trong dữ liệu"
    label = engine.normalize_vi(row.get("allergens", ""))
    if not label or label == UNKNOWN_LABEL:
        return "chưa rõ dị nguyên"
    groups, unsupported = _groups_of(allergies)
    if unsupported:
        return f"dữ liệu không có nhãn cho {', '.join(unsupported)}"
    words = label.replace("/", " ").split()
    terms = [GROUPS[g][1] for g in groups]
    if any(engine._has_token(words, GROUPS[g][0]) for g in groups) or engine.check_food_constraints(row, {"allergies": terms}):
        return f"có thể chứa {', '.join(allergies)}"
    if "milk" in groups and _butter_without_milk_label(row):
        return "nguyên liệu có bơ"
    return None


def unsafe_items(meals: Any, allergies: List[str]) -> List[Dict[str, str]]:
    """Các món (trừ món đã ăn) không đạt trong một thực đơn."""
    out = []
    for m in meals or []:
        if not isinstance(m, dict) or m.get("meal_status") == "consumed":
            continue
        fid = m.get("food_id") or m.get("dishId")
        why = food_problem(fid, allergies)
        if why:
            row = _row(fid)
            name = str(row["food_name"]) if row is not None else str(m.get("food_name") or fid)
            out.append({"meal": str(m.get("meal", "")), "food_id": str(fid), "food_name": name, "reason": why})
    return out


def describe(items: List[Dict[str, str]], limit: int = 4) -> str:
    seen = list(dict.fromkeys(f"{i['food_name']} ({i['reason']})" for i in items))
    return ", ".join(seen[:limit]) + (f" và {len(seen) - limit} món khác" if len(seen) > limit else "")


def unsupported_message(unsupported: List[str]) -> str:
    names = ", ".join(unsupported)
    return (
        f"Bạn khai dị ứng {names}, nhưng dữ liệu món của mình chỉ có nhãn dị nguyên cho {GROUPS_VI}. "
        f"Mình không có cơ sở để biết món nào an toàn với {names}, nên không gợi ý thực đơn. "
        "Bạn nên hỏi bác sĩ hoặc quán ăn. Nếu ghi nhầm, bạn sửa mục Dị ứng trong Hồ sơ hoặc nhắn "
        f"\"mình không dị ứng {unsupported[0]}\"; nếu chỉ là không thích, bạn ghi vào món không thích nhé."
    )


def _refusal(payload: Dict[str, Any], allergies: List[str], message: str, status: str) -> Dict[str, Any]:
    action = payload.get("action", "recommend")
    res: Dict[str, Any] = {
        "status": status, "feasible": False, "meal_plan": None, "alternative_plan": None, "extra_budget": None,
        "message": message, "action": action, "dataset_version": "V3", "engine_version": engine.ENGINE_VERSION,
        "solver_backend": engine.get_active_solver_name(),
        "applied_constraints": {"allergies": allergies, "strict_allergen": True},
        "candidate_validation": {
            "verified": False, "checked_plans": 0, "reasons": ["allergen_data_insufficient"], "scope": "allergy_guard",
        },
    }
    if action == "multiday":
        res["daily_plans"] = []
    if action == "substitute":
        res["substitutions"] = []
    return res


def _plans_in(res: Dict[str, Any]) -> List[Any]:
    plans = [res.get("meal_plan"), res.get("alternative_plan")]
    plans += [d.get("meal_plan") for d in res.get("daily_plans") or []]
    plans += [s.get("meal_plan") for s in res.get("substitutions") or []]
    return [p for p in plans if p]


def process_request(payload: Dict[str, Any], run=None) -> Dict[str, Any]:
    """run: hàm giải thay cho engine.process_request (slot_swap.run khi đổi một bữa)."""
    run = run or engine.process_request
    allergies = clean_terms(payload.get("allergies"))
    if not allergies:
        return run({**payload, "allergies": []} if payload.get("allergies") else payload)
    engine.prepare_user_input(payload)  # dữ liệu sai vẫn báo lỗi 400 như trước

    names = ", ".join(allergies)
    groups, unsupported = _groups_of(allergies)
    if unsupported:
        return _refusal(payload, allergies, unsupported_message(unsupported), "AllergyNotSupported")

    req = dict(payload)
    req["allergies"] = [GROUPS[g][1] for g in groups]
    req["strict_allergen"] = True
    if "milk" in groups:
        extra = [str(r["food_id"]) for _, r in engine.df.iterrows() if _butter_without_milk_label(r)]
        req["avoid_food_ids"] = list(dict.fromkeys(list(payload.get("avoid_food_ids") or []) + extra))

    # Đổi một bữa: engine khóa cứng các bữa khác, nên bỏ khóa những bữa đang có món không đạt để engine chọn lại
    replaced: List[Dict[str, str]] = []
    if req.get("action") == "mutate":
        target = req.get("meal")
        others = [m for m in req.get("active_meals") or [] if m.get("meal") != target]
        replaced = unsafe_items(others, allergies)
        bad = {(r["meal"], r["food_id"]) for r in replaced}
        req["active_meals"] = [
            m for m in req.get("active_meals") or [] if (m.get("meal"), str(m.get("food_id") or m.get("dishId"))) not in bad
        ]
        req["pinned_meals"] = {
            k: v for k, v in (req.get("pinned_meals") or {}).items() if k == target or not food_problem(v, allergies)
        }

    res = run(req)
    if isinstance(res.get("applied_constraints"), dict):
        res["applied_constraints"]["allergies"] = allergies

    leaks = [x for p in _plans_in(res) for x in unsafe_items(p, allergies)]
    if leaks:
        return _refusal(
            payload, allergies,
            f"Phương án tìm được còn món không đạt với dị ứng {names}: {describe(leaks)}. Mình không gợi ý phương án này.",
            "RejectedByAllergyGuard",
        )

    if res.get("conflict"):
        why = food_problem(payload.get("food_id"), allergies)
        if why:
            res["conflict_reasons"] = [why]
            res["message"] = (
                f"Bạn khai dị ứng {names}, mà món \"{res.get('conflict_food')}\" {why}, nên mình không đưa vào thực đơn."
            )
    elif not res.get("feasible"):
        usable = sum(food_problem(fid, allergies) is None for fid in engine.food_id_to_index)
        unknown = sum(engine.normalize_vi(a) == UNKNOWN_LABEL for a in engine.df["allergens"])
        base = res.get("message") or "Mình chưa tìm được phương án phù hợp."
        res["message"] = (
            f"{base} Vì bạn khai dị ứng {names}, mình chỉ dùng được {usable}/{len(engine.df)} món "
            f"({unknown} món chưa rõ dị nguyên đã bị loại)."
        )

    notes = []
    if res.get("feasible"):
        notes.append(
            f"Thực đơn đã loại món chưa rõ dị nguyên và món có nhãn trùng với dị ứng {names}. "
            "Nhãn có thể chưa đủ (gia vị, nước chấm, dùng chung bếp), bạn vẫn nên hỏi quán trước khi ăn."
        )
        if replaced:
            notes.append(f"Mình cũng thay các món đang có trong thực đơn mà không đạt: {describe(replaced)}.")
            res["preserved_all_others"] = False
    if req.get("action") == "replan":
        eaten = unsafe_items([{"meal": k, "food_id": v} for k, v in (req.get("consumed_meals") or {}).items()], allergies)
        if eaten:
            notes.append(f"Lưu ý món bạn đã ăn: {describe(eaten)}. Nếu thấy bất thường, bạn liên hệ cơ sở y tế ngay.")
    if notes:
        res["warnings"] = list(res.get("warnings") or []) + notes
    return res


def merge_client_allergies(state: Dict[str, Any], payload: Dict[str, Any]) -> None:
    """Hồ sơ trên giao diện đổi giữa cuộc trò chuyện thì phiên chat đổi theo. Dị ứng khai trong chat không bị mất:
    chỉ bỏ những mục mà giao diện từng gửi rồi nay không gửi nữa."""
    prof = state["profile"]
    current = clean_terms(prof.get("allergies"))
    if "allergies" in payload:
        sent = clean_terms(payload.get("allergies"))
        known = set(state.get("client_allergies") or [])
        if payload.get("allergies_synced"):  # giao diện này có chép dị ứng khai trong chat vào hồ sơ
            seen = payload.get("session_state")
            seen_profile = seen.get("profile") if isinstance(seen, dict) else None
            known |= set(clean_terms((seen_profile or {}).get("allergies")))
        dropped = known - set(sent)
        current = [a for a in current if a not in dropped]
        current += [a for a in sent if a not in current]
        state["client_allergies"] = sent
    prof["allergies"] = current


def seafood_conflict(allergies: List[str]) -> Optional[str]:
    """Xin ăn hải sản khi đã khai dị ứng một loại hải sản: dữ liệu không tách tôm, cá, mực nên không gợi ý được."""
    groups = {name: group for name, group, _ in TERMS}
    mine = [a for a in allergies if groups.get(a) == "seafood"]
    if not mine:
        return None
    tail = "Nếu muốn thực đơn không có hải sản, bạn nhắn \"Lên thực đơn hôm nay\" nhé."
    if "hải sản" in mine:
        return f"Bạn đã khai dị ứng hải sản nên mình không gợi ý món hải sản. {tail}"
    return (
        f"Bạn đã khai dị ứng {', '.join(mine)}. Dữ liệu của mình chỉ ghi chung nhãn \"Hải sản / Cá\", không tách riêng "
        f"tôm, cua, cá, mực, nên mình không xác nhận được món hải sản nào an toàn với bạn và sẽ không gợi ý. "
        f"Bạn nên hỏi quán về thành phần và việc nấu chung bếp trước khi ăn. {tail}"
    )


def menu_note(state: Dict[str, Any], meal_card: Any, multiday_cards: Any, changed: bool) -> str:
    """Câu nhắc khi thực đơn đang hiển thị (lập trước lúc khai dị ứng) còn món không đạt."""
    allergies = (state.get("profile") or {}).get("allergies") or []
    if not allergies:
        return ""
    if multiday_cards:
        cards = multiday_cards
    elif meal_card:
        cards = [meal_card]
    elif changed:
        cards = [state.get("active_menu")] + list(state.get("multiday_menu") or [])
    else:
        return ""
    items = [x for c in cards if isinstance(c, dict) for x in unsafe_items(c.get("meals"), allergies)]
    if not items:
        return ""
    days = [str(c["day"]) for c in cards if isinstance(c, dict) and c.get("day") and unsafe_items(c.get("meals"), allergies)]
    where = f"Lịch đang có (ngày {', '.join(days)})" if days else "Thực đơn đang có"
    again = f"lên thực đơn {len(state.get('multiday_menu') or [])} ngày" if days else "lên thực đơn"
    return f" {where} còn món không đạt với dị ứng của bạn: {describe(items)}. Bạn đừng dùng các món này, nhắn \"{again}\" để mình lập lại nhé."
