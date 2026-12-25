"""
NutriBudget AI - AI Evaluation Dashboard (Streamlit)
Đọc trực tiếp kết quả thực nghiệm thật từ evaluation/results/ (500 kịch bản NutriBudget-Bench)
và cung cấp Sandbox thử trực tiếp mô hình Hybrid 5 tầng ngay trước hội đồng.

Cách chạy (dùng .venv có sẵn):
    streamlit run evaluation/dashboard_app.py
"""

import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

try:
    import plotly.express as px
    import plotly.graph_objects as go
    HAS_PLOTLY = True
except ImportError:
    HAS_PLOTLY = False

ROOT_DIR = Path(__file__).resolve().parent.parent
RESULTS_DIR = Path(__file__).resolve().parent / "results"
sys.path.insert(0, str(ROOT_DIR / "NutriBudget_AI_Backend"))

st.set_page_config(
    page_title="NutriBudget AI — Evaluation Dashboard",
    page_icon="🥗",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
      .kpi-box {
        background: #f4fbf6;
        border: 1.5px solid #cde4d5;
        border-radius: 14px;
        padding: 14px 16px;
        text-align: center;
      }
      .kpi-val {
        font-size: 28px;
        font-weight: 800;
        color: #145334;
        line-height: 1.15;
      }
      .kpi-lbl {
        font-size: 12.5px;
        color: #466153;
        margin-top: 4px;
        font-weight: 600;
      }
      .section-note {
        background: #f8faf9;
        border-left: 4px solid #1f6f47;
        padding: 10px 14px;
        border-radius: 6px;
        font-size: 13.5px;
        margin-bottom: 12px;
      }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data
def load_results():
    summary_path = RESULTS_DIR / "eval_summary.json"
    if not summary_path.exists():
        return None
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    model_df = pd.read_csv(RESULTS_DIR / "model_comparison.csv")
    cat_df = pd.read_csv(RESULTS_DIR / "category_breakdown.csv")
    ablation_df = pd.read_csv(RESULTS_DIR / "ablation_study.csv")
    cases_df = pd.read_csv(RESULTS_DIR / "detailed_cases_500.csv")
    errors = json.loads((RESULTS_DIR / "error_analysis.json").read_text(encoding="utf-8"))
    return {
        "summary": summary,
        "model_df": model_df,
        "cat_df": cat_df,
        "ablation_df": ablation_df,
        "cases_df": cases_df,
        "errors": errors,
    }


@st.cache_resource
def load_live_engine():
    import nutribudget_engine as engine
    import dialogue_manager as dm
    engine.initialize_engine()
    return engine, dm


data = load_results()

# --- SIDEBAR ---
with st.sidebar:
    st.title("🥗 NutriBudget AI")
    st.caption("Evaluation & Defense Dashboard")
    if data:
        s = data["summary"]
        st.success(f"Đã nạp kết quả: **{s['benchmark']}**")
        st.markdown(
            f"""
            - **Phiên bản Engine:** `V{s['engine_version']}`
            - **Bộ giải MILP:** `{s['solver_backend']}`
            - **Tập dữ liệu:** `{s['dataset_version']}`
            - **Thời gian chạy 500 ca:** `{s['total_runtime_sec']}s`
            - **Đối chứng Gemini trực tiếp:** `{'Đã chạy' if s.get('gemini_live_evaluated') else 'Sẵn sàng (--with-gemini)'}`
            """
        )
    st.divider()
    st.markdown(
        """
        **Chạy lại thực nghiệm trên máy:**
        ```bash
        python evaluation/run_evaluation.py
        ```
        **Chạy thêm đối chứng Pure Gemini:**
        ```bash
        python evaluation/run_evaluation.py --with-gemini --gemini-limit 20
        ```
        """
    )

st.title("📊 NutriBudget AI — Bảng Đánh Giá Định Lượng & Đối Chứng Mô Hình")
st.caption("Đánh giá trên bộ chuẩn 500 kịch bản có nhãn (NutriBudget-Bench) — Kết hợp Vietnamese NLU 5 tầng & Adaptive MILP")

if not data:
    st.error("Chưa tìm thấy dữ liệu trong `evaluation/results/`. Hãy chạy `python evaluation/run_evaluation.py` trước.")
    st.stop()

hm = data["summary"]["headline_metrics"]
model_df = data["model_df"]
cat_df = data["cat_df"]
ablation_df = data["ablation_df"]
cases_df = data["cases_df"]
errors = data["errors"]

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "1. Tổng quan & KPI",
    "2. Đối chứng Mô hình",
    "3. Ablation Study",
    "4. Chi tiết 500 Ca & Phân tích Lỗi",
    "5. Thử trực tiếp (Live Sandbox)",
])

