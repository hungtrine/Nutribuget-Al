# NLP Pipeline V2 (TV4, phát triển từ V1 của TV3)

- `nlp_pipeline.nlp_pipeline(text)` trả các khóa như V1, thêm `spent_so_far`, `from_food_id`, `to_food_id`.
- `build_dictionary.py` tạo `entity_dictionary.json` từ từ điển V1 và các file alias của TV2 trong `data/`. Khi TV2 gửi alias mới: chép đè file CSV rồi chạy `python build_dictionary.py`.
- `intent_svm_v2.joblib` là mô hình V1, **chưa huấn luyện lại**. Muốn huấn luyện lại cần tập câu có nhãn (1.100 câu) của TV3.
- `danh_gia/`: 82 câu có nhãn và script đo. Câu do TV4 tự soạn và đã dùng khi viết luật, nên điểm trên bộ này cao hơn thực tế.
- Từ đơn không dấu như "tao", "le", "dao" chỉ được hiểu là món khi đứng ngay sau "an", để "tạo thực đơn" không bị hiểu thành "táo".
