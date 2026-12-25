# Kết quả kiểm thử V3.4.3 (25/12/2026)

Bản V3.4.3 chính thức = bản V3.4.3 đầu tiên + bỏ bữa sáng mẫu + bỏ phiên chung. Python 3.11 với thư viện trong `requirements.txt`, SciPy-HiGHS, máy Linux. **Chưa chạy trên Render và chưa chạy trên Windows.**

| Phép thử | V3.4.3 bản đầu tiên | V3.4.3 chính thức |
|---|---|---|
| pytest | 239/239 | 249/249 (thêm 10 test về mã phiên) |
| Benchmark | 500/500 | 500/500 |
| Script của TV1 (`test_candidate`, `_api`, `test_engine`, `test_tv1_v4_compat`) | đạt | 16/16, 7/7, đạt, đạt |
| Test logic giao diện (Node) | 12 dòng PASS | 13 dòng PASS |

## Thử trên Chrome thật
| Trường hợp | Kết quả |
|---|---|
| Khách mới | Nhật ký trống, đã chi 0đ, chat gửi lên không kèm bữa đã ăn |
| Khách có dữ liệu từ bản đầu tiên (có "Bánh mỳ pate" mẫu) | Bữa mẫu tự mất, còn lại như trên |

Cả hai lần chat đều trả 200 và không có lỗi JavaScript.

## Phiên riêng
Hai người gọi `/chat` không kèm mã phiên nhận hai mã khác nhau; dị ứng và ngân sách của người thứ nhất không sang người thứ hai. Gửi lại mã được cấp thì cuộc trò chuyện tiếp tục đúng.

40 kịch bản hội thoại của TV3 nằm trong bộ pytest và các test này vẫn đạt. Bảng điểm hội thoại dưới đây đo ở bản V3.4.3 đầu tiên và chưa chấm lại, vì hai chỗ sửa không đụng tới phần hiểu câu.

## Điểm hội thoại
| Phép thử | V3.4.2 | V3.4.3 |
|---|---|---|
| 40 kịch bản của TV3: lượt đạt | 52/93 (32 sai, 9 bị chặn) | 82/93 (11 sai) |
| 40 kịch bản của TV3: kịch bản đạt trọn | 13/40 | 29/40 |
| 20 kịch bản TV4 viết sau khi sửa: lượt đạt | 32/56 | 55/56 |

## Cách chấm
TV3 không gửi kèm bộ chấm, nên TV4 viết lại (`tests/conversation/judge.py`). Chạy trên log gốc của TV3, bộ chấm này khớp nhãn của TV3 ở 186/186 lượt.

## 11 lượt còn tính là sai
Đều là lượt đổi một bữa mà bữa khác cũng thay đổi (CONV_01, 04, 05, 06, 07, 08, 09, 10, 13, 15, 40). App đổi đúng bữa được yêu cầu, nhưng không có món nào giữ nguyên được mọi bữa khác mà vẫn đạt mức năng lượng, đạm, tinh bột, chất béo của engine. App chỉnh thêm bữa khác và nói rõ bữa nào. Muốn các lượt này đạt thì phải nới ràng buộc dinh dưỡng, việc này do TV1 quyết định.

## SVM V3 so với V2
Trong app V3.4.3, hai mô hình cho kết quả bằng nhau ở 40 kịch bản (82/93). Mức tăng hội thoại đến từ phần sửa ngữ cảnh, không phải từ SVM. SVM V3 tốt hơn ở câu đơn: 175/200 so với 157/200 khi chạy cùng luật.

Các con số trên là điểm trên câu nhóm tự soạn, không phải độ chính xác với người dùng thật. 40 kịch bản của TV3 đã được dùng để sửa lỗi nên không còn là bộ kiểm thử độc lập. 20 kịch bản của TV4 do chính người sửa viết. Một lượt trong đó không đổi được món vì thiếu 5.000đ, và 2 lượt không chấm.