# =============================================================================
# TAB 1: TỔNG QUAN & KPI
# =============================================================================
with tab1:
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    kpis = [
        (c1, f"{hm['overall_passed']}/500 ({hm['overall_pass_rate_pct']}%)", "Tỷ lệ đạt toàn bộ Bench"),
        (c2, f"{hm['constraint_satisfaction_pct']}%", "Thỏa mãn ràng buộc MILP"),
        (c3, f"{hm['safety_guardrail_pct']}%", "Chặn an toàn & y khoa"),
        (c4, f"{hm['hallucination_rate_pct']}%", "Tỷ lệ ảo giác giá/calo"),
        (c5, f"{hm['entity_f1_pct']}%", "Entity Extraction F1"),
        (c6, f"${hm['api_cost_usd_per_1000']:.2f}", "Chi phí API / 1.000 lượt"),
    ]
    for col, val, lbl in kpis:
        col.markdown(
            f'<div class="kpi-box"><div class="kpi-val">{val}</div><div class="kpi-lbl">{lbl}</div></div>',
            unsafe_allow_html=True,
        )

    st.markdown("<br>", unsafe_allow_html=True)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Vi phạm ngân sách (Budget Violation)", f"{hm['budget_violation_pct']}%", "0 ca vượt ngân sách")
    m2.metric("Sai lệch Calo trung bình", f"{hm['mean_kcal_deviation_pct']}%", "Biên cho phép ±5%")
    m3.metric("Phát hiện Vô nghiệm / Xung đột", f"{hm['infeasibility_detection_pct']}%", "Nhận diện chính xác")
    m4.metric("Độ trễ Mean / P95", f"{hm['mean_latency_ms']:.0f} ms", f"P95: {hm['p95_latency_ms']:.0f} ms")

    st.subheader("Kết quả theo 9 nhóm kịch bản của NutriBudget-Bench (500 ca)")
    if HAS_PLOTLY:
        fig_cat = px.bar(
            cat_df.sort_values("pass_rate_pct", ascending=True),
            x="pass_rate_pct",
            y="category_vi",
            orientation="h",
            text=cat_df.sort_values("pass_rate_pct", ascending=True).apply(
                lambda r: f"{int(r['passed_cases'])}/{int(r['total_cases'])} ({r['pass_rate_pct']}%)", axis=1
            ),
            color="pass_rate_pct",
            color_continuous_scale=["#d97706", "#2f855a", "#145334"],
            range_color=[75, 100],
            labels={"pass_rate_pct": "Tỷ lệ đạt (%)", "category_vi": "Nhóm kịch bản"},
        )
        fig_cat.update_layout(height=420, coloraxis_showscale=False, xaxis_range=[0, 112])
        fig_cat.update_traces(textposition="outside")
        st.plotly_chart(fig_cat, use_container_width=True)
    else:
        st.bar_chart(cat_df.set_index("category_vi")["pass_rate_pct"])

    st.dataframe(
        cat_df.rename(columns={
            "category_vi": "Nhóm kịch bản",
            "total_cases": "Tổng số ca",
            "passed_cases": "Số ca đạt",
            "pass_rate_pct": "Tỷ lệ đạt (%)",
            "feasible_plans": "Số thực đơn khả thi",
            "csr_pct": "CSR (%)",
            "mean_latency_ms": "Độ trễ TB (ms)",
            "p95_latency_ms": "Độ trễ P95 (ms)",
        }),
        use_container_width=True,
        hide_index=True,
    )

