# TV1 — V4 compatibility candidate RC1 | 24/12/2026

## Nền
Chỉ áp dụng lên NutriBudget_AI_V3.4_deploy.zip đã gửi ngày 24/12. Không áp dụng đè lên V3.3.1. Sao lưu app gốc. Đây là bản vá đề xuất chưa nghiệm thu release; không thay DB, dữ liệu, model NLP, UI hay module DAL của TV2.

## Sửa gì
- Mã hóa CBF theo nhóm giá trị nguyên liệu và khẩu vị đã sắp xếp và bỏ trùng; sắp xếp dòng theo food_id trước mã hóa, để thứ tự SQL/CSV không làm đổi vector. Đây vẫn là grouped tags, chưa phải true ingredient-level multi-hot. Cùng một catalogue, hai nguồn cho 177×119; trước vá V3 177×120, V4 177×119, 74 món khác nhóm đặc trưng do thứ tự chuỗi. Không khẳng định cải thiện chất lượng chỉ từ parity.
- Nguồn dữ liệu lấy từ bước nạp Engine, có metadata dataset_version, dataset_fallback_used, engine_revision, feature_encoding ở API. Giữ ENGINE_VERSION 3.3.0-candidate để không phá contract cũ. Nhãn CSV-Explicit cho đường dẫn CSV chỉ định thủ công; V3-CSV-Fallback khi DAL fallback.
- Từ chối mục tiêu năng lượng vượt phạm vi guardrail tại tầng profile/engine, trước MILP; dùng ngưỡng bảo vệ sơ bộ đã tồn tại trong logic hội thoại, không phải xác nhận mục tiêu dinh dưỡng là an toàn. Chưa thay thế đánh giá chuyên gia, chưa kiểm định toàn bộ safety (đặc biệt nhóm trẻ vị thành niên, bệnh lý và dị nguyên chưa xác định).
- Gỡ xfail ca năng lượng quá thấp vì ca này đã pass. Giữ nguyên các test khác. Metadata benchmark không còn ghi cứng V3.
- Không sửa trọng số MILP, time decay, CBF scoring, candidate validator, pipeline TV2, model SVM.

## Cách bàn giao
1. TV4 giải nén bản V3.4 vào một thư mục dự phòng. Giải nén 5 file của bản vá vào thư mục gốc NutriBudget_AI giữ nguyên đường dẫn. Không chép đè DB, NLP, giao diện.
2. Dùng virtual environment sạch với requirements.txt của V3.4, không có PuLP. Mở CMD tại NutriBudget_AI_Backend:
   python test_tv1_v4_compat.py
   python test_candidate.py
   python test_candidate_api.py
   python test_engine.py
3. Từ thư mục gốc NutriBudget_AI chạy:
   python -m pytest tests -q
   node tests/frontend/test_api_logic.js
4. Lưu trước evaluation/results/ cũ sang thư mục riêng (benchmark sẽ ghi đè); chạy:
   python evaluation/run_evaluation.py
5. /health cần có dataset_version V4-SQLite, dataset_fallback_used false, encoded_features 119, engine_revision tv1-v4-compat-rc1, nlp_engine hybrid:nlp_v2 và SciPy-HiGHS. Chạy lại demo 4 luồng thật. Chỉ nghiệm thu khi các số liệu khớp và toàn bộ test vượt qua.

## Audit xác nhận trực tiếp
- V3.3.1 (1) và (2) trùng hash SHA256; bản V3.4 mới nhất.
- SQLite V4 trong app giống từng byte với DB TV2 bàn giao và DB release; CSV V3 giống từng byte. Alias CSV của TV3 và TV2 giống nhau.
- TV2: 26 bảng, 8 view, 36 FK, PRAGMA integrity_check OK, foreign_key_check 0, 202 alias, DAL 7/7, parity 177 IDs và 30 cột (chuỗi đa trị so theo tập). 95 món chưa xác định dị nguyên, giá ước tính; chưa nâng quy mô hay xác minh nguồn từng món.
- NLP: SVM joblib V1 và V2 giống từng byte; V2 cập nhật từ điển và luật, không huấn luyện lại. Bộ 82 câu của TV4 đã dùng trong xây luật, không được dùng để tuyên bố độ chính xác tổng quát. Smoke 12 câu mới tự soạn: intent/slot đúng 11/12, lỗi "Chào buổi sáng nhé" -> recommend breakfast. Chưa phải test đại diện, chưa kiểm tra mọi entity. V3.4 sửa hai lỗi cũ "Xin chào" và "Tối ưu thực đơn" mặc định dinner. "Thèm phở bò" được parse sang món khác trong kho; đề nghị hỏi lại nếu tên không khớp.
- Tích hợp: kiểm thử Engine 16/16, API 7/7, test_engine đạt, frontend Node 12/12. Test mới exact CBF parity, nguồn API, guard 6 action đều đạt. Python 3.12, scipy 1.17.0, sklearn 1.8.0 (artifact train 1.6.1, cảnh báo khác phiên bản); cần nghiệm thu với requirements đã ghim.
- Gói V3.4 báo 102 pass + 1 xfail và benchmark 500/500, chưa xác minh đầy đủ độc lập; không gán số đó cho RC1. Không có pytest trong môi trường audit. Chưa chạy trình duyệt/Render trực tiếp.
- Lỗi khác cần xử lý: demo khách có bữa sáng mẫu (TV4), API mặc định default_session chưa được bỏ hoàn toàn (TV4, nguy cơ trộn phiên nếu gọi thiếu id); DAL fallback hiện chỉ khi DB thiếu, không khi DB lỗi cấu trúc (TV2). 95 món thiếu nhãn dị nguyên: không được cam kết an toàn; ưu tiên kiểm tra chính sách lọc và cảnh báo khi có dị ứng. Không tự gán nhãn.

## Timeline cập nhật
- 20–21/12: interface, kiến trúc, audit và dữ liệu nền đã có đầu ra; V3.3 candidate và model SVM NLP baseline đã có.
- 22–23/12: TV1 thực nghiệm CBF/MILP/validator, engine; TV2 DAL/pipeline; TV3 SVM/entity; TV4 V3.3.1 tích hợp. 
- 24/12: V3.4 tích hợp SQLite + hybrid NLP. TV1 sửa 3 lỗi, kiểm thử mục tiêu và CBF parity. TV2 duyệt dữ liệu/nguồn và hạn chế. TV3 kiểm thử câu mới độc lập và làm rõ unmatched food; TV4 tích hợp patch, sửa demo, thử deployment.
- 25/12: chốt 1 bản release sau kiểm thử toàn hệ thống, chạy benchmark 500 với phiên bản/nguồn/solver mới. Không xem CBF V3 120 chiều hay benchmark trước đây như số liệu của RC1.
- 26/12: đóng băng, ghi kết quả thật, báo cáo, Data Dictionary, notebook tái lập (cập nhật assertion 119 chỉ cho encoding mới). Dừng mở rộng tính năng.
- 27/12: slide, demo dự phòng, phân công phản biện.
- 28/12: vòng loại dự kiến theo kế hoạch cũ; xác nhận lịch chính thức.
