# Báo cáo tích hợp Engine V3.3 Candidate vào backend (TV4 → TV1)

Ngày 21/12/2026. Bản thử: V3.2 + phần sửa TV4 + `nutribudget_engine.py` V3.3. Chạy trên Python 3.13, thử cả hai solver: PuLP-CBC (mặc định khi có cài `pulp`, như `requirements.txt` hiện tại) và SciPy-HiGHS (đã tắt pulp). Kết quả hai solver giống nhau.

## Kết quả
| Bộ test | V3.2 | V3.3 Candidate |
|---|---|---|
| `test_candidate.py` của TV1 (16 ca) | – | 16/16 |
| `test_candidate_api.py` của TV1 (7 ca) | – | 7/7 |
| `tests/test_integration_tv4.py` (31 ca) | bản trước: 27 đạt + 3 xfail (30 ca) | 29 đạt + 2 xfail (**lỗi tier 3 đã được sửa**) |
| `tests/test_regression.py` (20 ca hồi quy cũ) | 20/20 | **17/20** |
| Benchmark 500 ca (chạy lại hôm nay, CBC) | 498/500 (99,6%) | **495/500 (99,0%)** |

## 3 ca hồi quy cũ bị hỏng (do cổng kiểm định mới chặt hơn)
1. `test_06` và `test_17`: "Tôi đang muốn ăn hủ tiếu xào hải sản" → "muốn đổi bữa phụ từ sữa chua thành trái cây". V3.3 trả `RejectedByValidator` (mutation tier 3, `energy_pass`/`carbs_pass` không đạt). Người dùng nhận câu "chưa thể chấp nhận thực đơn" và không đổi được bữa phụ.
2. `test_13`: hồ sơ nam 20 tuổi, giảm cân, 50.000đ/ngày, "lên thực đơn 7 ngày". V3.3 từ chối **toàn bộ 7 ngày** (`no_breakfast_snack_duplicate_pass`). V3.2 vẫn trả được lịch 7 ngày.

Benchmark có thêm 3 ca hỏng mới: NB-0386 và NB-0398 (đổi bữa phụ sang trái cây) và NB-0450 ("lập 2 ngày 100k rồi đổi bữa sáng ngày 2" → 0 ngày). Đây là cùng một kiểu lỗi.

Ghi chú: cột "Standard MILP V1 (Cost-Only)" trong benchmark giảm CSR từ 73,38% xuống 38,23%. Đây là baseline đối chứng, không phải sản phẩm, nhưng con số trong báo cáo/slide sẽ thay đổi nên TV1 cần biết.

## Đề nghị TV1 quyết định
- Hai chức năng **đổi bữa** và **lịch nhiều ngày** có nên được nới (ví dụ thử lại tier 1/2 với ràng buộc nới có ghi chú, hoặc chỉ từ chối ngày bị lỗi thay vì cả lịch) hay chấp nhận từ chối? Nếu chấp nhận thì cần cập nhật lại 3 test hồi quy cũ và ghi vào báo cáo.
- `requirements.txt` có `pulp` nên khi deploy sẽ chạy **CBC chứ không phải HiGHS**. Nếu nhóm muốn thống nhất HiGHS như thực nghiệm thì cần bỏ `pulp` khỏi requirements hoặc thêm cờ chọn solver.

## Còn mở (chưa sửa ở V3.3)
- `/recommend` vẫn chạy với `calories_target: 800` (Contract §9).
- NLU vẫn ép `meal: "dinner"` (TV3).


## Cập nhật: nhóm chốt SciPy-HiGHS
Đã bỏ `pulp` khỏi requirements. Kết quả chạy lại bằng HiGHS xem `SO_SANH_SOLVER_HiGHS.md`: giống CBC về đạt/không đạt (17/20 hồi quy, 495/500 benchmark), nhanh hơn.