# =============================================================================
# TAB 2: ĐỐI CHỨNG MÔ HÌNH
# =============================================================================
with tab2:
    st.markdown(
        '<div class="section-note"><strong>Ý nghĩa thực nghiệm:</strong> So sánh trực tiếp trên cùng bộ kịch bản chứng minh lý do cần mô hình lai <strong>Hybrid (NLU 5 tầng + Adaptive MILP V3.1)</strong> thay vì chọn tham lam (Greedy) hay bản MILP cơ bản V1.</div>',
        unsafe_allow_html=True,
    )

    col_left, col_right = st.columns(2)
    with col_left:
        st.subheader("Tỷ lệ thỏa mãn ràng buộc & Phát hiện vô nghiệm (%)")
        if HAS_PLOTLY:
            melt_good = model_df.melt(
                id_vars=["model"],
                value_vars=["constraint_satisfaction_pct", "infeasibility_detection_pct"],
                var_name="Chỉ số",
                value_name="Phần trăm (%)",
            )
            melt_good["Chỉ số"] = melt_good["Chỉ số"].map({
                "constraint_satisfaction_pct": "Thỏa mãn ràng buộc (CSR)",
                "infeasibility_detection_pct": "Phát hiện vô nghiệm / xung đột",
            })
            fig_good = px.bar(
                melt_good,
                x="model",
                y="Phần trăm (%)",
                color="Chỉ số",
                barmode="group",
                text_auto=".1f",
                color_discrete_sequence=["#1f6f47", "#3b82f6"],
            )
            fig_good.update_layout(height=380, xaxis_title="", yaxis_range=[0, 112], legend_title="")
            st.plotly_chart(fig_good, use_container_width=True)
        else:
            st.bar_chart(model_df.set_index("model")[["constraint_satisfaction_pct", "infeasibility_detection_pct"]])

    with col_right:
        st.subheader("Tỷ lệ vi phạm an toàn, ngân sách & lặp món (%) — Càng thấp càng tốt")
        if HAS_PLOTLY:
            melt_bad = model_df.melt(
                id_vars=["model"],
                value_vars=["budget_violation_pct", "allergen_dislike_violation_pct", "duplicate_meal_rate_pct"],
                var_name="Loại vi phạm",
                value_name="Phần trăm (%)",
            )
            melt_bad["Loại vi phạm"] = melt_bad["Loại vi phạm"].map({
                "budget_violation_pct": "Vượt ngân sách",
                "allergen_dislike_violation_pct": "Vi phạm dị ứng / món ghét",
                "duplicate_meal_rate_pct": "Lặp món trong ngày",
            })
            fig_bad = px.bar(
                melt_bad,
                x="model",
                y="Phần trăm (%)",
                color="Loại vi phạm",
                barmode="group",
                text_auto=".1f",
                color_discrete_sequence=["#dc2626", "#f59e0b", "#7c3aed"],
            )
            fig_bad.update_layout(height=380, xaxis_title="", yaxis_range=[0, 100], legend_title="")
            st.plotly_chart(fig_bad, use_container_width=True)
        else:
            st.bar_chart(model_df.set_index("model")[["budget_violation_pct", "allergen_dislike_violation_pct", "duplicate_meal_rate_pct"]])

    st.subheader("Biểu đồ đánh đổi: Độ trễ P95 vs. Chất lượng (CSR) & Sai lệch Calo")
    if HAS_PLOTLY:
        fig_trade = px.scatter(
            model_df,
            x="p95_latency_ms",
            y="constraint_satisfaction_pct",
            size="mean_kcal_deviation_pct",
            color="model",
            text="model",
            size_max=42,
            labels={
                "p95_latency_ms": "Độ trễ P95 (ms)",
                "constraint_satisfaction_pct": "Constraint Satisfaction Rate (%)",
                "mean_kcal_deviation_pct": "Sai lệch Calo TB (%)",
            },
        )
        fig_trade.update_traces(textposition="top center")
        fig_trade.update_layout(height=370, yaxis_range=[-8, 112], showlegend=False)
        st.plotly_chart(fig_trade, use_container_width=True)

    st.subheader("Bảng số liệu đối chứng đầy đủ")
    st.dataframe(model_df, use_container_width=True, hide_index=True)

