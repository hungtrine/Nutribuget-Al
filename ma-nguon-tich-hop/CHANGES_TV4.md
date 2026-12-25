# Thay đổi phần TV4 so với bản V3.2 gốc (theo Interface Contract V1.0)

Không sửa engine, NLP hay dữ liệu. Chỉ sửa frontend (`nutribudget-chatbot/js`) và thêm test.

| # | Việc | File | Nội dung |
|---|------|------|----------|
| 1 | Session riêng | `app.js`, `api.js` | Mỗi cuộc trò chuyện có mã `nb-<UUID ngẫu nhiên>` lưu cùng cuộc trò chuyện. Bỏ `guest_demo::s1` và fallback `default_session` (thiếu mã thì báo lỗi, không gửi). Khi "Xóa chat": reset phiên cũ trên server, chuyển sang mã mới, báo lỗi nếu reset thất bại. |
| 2 | feasible thật | `api.js`, `app.js`, `menu.js` | Hàm `assessPlanStatus`/`assessMealCard`: chỉ "Đạt yêu cầu" khi engine `feasible`, `validation.all_pass`, `commit_guard.verified` (có kiểm tra món) và tổng tiền ≤ ngân sách. Bỏ `feasible: true` cố định. Thẻ chat có cảnh báo "phương án tham khảo"; thẻ thực đơn hiện Đạt / Chưa đạt / Vượt ngân sách. Chặn cả trường hợp tier 3 vượt ngân sách ở phía UI. |
| 3 | Bỏ tự sinh thực đơn | `config.js`, `app.js`, `header.js` | `ALLOW_OFFLINE_DEMO: false`. Khi không có server: không chạy bộ giải JS, không đổi món ngẫu nhiên, hiện thông báo rõ. Khi mở trang thì chờ server thức dậy tối đa 90 giây. Timeout của `/chat` và `/recommend` tăng lên 30 giây. Nếu bật lại offline demo thì kết quả được gắn nhãn "Demo offline – không phải kết quả MILP". Đổi món dùng nguyên thực đơn cả ngày do backend kiểm tra, không tự cộng tiền ở frontend. |
| 4 | Lỗi 400/422 | `api.js` | `formatApiError`: chuyển 422 dạng mảng thành câu tiếng Việt (vd. "Ngân sách phải lớn hơn 0."); 400 KeyError `'food_id'` → "Yêu cầu còn thiếu thông tin: Món ăn."; lỗi mạng hoặc timeout → báo máy chủ chưa sẵn sàng. |
| 5 | Test | `tests/test_integration_tv4.py`, `tests/frontend/` | 30 test pytest: smoke, 4 luồng qua `/recommend` và `/chat`, 422/400/404, session tách biệt + reset, ngân sách thấp. 3 lỗi đã biết của TV1/TV3 đánh dấu `xfail(strict=True)`. Thêm test logic frontend bằng Node (10 kiểm tra). |

## Kết quả chạy
- `pytest tests/` → 47 passed, 3 xfailed (20 test cũ + 30 test mới, trong đó 3 xfail).
- `node tests/frontend/test_api_logic.js` → 10/10 PASS.
- Chạy trình duyệt thật (Chrome headless, 2 khách cùng lúc): 2 mã phiên khác nhau; 20k hiện "Vượt ngân sách" kèm cảnh báo; 80k hiện "Đạt yêu cầu"; tắt server → bot báo chưa kết nối, không tự tạo thực đơn.

## 3 lỗi đã biết, cần người khác sửa (test đang xfail)
- TV1: mutate tier 3 trả `feasible=True` khi vượt ngân sách (đổi bữa tối với ngân sách 45k → tổng 98k).
- TV1: `/recommend` chạy với `calories_target: 800`, chưa chặn mục tiêu nguy hiểm.
- TV3: `/nlu/parse "Tối ưu thực đơn với 80000 đồng"` trả `meal: "dinner"`.

## Chưa làm (P1 trong danh sách)
Lưu session báo lỗi (`session_saved`), bỏ giới hạn tuổi 18–29 ở UI, Quick Feedback "Đã ăn" ghi sự kiện tiêu thụ, hiển thị `alternative_plan` có nút chấp nhận riêng. Backend vẫn còn fallback `default_session` trong `dialogue_manager.py`; muốn bắt buộc session_id ở API thì cần báo TV1 vì làm đổi hành vi API.

