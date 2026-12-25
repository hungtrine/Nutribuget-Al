# NutriBudget AI — Recommendation Engine V3.3 Candidate
## Bàn giao TV1 → TV4
Nền tảng: Chặng B2 Final V3.2, dataset CSV V3 177 món/120 đặc trưng. Không chứa dữ liệu món ăn, môi trường .venv, thông tin phiên hội thoại hay API key.

### Nội dung
- nutribudget_engine.py: engine dự kiến thay thế V3.2 trong bản sao thử nghiệm.
- test_candidate.py: 16 ca kiểm thử engine thật, không dùng monkey patch.
- test_candidate_api.py: 7 ca smoke FastAPI, tạo và reset phiên thử riêng.

### Cách chạy
1. Giữ ZIP/chỗ làm V3.2 gốc. Sao chép cả dự án V3.2 sang thư mục thử mới (không dùng môi trường .venv sao chép qua máy khác). Đảm bảo 3 file trong gói này nằm trong NutriBudget_AI_Backend của bản sao, bên cạnh food_master_v3.csv và main.py.
2. Sao lưu engine V3.2 ở ngoài thư mục backend; thay engine trong bản sao bằng file cùng tên trong gói.
3. Dùng môi trường Python đang chạy backend; chạy: python test_candidate.py; python test_candidate_api.py.
4. Kiểm tra /health: engine_version 3.3.0-candidate. Chạy app với lệnh cũ. TV4 quyết định hợp nhất sau test đầy đủ; GET /docs của main.py cũ vẫn ghi version 3.2.0, vì chưa sửa main.py.
5. Nếu lỗi, giữ kết quả test và khôi phục engine V3.2 trong bản sao.

### Thay đổi
- CBF: latest feedback/food; chuẩn hóa UTC, bỏ thời gian sai/tương lai, giữ time decay và confidence scaling như notebook 06. Không thay đổi cách mã hóa đặc trưng, không tối ưu lại trọng số mặc định. Hàm build_adaptive_preference cũ vẫn để tương thích; đường chạy chính sử dụng calculate_adaptive_scores.
- Validator: bổ sung đối chiếu master (ID, khẩu phần, giá, macros), slot, constraints, chống lặp; kiểm tra action cụ thể. Nếu không hợp lệ: feasible=false, meal_plan=null, status=RejectedByValidator; trường candidate_validation là bổ sung. Chặn tier 3 vượt ngân sách tại process_request. Lời giải nới ngân sách không được coi là accepted. Không gộp cổng riêng này với Commit Guard cũ.
- Kiểm tra multiday bước đầu, chưa có bộ regression đầy đủ cho multiday, không bảo đảm fallback giống bản trước. Cổng nghiêm hơn có thể từ chối một số phương án relax chống lặp mà V3.2 trước đây cho phép.
- Candidate vẫn sử dụng CSV V3, chưa tích hợp SQLite V4; session, UI, NLP giữ nguyên. Chỉ dùng cho demo/kiểm thử có kiểm soát, không phát hành như hệ thống tư vấn sức khỏe; cần xác minh nguồn dinh dưỡng, dị ứng, giới hạn mục tiêu và bảo mật trước triển khai thực tế.

### Kết quả đã chạy trong bản sao cô lập
- Engine: 16/16 (8 ca dương 4 action, 8 ca biên; cả 4 action trả lời giải đúng trong 2 hồ sơ mô phỏng).
- API smoke: 7/7 (/health, /foods, /recommend, ngân sách không đủ, /chat, đọc/reset session).
- Solver: SciPy-HiGHS, môi trường hiện có. Chưa kiểm toàn bộ 20 regression cũ, chưa chạy lại benchmark 500, chưa kiểm CBC hoặc giao diện trình duyệt, chưa xác minh DB V4. Không lấy 99,6% của V3.2 hay 100% trên 16 ca làm số liệu tổng thể V3.3.