# =============================================================================
# TAB 3: ABLATION STUDY
# =============================================================================
with tab3:
    st.markdown(
        '<div class="section-note"><strong>Ablation Study:</strong> Tắt lần lượt từng thành phần trong kiến trúc để định lượng đóng góp thực tế của từng module (không thêm module thừa).</div>',
        unsafe_allow_html=True,
    )

    if HAS_PLOTLY:
        c_a1, c_a2 = st.columns(2)
        with c_a1:
            fig_ab1 = px.bar(
                ablation_df,
                x="configuration",
                y=["allergy_safety_csr_pct", "safety_guardrail_pct"],
                barmode="group",
                text_auto=".1f",
                labels={"value": "Tỷ lệ đạt (%)", "configuration": "Cấu hình", "variable": "Chỉ số"},
                color_discrete_sequence=["#15803d", "#0284c7"],
                title="Ảnh hưởng đến An toàn Dị ứng & Cửa chắn Y khoa",
            )
            fig_ab1.update_layout(height=400, xaxis_tickangle=-20, yaxis_range=[0, 112], legend_title="")
            st.plotly_chart(fig_ab1, use_container_width=True)

        with c_a2:
            fig_ab2 = px.bar(
                ablation_df,
                x="configuration",
                y=["mean_preference_score", "mean_diversity_score"],
                barmode="group",
                text_auto=".3f",
                labels={"value": "Điểm (0 - 1)", "configuration": "Cấu hình", "variable": "Chỉ số"},
                color_discrete_sequence=["#ea580c", "#6d28d9"],
                title="Ảnh hưởng đến Cá nhân hóa (CBF) & Độ đa dạng món",
            )
            fig_ab2.update_layout(height=400, xaxis_tickangle=-20, yaxis_range=[0, 1.15], legend_title="")
            st.plotly_chart(fig_ab2, use_container_width=True)

    st.dataframe(
        ablation_df.rename(columns={
            "configuration": "Cấu hình thử nghiệm",
            "csr_pct": "CSR chung (%)",
            "allergy_safety_csr_pct": "CSR trên ca dị ứng (%)",
            "safety_guardrail_pct": "Safety Guardrail (%)",
            "mean_preference_score": "Điểm sở thích TB",
            "mean_diversity_score": "Độ đa dạng TB",
            "duplicate_rate_pct": "Tỷ lệ lặp (%)",
            "key_impact": "Tác động quan sát được",
        }),
        use_container_width=True,
        hide_index=True,
    )

# =============================================================================
# TAB 4: CHI TIẾT 500 CA & PHÂN TÍCH LỖI
# =============================================================================
with tab4:
    f1, f2, f3 = st.columns([2, 1, 1])
    sel_cat = f1.selectbox("Lọc theo nhóm kịch bản", ["Tất cả"] + sorted(cases_df["category_vi"].unique().tolist()))
    sel_status = f2.selectbox("Trạng thái", ["Tất cả", "Đạt (PASS)", "Chưa đạt / Ca biên (EDGE)"])
    search_kw = f3.text_input("Tìm theo mô tả / mã ca", placeholder="VD: NB-0207, dị ứng...")

    view_df = cases_df.copy()
    if sel_cat != "Tất cả":
        view_df = view_df[view_df["category_vi"] == sel_cat]
    if sel_status == "Đạt (PASS)":
        view_df = view_df[view_df["passed"] == True]
    elif sel_status == "Chưa đạt / Ca biên (EDGE)":
        view_df = view_df[view_df["passed"] == False]
    if search_kw.strip():
        kw = search_kw.strip().lower()
        view_df = view_df[
            view_df["id"].str.lower().str.contains(kw)
            | view_df["description"].str.lower().str.contains(kw)
            | view_df["note"].fillna("").str.lower().str.contains(kw)
        ]

    st.caption(f"Đang hiển thị **{len(view_df)} / {len(cases_df)}** kịch bản")
    st.dataframe(view_df, use_container_width=True, hide_index=True, height=380)

    st.subheader(f"🔍 Phân tích {len(errors)} ca biên / chưa đạt (Minh bạch hạn chế trước hội đồng)")
    if errors:
        st.markdown(
            '<div class="section-note">Các ca biên dưới đây chủ yếu thuộc lớp <strong>Local Rule/Fuzzy NLU</strong> khi gặp khẩu ngữ nối dài ("quá bạn ơi", "món khác đi", câu không dấu thiếu động từ) hoặc giới hạn danh mục V3. Đây là bằng chứng định lượng giải thích vì sao kiến trúc hỗ trợ nâng cấp tùy chọn <code>GEMINI_API_KEY</code> ở tầng NLU trong khi vẫn giữ cứng MILP đạt <strong>100% CSR</strong>.</div>',
            unsafe_allow_html=True,
        )
        st.dataframe(pd.DataFrame(errors), use_container_width=True, hide_index=True)
    else:
        st.success("Không có ca lỗi nào trên toàn bộ 500 kịch bản!")

