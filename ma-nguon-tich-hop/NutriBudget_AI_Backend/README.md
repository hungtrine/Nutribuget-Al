# NutriBudget AI — Trọn bộ Chặng A (Backend V3 + Giao diện Chatbot tự nhiên)

## 1. Cấu trúc thư mục
- `NutriBudget_AI_Backend/`: FastAPI + Adaptive MILP V3 + NLU tiếng Việt + Stateful Dialogue Manager 5 tầng.
- `nutribudget-chatbot/`: Giao diện Web & Chatbot thế hệ mới (lời thoại tự nhiên không dấu chấm `•`, Thẻ thực đơn trực quan, hỗ trợ lịch 7 ngày theo tab, mục gấp gọn "Chi tiết tối ưu MILP").

## 2. Cách chạy nhanh trong 1 lệnh duy nhất (Khuyên dùng khi thuyết trình)
Mở PowerShell tại thư mục `NutriBudget_AI_Backend`:

```powershell
pip install -r requirements.txt
python test_engine.py
uvicorn main:app --host 127.0.0.1 --port 8000
```

*(Nếu dùng `.venv` có sẵn của máy: `..\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000`)*

Sau khi thấy `Uvicorn running on http://127.0.0.1:8000`, mở trình duyệt truy cập thẳng:
- **Ứng dụng Chatbot:** `http://127.0.0.1:8000/app`
- **Tài liệu API Swagger:** `http://127.0.0.1:8000/docs`