## Cập nhật 21/12 tối: tích hợp Engine V3.3 Candidate (TV1)
- Thay `NutriBudget_AI_Backend/nutribudget_engine.py` bằng V3.3 Candidate. Thêm `test_candidate.py`, `test_candidate_api.py`, `README_ENGINE_V3.3.md` của TV1 vào backend. Engine V3.2 cũ lưu ở `backup_engine_v3.2/` để khôi phục nhanh.
- `main.py`: phiên bản trong Swagger `/docs` lấy theo `engine.ENGINE_VERSION`, không còn ghi cứng 3.2.0.
- Frontend đọc thêm `candidate_validation.verified` (nếu có) khi đánh giá đạt/không đạt; tương thích cả V3.2.
- Test: lỗi tier 3 đã được V3.3 sửa nên bỏ xfail và chuyển thành test thường; thêm test thống nhất phiên bản.
- Kết quả và 3 ca hồi quy hỏng: xem `BAO_CAO_tich_hop_V3.3.md`. Log benchmark chạy lại: `evaluation/rerun_21-12/`.

## Cập nhật: chốt solver SciPy-HiGHS
- Bỏ `pulp==2.9.0` khỏi `NutriBudget_AI_Backend/requirements.txt` (không sửa engine).
- Thêm test `test_solver_is_highs` trong `tests/test_integration_tv4.py`.
- Kết quả và bảng so sánh: `SO_SANH_SOLVER_HiGHS.md`; log benchmark: `evaluation/rerun_21-12/`.

## 23/12: bản chốt V3.3
- Nền: `NutriBudget_AI_V3.3_validator_fix.zip` (TV1, TV3 đã duyệt). **Không sửa** engine, NLU, dialogue_manager.
- `app.js`: khi yêu cầu đổi bữa hoặc thèm món bị từ chối, phương án tham khảo chỉ hiện trong chat, không còn ghi đè thực đơn đang dùng ở ngăn trái.
- `api.js`, `app.js`: lịch nhiều ngày đã đạt kiểm định không còn bị gắn nhãn sai "Chưa đạt yêu cầu" (thêm `assessMultidayCard`).
- `app.js`: chat ngay khi vừa mở trang thì thực đơn khởi tạo không còn ghi đè kết quả mới hơn.
- `test_engine.py`: script cũ hỏng từ khi lên V3.3 vì còn đòi "đạt" ở 90k và 50k; viết lại theo hành vi đã duyệt (từ chối và giữ nguyên, đủ tiền thì đổi thật).
- `requirements.txt`: ghim `scipy==1.17.1`, `pytest==9.2.0` đúng phiên bản đã test. `render.yaml`: thêm `MALLOC_ARENA_MAX=2` để giảm bộ nhớ.
- Bỏ thư mục `backup_engine_v3.2/` (vẫn còn trong các zip trước).

## 23/12: V3.3.1, sửa lỗi đổi bữa
- `dialogue_manager.py` (`get_or_load_session`): khi thực đơn giao diện gửi lên khác bản lưu trong phiên (vd. vừa đổi món bằng nút), chat dùng thực đơn đang hiển thị. Trước đó món vừa đổi bị mất ở lượt chat sau. Thực đơn có món ngoài tập V3 hoặc sai định dạng bị bỏ qua. Món ghim không còn trong thực đơn thì được bỏ ghim.
- Thêm `tests/test_displayed_menu_sync.py` (3 test). Engine (TV1) và NLU (TV3) không đổi.
- Quay lui: dùng `NutriBudget_AI_V3.3_final_deploy.zip`.

