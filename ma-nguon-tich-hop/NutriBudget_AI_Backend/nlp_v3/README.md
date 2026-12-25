# NLP Pipeline V3

- `intent_svm_v3.joblib` và `model_metadata.json`: mô hình TV3 huấn luyện lại (3.000 câu, `NLP_Improved_Results.zip`), giữ nguyên file.
- Luật, từ điển và `build_dictionary.py`: của V2 (TV4), không đổi.
- Quay về mô hình cũ: đặt biến môi trường `NLP_MODEL_DIR=nlp_v2`.

| Bộ câu | SVM V2 | SVM V3 | V2 + luật | V3 + luật |
|---|---|---|---|---|
| 200 câu giữ riêng của TV3 | 143 | 177 | 157 | 175 |
| 82 câu của TV4 (đã dùng khi viết luật) | 68 | 74 | 82 | 82 |

App dùng cột "V3 + luật". Luật quyết định 142/200 câu, nên mức tăng trong app nhỏ hơn mức tăng của riêng SVM.
