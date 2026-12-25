# NutriBudget AI — V3.4.3 (25/12/2026)

Cách chạy và deploy: xem `DEPLOY.md`. Kết quả kiểm thử: `KET_QUA_TEST_V3.4.3.md`. Thay đổi: `CHANGES_TV4.md`.
Bản V3.4.3 chính thức so với bản V3.4.3 đầu tiên: tài khoản mới không còn bữa sáng mẫu, API không còn dùng phiên chung khi thiếu mã phiên.
Từ V3.4.2 lên V3.4.3: mô hình SVM V3 của TV3 (`nlp_v3/`), hiểu ngữ cảnh nhiều lượt (`chat_context.py`), đổi đúng một bữa (`slot_swap.py`).
Từ V3.4.1 lên V3.4.2: ghép bản vá RC1 của TV1 (mã hóa CBF ổn định, chặn mục tiêu dưới 1.200 kcal).
Từ V3.4 lên V3.4.1: lọc dị ứng chặt ở mọi luồng (`allergy_guard.py`).
Từ V3.3.1 lên V3.4: NLP V2 (`nlp_v2/`, nối qua `nlu_adapter.py`), dữ liệu SQLite V4 (`data_access.py`, `database/`).
Từ V3.2 lên V3.3: engine V3.3 của TV1, bản sửa bộ kiểm định (TV1, TV3 đã duyệt), solver SciPy-HiGHS (không cài `pulp`).

Phần dưới là README gốc của V3.2, giữ để tham khảo; các con số và đường dẫn trong đó là của bản cũ.

---

# (Bản cũ) V3.2: Chặng A + B1 + B2 + SQLite/Pydantic/Commit Guard

## 1. Các điểm nâng cấp chính ở bản V3.2
- **Tích hợp 3 kỹ thuật Backend chọn lọc từ bản P0 (chạy sạch trên Windows):**
  - `session_store.py`: Lưu trữ bền vững trí nhớ hội thoại, hồ sơ cá nhân, thực đơn đang mở và món đã ghim xuống **SQLite** (`nutribudget_sessions.sqlite3`). Tắt bật lại server vẫn khôi phục nguyên vẹn qua `GET /session/{session_id}`.
  - `schemas_api.py`: Chuẩn hóa hợp đồng API bằng **Pydantic v2** (tự động kiểm tra kiểu/giới hạn dữ liệu, hiển thị chuẩn trên `/docs` Swagger).
  - `commit_guard.py`: Lớp kiểm định độc lập đối chiếu lại 100% `food_id`, giá tiền và năng lượng của mọi món ăn trong `meal_card` / `multiday_cards` với `food_master_v3.csv` trước khi trả về.
- **Tối ưu thực đơn Bữa sáng (V3.2):** Ưu tiên loại nhóm `Sữa & Chế phẩm` và `Trái cây` khỏi `Bữa sáng` ở các mốc ngân sách tiêu chuẩn (chỉ nới lỏng dự phòng ở sát giá sàn `50k–60k`).
- **Hoàn thiện NLU tiếng Việt & Slot Mutation:** Vá triệt để 14 ca biên về khẩu ngữ nối dài, câu không dấu, đổi nhóm món và câu thâm hụt calo.
- **20 ca kiểm thử hồi quy Pytest (`tests/test_regression.py`):** 20/20 PASSED bao phủ MILP, Bữa sáng chuẩn, SQLite, Pydantic, Commit Guard và 5 tầng hội thoại.

## 2. Hướng dẫn chạy bằng `.venv` có sẵn (PowerShell)
Mở PowerShell tại thư mục gốc `NutriBudget_AI_Final`:

```powershell
$PY = "D:\Sản phẩm\NutriBudget_AI_Backend_v2\.venv\Scripts\python.exe"

# 1. Chạy bộ kiểm thử hồi quy Pytest (20/20 PASS)
& $PY -m pytest tests/test_regression.py -v

# 2. Mở AI Evaluation Dashboard (đã cập nhật sẵn kết quả thật 500 ca V3.2!)
& $PY -m streamlit run evaluation/dashboard_app.py

# 3. Bật ứng dụng Web Chatbot nối FastAPI (http://127.0.0.1:8000/app | Swagger: /docs)
cd NutriBudget_AI_Backend
& $PY -m uvicorn main:app --host 127.0.0.1 --port 8000
```