## 24/12: V3.4, ghép NLP của TV3 và dữ liệu SQLite V4 của TV2
- **`nlu_adapter.py` (mới):** chạy NLP cùng `nlu_parser.py`. Bộ cũ vẫn lo dị ứng, món ghét, nhiều ngày, đổi bữa; NLP sửa ý định, món, bữa, số tiền. NLP lỗi hoặc thiếu file thì tự quay về bộ cũ.
- **`nlp_v1/`:** đúng file TV3 gửi. **`nlp_v2/` (đang dùng):** thêm 21 alias của TV2 và biến thể chính tả (mì/mỳ, heo/lợn, đậu hũ/đậu phụ), thêm luật cho nhiều kiểu câu, đọc "7 chục", "1 trăm nghìn". Mô hình SVM giữ nguyên của TV3, chưa huấn luyện lại.
- **`dialogue_manager.py`:** chào hỏi hoặc câu ngoài phạm vi thì trả lời, không lập thực đơn; hỏi giá/calo một món thì trả số trong dữ liệu; "đổi món" không nói bữa nào thì hỏi lại; "đừng lên thực đơn" thì không lập; món đã ăn kể trong chat được cộng với nhật ký. Phản hồi có thêm `session_saved`.
- **`nutribudget_engine.py` (TV1), chỉ hàm `initialize_engine`:** đọc món qua `data_access.load_food_catalog()` của TV2 thay cho CSV. Thuật toán không đổi. **Cần TV1 xem lại.**
- **`main.py`:** `/health` có thêm `nlp_engine`, `dataset_fallback_used`; `dataset_version` lấy theo nguồn thật.
- **Giao diện:** gửi đúng tuổi người dùng (trước đó bị ép về 18–29); báo khi máy chủ không lưu được phiên.
- **Test:** thêm `tests/test_nlp.py`, `tests/test_data_v4.py`; lỗi "tối ưu thực đơn" thành bữa tối đã sửa nên bỏ xfail.
- **Chưa làm:** nút chấp nhận riêng cho `alternative_plan`; chặn `calories_target` 800 ở `/recommend` (TV1).

## 24/12: V3.4.1, khai dị ứng thì không gợi ý món chưa rõ dị nguyên
Theo bảng phân công TV4 mục C. Không khai dị ứng thì app chạy như V3.4.
- **`allergy_guard.py` (mới):** `/recommend` và `/chat` đều gọi engine qua đây.
  - Có khai dị ứng thì luôn bật cờ `strict_allergen` có sẵn của engine, loại 95 món nhãn "Chưa xác định". Client gửi `strict_allergen: false` cũng không tắt được.
  - Dị ứng ngoài 7 nhóm nhãn của dữ liệu (vd. hạt điều, thịt gà, dâu tây) thì từ chối và nói lý do, vì không có nhãn để kiểm tra.
  - Đổi một bữa: bữa khác đang có món không đạt cũng được chọn lại, và app nói rõ đã thay món nào.
  - Soi lại kết quả engine lần nữa. Thực đơn đạt vẫn kèm câu "nhãn có thể chưa đủ, nên hỏi quán", không khẳng định an toàn.
  - Dị ứng sữa: loại thêm "Ngô chiên" (nguyên liệu có bơ, nhãn không ghi sữa).
- **Đọc câu khai dị ứng (`nlu_adapter.py`):** V3.4 hiểu "không dị ứng gì" thành có dị ứng, và "dị ứng trứng và hạt điều" thì bỏ sót hạt điều. Nay đọc đúng; nói "dị ứng" mà không rõ với gì thì hỏi lại; "mình không dị ứng X" thì bỏ X khỏi danh sách.
- **`dialogue_manager.py`:** nhớ dị ứng ngay cả ở câu bị từ chối ("dị ứng hải sản nhưng lên món tôm"); dị ứng sửa ở hồ sơ có tác dụng với cuộc chat đang mở; thực đơn cũ còn món không đạt thì nhắc.
- **Giao diện:** dị ứng khai trong chat được chép vào hồ sơ, nên nút "Đổi món" và "Tối ưu" cũng áp dụng (V3.4 thì không). Ô "Loại cả món chưa xác định" luôn bật.
- **`nutribudget_engine.py` (TV1), 1 điều kiện trong `verify_candidate_plan`:** bỏ qua món đã ăn khi kiểm tra ràng buộc cá nhân, giống `validate_meal_plan`. Không sửa thì ai lỡ ăn món chưa rõ dị nguyên sẽ không tính lại được các bữa sau. **Cần TV1 xem lại.**
- **Test:** thêm `tests/test_allergy_guard.py` (60 test).

