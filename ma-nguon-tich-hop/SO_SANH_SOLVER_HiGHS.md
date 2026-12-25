# Bảng so sánh sau khi chốt SciPy-HiGHS (21/12/2026)

Thay đổi duy nhất: bỏ dòng `pulp==2.9.0` khỏi `NutriBudget_AI_Backend/requirements.txt`. Engine V3.3 của TV1 giữ nguyên; engine tự chọn HiGHS khi không có `pulp`.
Môi trường test: cài mới từ `requirements.txt` (không có pulp), Python 3.13. `/health` trả `"solver_backend": "SciPy-HiGHS"`.

## Kết quả
| Hạng mục | V3.2 + CBC | V3.2 + HiGHS | V3.3 + CBC | **V3.3 + HiGHS (bản chốt)** |
|---|---|---|---|---|
| 20 ca hồi quy cũ (`test_regression.py`) | 20/20 | 20/20 | 17/20 | **17/20** |
| Test tích hợp TV4 | – | 27 đạt + 3 xfail | – | **30 đạt + 2 xfail** (32 ca) |
| Test engine TV1 (16 ca) / API TV1 (7 ca) | – | – | 16/16 · 7/7 | **16/16 · 7/7** |
| Benchmark 500 ca – Overall | 498/500 (99,6%) | 498/500 (99,6%) | 495/500 (99,0%) | **495/500 (99,0%)** |
| Intent accuracy (130 câu chat) | 98,46% | 98,46% | 98,46% | **98,46%** |
| Safety guardrail | 100% | 100% | 100% | **100%** |
| Adaptive MILP – CSR / vi phạm ngân sách / dị ứng | 100% / 0% / 0% | 100% / 0% / 0% | 100% / 0% / 0% | **100% / 0% / 0%** |
| Hybrid đầy đủ – P95 độ trễ | 612 ms | 572 ms | 625 ms | **601 ms** |
| Baseline "Standard MILP V1 (Cost-Only)" – CSR | 73,38% | 58,36% | 38,23% | **24,91%** |

Tốc độ đo riêng trên engine V3.3 (22 yêu cầu × 3 lần, trung vị): lịch 7 ngày **1,9 s** (CBC 2,8 s); đổi món **0,26 s** (CBC 0,44 s); tạo thực đơn **0,22 s** (CBC 0,23 s); chậm nhất 0,5 s (CBC 1,2 s).

## Cần lưu ý
- 5 ca benchmark hỏng với V3.3 + HiGHS giống hệt V3.3 + CBC: NB-0264 và NB-0274 (NLU, có từ V3.2); NB-0386, NB-0398 (đổi bữa phụ sang trái cây) và NB-0450 (2 ngày rồi đổi bữa sáng) do bộ kiểm định V3.3. 3 ca hồi quy hỏng (test_06, 13, 17) cũng cùng nguyên nhân. Đổi solver không gây thêm lỗi.
- Cột baseline "Standard MILP V1 (Cost-Only)" thay đổi mạnh theo solver vì mô hình chỉ tối ưu chi phí, có rất nhiều thực đơn rẻ ngang nhau, và mỗi solver chọn một thực đơn khác. Khi đưa số này vào báo cáo cần ghi rõ solver và phiên bản engine.
- Cả hai solver đều cho thực đơn tối ưu với cùng tổng tiền, nhưng 14/22 ca chọn món khác nhau. Từ nay số liệu báo cáo phải chạy bằng HiGHS để khớp với app.
- Máy nào vẫn còn cài `pulp` (ví dụ `.venv` cũ) thì engine sẽ tự chạy CBC. Test `test_solver_is_highs` sẽ báo lỗi để phát hiện; khi đó chạy `pip uninstall pulp`.
- Kết quả benchmark lưu sẵn trong `evaluation/results/` (bản V3.2 gốc) **không bị ghi đè**. Kết quả chạy lại nằm ở `evaluation/rerun_21-12/`.
