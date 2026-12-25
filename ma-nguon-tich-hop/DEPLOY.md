# Hướng dẫn chạy và deploy NutriBudget AI V3.4.3, 25/12/2026 (TV4)

Đây là bản V3.4.3 chính thức, thay cho bản V3.4.3 đầu tiên (nay là `NutriBudget_AI_V3.4.3_cu_deploy.zip`). Khác nhau ở hai chỗ: bỏ bữa sáng mẫu trong nhật ký và bỏ phiên chung `default_session` ở API (xem cuối `CHANGES_TV4.md`). Cách chạy và deploy không đổi, không cần thêm thư viện hay biến môi trường.

Bản này nối thêm NLP (V1 của TV3, nâng cấp thành V2, nay là V3) và dữ liệu SQLite V4 của TV2 vào bản chốt V3.3.1. Nền gồm engine V3.3 của TV1, bản sửa bộ kiểm định đã được TV1 và TV3 duyệt, phần sửa của TV4 (xem `CHANGES_TV4.md`) và solver SciPy-HiGHS. Kết quả kiểm thử: `KET_QUA_TEST_V3.4.3.md`.
Đã bỏ `.venv` (thư viện Windows, ~220 MB) và file `nutribudget_sessions.sqlite3` (dữ liệu phiên cũ).

## 1. Chạy trên máy (Windows, PowerShell)

```powershell
cd NutriBudget_AI\NutriBudget_AI_Backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python -m pytest ..\tests -q    # kỳ vọng: 342 passed
python test_engine.py            # kỳ vọng: ALL CHECKS PASSED
node ..\tests\frontend\test_api_logic.js   # (nếu có Node) kỳ vọng: 13 dòng PASS
uvicorn main:app --host 127.0.0.1 --port 8000
```

Mở `http://127.0.0.1:8000/app` (giao diện) và `http://127.0.0.1:8000/docs` (Swagger).
Lưu ý: phải mở qua `/app`, không mở file `index.html` trực tiếp, thì giao diện mới tự gọi đúng backend.

Cần Python 3.11 trở lên (numpy 2.4 không chạy trên 3.10).

**Solver:** nhóm chốt SciPy-HiGHS. `requirements.txt` không còn `pulp`. Nếu `.venv` cũ đã cài `pulp`, hãy chạy `pip uninstall pulp`, nếu không engine sẽ tự chạy CBC (test `test_solver_is_highs` sẽ báo lỗi). Mở `/health` để kiểm tra: phải thấy `"solver_backend": "SciPy-HiGHS"`.

**NLP và dữ liệu:** không cần cài gì thêm ngoài `requirements.txt`. Nếu `/health` báo `"nlp_engine":"rules_fallback"` thì mô hình không nạp được và app đang dùng bộ hiểu câu cũ; nếu báo `"dataset_fallback_used":true` thì thiếu file `database/NutriBudget_V4.db` và app đang đọc CSV V3. Quay về bộ cũ khi cần: đặt biến môi trường `NLU_ENGINE=rules` (hoặc `NLP_MODEL_DIR=nlp_v1` để dùng đúng bản của TV3).

## 2. Đẩy lên GitHub

```powershell
cd NutriBudget_AI
git init
git add .
git commit -m "NutriBudget AI V3.4.3: engine RC1 + loc di ung + NLP V3 + SQLite V4 + cau hinh deploy"
git branch -M main
git remote add origin https://github.com/hungtrine/Nutribuget-Al.git
git pull origin main --allow-unrelated-histories --no-rebase --no-edit -X ours
git push origin main
```

Lệnh `git pull` ở trên gộp các thư mục trống đang có trên repo với bản này và giữ `README.md` của bản này. Thiếu `--no-rebase` thì Git báo lỗi `Need to specify how to reconcile divergent branches`.

Nếu nhóm muốn giữ các thư mục `frontend/`, `backend/`… đang có trên repo, hãy push lên nhánh riêng (`git push origin main:v3.4.3-release`) rồi bàn với nhóm trưởng. Đừng tự đổi tên thư mục: `main.py` tìm giao diện ở `../nutribudget-chatbot`.

## 3. Deploy lên Render (miễn phí)

FastAPI đã tự phục vụ giao diện ở `/app`, nên chỉ cần deploy **một** dịch vụ.

1. Vào render.com, đăng nhập bằng GitHub.
2. **New → Blueprint**, chọn repo `Nutribuget-Al`. Render đọc `render.yaml` và tự điền:
   - Root directory: `NutriBudget_AI_Backend`
   - Build: `pip install -r requirements.txt`
   - Start: `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - Health check: `/health`
   (Nếu không dùng Blueprint: New → Web Service, điền tay 4 dòng trên, thêm 3 biến môi trường: `PYTHON_VERSION=3.11.11`, `NB_STATE_DB=/tmp/nutribudget_sessions.sqlite3`, `MALLOC_ARENA_MAX=2`.)
3. Bấm Deploy, chờ 3–5 phút. Link sẽ có dạng `https://nutribudget-ai.onrender.com`.
4. Kiểm tra: `.../health` trả `"status":"ready"`, `"engine_version":"3.3.0-candidate"`, `"solver_backend":"SciPy-HiGHS"`, `"nlp_engine":"hybrid:nlp_v3"`, `"engine_revision":"tv1-v4-compat-rc1"`, `"encoded_features":119` và `"dataset_version":"V4-SQLite"`, `.../app` mở được giao diện, chat thử 4 chức năng. Bấm "Trải nghiệm nhanh" rồi mở Nhật ký: phải thấy "Chưa có món nào trong nhật ký".

## 4. Giới hạn của gói miễn phí (cần báo nhóm)

- Không có ai truy cập 15 phút thì server ngủ; lần mở sau mất khoảng 1 phút để thức dậy. **Trước khi demo, mở link trước vài phút.**
- Ổ đĩa không lưu lâu dài: phiên chat trong SQLite mất khi server ngủ/khởi động lại. Tài khoản và hồ sơ người dùng hiện lưu ở localStorage của trình duyệt nên không bị ảnh hưởng.
- Bộ nhớ 512 MB: đo trên máy thử, app lúc rảnh dùng khoảng 190 MB, 20 người lập thực đơn cùng lúc khoảng 230 MB, 10 người cùng lập lịch 7 ngày khoảng 345 MB. Đừng xóa biến `MALLOC_ARENA_MAX=2`.
- CPU yếu hơn máy cá nhân nhiều. Đo trên máy 4 nhân: 1 người ≈ 0,3 giây/câu; 20 người gửi cùng lúc ≈ 2–4 giây/câu, không lỗi. Trên gói miễn phí sẽ chậm hơn, nên sau khi deploy cần đo lại.

## 5. Đăng nhập Google

`js/auth.js` dùng một Google OAuth Client ID của nhóm. Muốn nút Google chạy trên web, người tạo Client ID phải vào Google Cloud Console → Credentials → thêm `https://<ten-app>.onrender.com` vào **Authorized JavaScript origins**. Chưa làm thì vẫn dùng được đăng nhập thường hoặc "Trải nghiệm nhanh".

## 6. Gemini (tùy chọn)

App chạy mặc định **không cần** Gemini. Nếu muốn bật, thêm biến môi trường `GEMINI_API_KEY` trên Render (Environment). Không ghi key vào code hay đẩy lên GitHub.