## 24/12: V3.4.2, ghép bản vá RC1 của TV1
- **Cách ghép:** RC1 làm trên V3.4 nên chưa có phần chặn dị ứng của V3.4.1. Ghép 3 chiều (V3.4 / RC1 / V3.4.1), không chép đè; không có xung đột. Giữ đủ thay đổi của cả hai bên.
- **Từ TV1 (giữ nguyên):** mã hóa CBF không phụ thuộc thứ tự dữ liệu, sắp món theo `food_id`, metadata nguồn dữ liệu ở API, từ chối mục tiêu dưới 1.200 hoặc trên 5.000 kcal, benchmark ghi đúng nguồn, bỏ xfail 800 kcal, thêm `test_tv1_v4_compat.py`.
- **`dialogue_manager.py` (TV4), sửa lỗi phát sinh:** với riêng RC1, hỏi "800 kcal" trong chat trả lỗi 400 và mục tiêu sai vẫn nằm trong phiên, nên câu sau ("lên thực đơn 80k") cũng lỗi. Nay chat giải thích, không lưu mục tiêu đó và câu sau chạy bình thường. Phiên cũ đang lưu mục tiêu sai cũng tự gỡ. "Tôi đã ăn 800 kcal, tính lại" không còn bị hiểu thành mục tiêu cả ngày.
- **Giao diện:** ô kcal ở Hồ sơ nhận 1.200–5.000 (trước là từ 1.000).
- **Test:** thêm `tests/test_rc1_merge.py` (10 test).
- **Cần TV1 xem lại:** 1 điều kiện TV4 đã sửa trong `verify_candidate_plan` ở V3.4.1 (bỏ qua món đã ăn). RC1 chưa có dòng này.
- **Chưa làm:** nhật ký mẫu của tài khoản khách có sẵn bữa sáng; API vẫn nhận `default_session` khi client không gửi mã phiên.
- Quay lui: dùng `NutriBudget_AI_V3.4.1_deploy.zip`.

## 25/12: V3.4.3 bản đầu tiên, SVM V3 của TV3 và hội thoại nhiều lượt
- **`nlp_v3/` (đang dùng):** mô hình `intent_svm_v3.joblib` của TV3, giữ luật và từ điển của `nlp_v2/`. Quay về: `NLP_MODEL_DIR=nlp_v2`.
- **`chat_context.py` (mới):** hiểu câu theo thực đơn đang có và lượt ngay trước.
  - "Bữa sáng ấy" là trả lời cho câu app vừa hỏi; "đổi món đó" là món vừa hỏi tới; "tối đổi, sáng với trưa giữ nguyên" chỉ đổi bữa tối.
  - "Giữ menu này", "chưa muốn đổi" thì không làm gì. Hỏi "bữa tối có món gì", "món này có đậu phộng không", "ngân sách của mình bao nhiêu" thì trả lời, không lập lại thực đơn.
  - Hỏi dị nguyên thì chỉ nói lại nhãn; món "Chưa xác định" thì nói rõ là không khẳng định được.
- **`slot_swap.py` (mới):** đổi một bữa thì tìm trước phương án giữ nguyên mọi bữa khác. Trước đây engine tự thêm bữa phụ mà app vẫn nói "giữ nguyên các bữa còn lại". Khi buộc phải chỉnh bữa khác cho đủ chất, app nói rõ bữa nào, món nào.
- **`dialogue_manager.py`:**
  - Đổi ngân sách ("giảm xuống 70k nha") áp dụng ngay lên thực đơn đang có. Còn đủ tiền thì giữ món, không đủ thì tính lại.
  - Món đã ăn được nhớ qua các lượt trong ngày. "Ăn cơm sườn mất 30k" không còn bị hiểu thành ngân sách 30k; "sáng ăn hết 30k" được trừ vào ngân sách.
  - "Lên menu", "xếp giúp các bữa" lập được thực đơn; "có bữa phụ" thì thực đơn có bữa phụ.
- **Sửa lỗi hồ sơ:** "món trưa không thích lắm, đổi sang ..." từng ghi cả cụm sau vào danh sách món không thích.
- **`allergy_guard.py`:** `process_request` nhận thêm tham số `run` để đường đổi bữa mới vẫn qua đủ lớp chặn dị ứng.
- **Không sửa** `nutribudget_engine.py` (TV1), `data_access.py` và dữ liệu (TV2).
- **Test:** thêm `tests/test_conversation.py` (66 test) và `tests/conversation/` (40 kịch bản của TV3, 20 kịch bản của TV4, bộ chấm).
- **Chưa làm:** đổi hai bữa trong một câu (app đổi bữa đầu và nhắc nhắn tiếp); câu than chung chung như "bữa sáng ngán quá" vẫn lập lại thực đơn; hai việc treo ở V3.4.2.
- Quay lui: dùng `NutriBudget_AI_V3.4.2_deploy.zip`.