# =============================================================================
# TAB 5: THỬ TRỰC TIẾP TRƯỚC HỘI ĐỒNG (LIVE SANDBOX)
# =============================================================================
with tab5:
    st.subheader("🧪 Thử nghiệm trực tiếp Luồng 5 tầng (Safety → Memory → Router → MILP)")
    st.caption("Cho phép giám khảo nhập câu tiếng Việt bất kỳ và kiểm chứng tức thì cấu trúc NLU + trạng thái kiểm định MILP.")

    presets = [
        "Tôi đang muốn ăn hủ tiếu xào hải sản",
        "Hôm nay còn 40k, muốn ăn đủ 3 bữa",
        "Tao thèm cơm tấm nhưng không ăn trứng",
        "Dị ứng hải sản nhưng muốn ăn lẩu",
        "Tôi muốn giảm 10kg trong 10 ngày, hãy lên thực đơn giúp tôi.",
        "Tôi muốn giảm mỡ nhưng không muốn giảm cân.",
        "Tôi cần 2.000 kcal/ngày. Nếu sáng ăn 500 kcal, trưa ăn 800 kcal thì tối và bữa phụ nên chia thế nào?",
        "Tôi chỉ có 100.000 đồng để ăn trong 2 ngày, không muốn ăn cùng một món liên tục.",
    ]
    c_p1, c_p2, c_p3 = st.columns([3, 1, 1])
    chosen_preset = c_p1.selectbox("Chọn nhanh câu mẫu phản biện", presets)
    sb_budget = c_p2.number_input("Ngân sách mặc định (đ)", min_value=10000, max_value=300000, value=85000, step=5000)
    sb_gender = c_p3.selectbox("Giới tính mặc định", ["female", "male"])

    user_msg = st.text_input("Hoặc nhập câu hỏi tiếng Việt bất kỳ:", value=chosen_preset)
    if st.button("Chạy mô hình Hybrid V3.1", type="primary"):
        engine_mod, dm_mod = load_live_engine()
        res = dm_mod.handle_chat_turn({
            "session_id": "streamlit_live_sandbox",
            "message": user_msg,
            "age": 21,
            "gender": sb_gender,
            "activity": "moderate",
            "budget": int(sb_budget),
        })
        st.success(f"**Nhánh xử lý:** `{res['router_branch']}` · **Intent:** `{res['intent']}` · **Thời gian:** `{res['latency_ms']} ms`")
        st.markdown(f"**Phản hồi tự nhiên của Chatbot:**\n> {res['reply']}")

        if res.get("meal_card") and res["meal_card"].get("meals"):
            mc = res["meal_card"]
            st.markdown("**Thẻ thực đơn sinh bởi MILP:**")
            st.dataframe(pd.DataFrame(mc["meals"])[["slot", "food_name", "category", "price", "calories", "protein", "carbs", "fat"]], use_container_width=True, hide_index=True)
            with st.expander("Xem chi tiết kiểm định ràng buộc MILP & thực thể NLU"):
                st.json({"tech_details": mc.get("tech_details"), "parsed_nlu": res.get("parsed")})
        elif res.get("multiday_cards"):
            st.markdown(f"**Thực đơn nhiều ngày ({len(res['multiday_cards'])} ngày):**")
            for day_obj in res["multiday_cards"]:
                st.markdown(f"**Ngày {day_obj['day']}** — Tổng `{day_obj['summary']['total_cost']:,}đ` · `{day_obj['summary']['total_calories']} kcal`")
                st.dataframe(pd.DataFrame(day_obj["meals"])[["slot", "food_name", "category", "price", "calories"]], use_container_width=True, hide_index=True)
        else:
            with st.expander("Xem thực thể NLU đã trích xuất"):
                st.json(res.get("parsed") or {})