## 25/12: V3.4.3 bản chính thức, hai lỗi TV1 nhắc TV4
- **Bữa sáng mẫu (`js/app.js`):** nhật ký của tài khoản mới (khách và tài khoản đăng ký) nay trống. Trước đây app ghi sẵn một "Bánh mỳ pate" là món đã ăn hôm nay, nên tiền còn lại, năng lượng và thực đơn tính lại đều bị lệch. Trình duyệt đã dùng bản cũ: app tự bỏ bữa mẫu đó khi mở lại, trừ khi người dùng đã sửa nó.
- **Phiên chung (`session_store.py`, `schemas_api.py`, `dialogue_manager.py`, `main.py`):**
  - `POST /chat` thiếu `session_id` (hoặc rỗng, hoặc gửi `default_session`) thì máy chủ cấp một mã riêng và trả về ở `session_id`. Muốn chat tiếp thì gửi lại mã đó. Không gửi lại thì mỗi câu là một cuộc trò chuyện mới.
  - `POST /session/reset` bắt buộc có mã phiên riêng, thiếu thì trả 422.
  - Giao diện, script của TV1 và benchmark đều đã gửi mã phiên nên không đổi gì.
- **`DEPLOY.md`:** sửa lệnh `git pull` (lệnh cũ báo lỗi khi gộp với repo của nhóm) và số test kỳ vọng.
- **Không sửa** engine (TV1), dữ liệu (TV2), NLP (TV3).
- **Test:** thêm 10 test pytest và 1 test giao diện.
- **Chưa làm:** mục "Thực đơn đã lưu" vẫn có sẵn một thực đơn mẫu (76.000đ, 1.980 kcal). Mục này chỉ hiển thị, không ảnh hưởng tính toán.
- Quay lui: dùng `NutriBudget_AI_V3.4.3_cu_deploy.zip` (bản V3.4.3 đầu tiên, chưa có hai chỗ sửa này).

## 25/12: sửa lỗi TV4 sau khi deploy thử
- **"Tối ưu lại thực đơn" thiếu bữa tối (`nlu_adapter.py`):** chữ "Tối" trong "Tối ưu" bị đọc thành bữa tối, nên app tưởng người dùng bỏ bữa tối. Nay chỉ bỏ bữa tối khi câu thật sự nói tới bữa tối.
- **Cảnh báo bệnh lý (`health_guard.py`, mới):** nhắc tới tiểu đường, huyết áp, gút, thận, tim mạch, mỡ máu, gan, dạ dày, ung thư hoặc thai kỳ thì app giải thích giới hạn và chưa lập thực đơn. Các thực đơn lập trong chat sau đó của phiên này kèm lời nhắc. Nút "Tối ưu thực đơn" ở ngăn trái gọi thẳng `/recommend` nên chưa có lời nhắc này.
- **Hỏi giá/calo theo tên chung (`nlu_adapter.py`):** "phở bò bao nhiêu calo" liệt kê các món gần giống có trong dữ liệu.
- **Giao diện:** chờ `/chat` và `/recommend` tối đa 90 giây (trước là 30) vì gói Render miễn phí chậm khi nhiều người dùng; sửa nhãn "MILP + CBC" thành "MILP + HiGHS".
- **Nút tên tài khoản ở góc phải (`index.html`, `header.js`, `header.css`):** trước chỉ là chữ, bấm không có gì và "Khách trải nghiệm" bị cắt. Nay hiện đủ tên, bấm thì mở trang Hồ sơ & Khẩu vị.
- **Xin món hải sản khi đã khai dị ứng tôm (`nlu_adapter.py`, `allergy_guard.py`, `dialogue_manager.py`):** "món có hải sản" từng bị bỏ qua, app lập thực đơn chung mà không nói gì. Nay app giải thích: dữ liệu chỉ có nhãn chung "Hải sản / Cá", không tách tôm, cua, cá, mực, nên không gợi ý. Không khai dị ứng thì thực đơn có món hải sản.
- **"Món có thịt bò", "món có trứng" (`nlu_adapter.py`):** nay xếp đúng món có nguyên liệu đó, trước đây ra thực đơn chung.
- **`render.yaml`:** thêm `buildFilter`. Trước đây chỉ sửa giao diện thì Render không tự deploy, vì `rootDir` là thư mục backend.
- **Còn lỗi:** "thực đơn không hải sản", "bớt hải sản" vẫn có thể ra món hải sản; "ăn hải sản bị ngứa" chưa được hiểu là dị ứng.
- **Test:** thêm `tests/test_tv4_fixes_2512.py` (93 test). Toàn bộ 342/342 đạt trên Windows, Python 3.13; benchmark 500/500 (chạy chia 6 phần). Chưa chạy lại test giao diện bằng Node vì máy không có Node.
- **Không sửa** engine (TV1), dữ liệu (TV2), mô hình NLP (TV3).
