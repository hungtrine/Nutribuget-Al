// Cấu hình trung tâm & bảng ánh xạ chuẩn hóa đồng bộ với FastAPI Backend (NutriBudget AI V3)
window.NBConfig = {
  STORAGE_KEYS: {
    USERS: "nutribudget_users_v1",
    REMEMBER: "nutribudget_remembered_v1",
    API_URL: "nutribudget_api_base_url_v1",
    ACCOUNT_PREFIX: "nutribudget_acc_",
  },

  DEFAULT_API_BASE_URL: "http://127.0.0.1:8000",

  // Chế độ Demo Offline: bộ giải JS chạy trên trình duyệt khi không có backend.
  // Contract V1.0: frontend không tự sinh thực đơn/giá/calo -> TẮT mặc định.
  // Chỉ bật (true) khi trình diễn không có mạng, và UI sẽ gắn nhãn "Demo offline".
  ALLOW_OFFLINE_DEMO: false,
  OFFLINE_MESSAGE:
    "Chưa kết nối được máy chủ NutriBudget nên mình chưa thể tạo thực đơn. Máy chủ có thể đang khởi động (khoảng 1 phút), bạn thử lại sau ít phút nhé.",

  DATASET_META: {
    version: "V3",
    nutritionSource: "Viện Dinh dưỡng Quốc gia (Bảng món ăn VN)",
    priceSource: "Ước tính từ WinMart & Bách Hóa Xanh (TP.HCM)",
    priceDate: "05/12/2026",
  },

  CATEGORIES_V3: [
    "Cơm / Xôi / Cháo",
    "Món mặn / Đạm",
    "Bún / Phở / Mì",
    "Bánh & Ăn sáng",
    "Canh / Súp",
    "Món xào",
    "Sữa & Chế phẩm",
    "Trái cây",
  ],

  ENERGY_REFERENCE: {
    male: { light: 2205, moderate: 2570, heavy: 2940 },
    female: { light: 1760, moderate: 2050, heavy: 2340 },
  },
  PROTEIN_MIN_REFERENCE: {
    male: 57,
    female: 49,
  },

  SLOT_TO_API_MEAL: {
    "Bữa sáng": "breakfast",
    "Bữa trưa": "lunch",
    "Bữa tối": "dinner",
    "Bữa phụ": "snack",
  },

  API_MEAL_TO_SLOT: {
    breakfast: "Bữa sáng",
    lunch: "Bữa trưa",
    dinner: "Bữa tối",
    snack: "Bữa phụ",
  },

  PRIORITY_LABELS: {
    max_saving: "Tiết kiệm tối đa",
    taste_first: "Ưu tiên khẩu vị",
    balanced: "Ăn uống cân bằng",
    diverse: "Ăn uống đa dạng",
  },

  // Ánh xạ tên gọi phổ biến của sinh viên sang từ khóa món có trong tập V3
  DISH_SYNONYMS: {
    "com tam": "com suon",
    "com suon bi cha": "com suon",
    "banh mi": "banh my",
    "mi quang": "my quang",
    "mi vit tiem": "my vit tiem",
    "mi van than": "my van than",
    "my y": "spaghetti",
    "mi y": "spaghetti",
    "bun bo hue": "bun bo gio heo",
    "trung op la": "xoi trung op la",
    "dau hu": "dau phu",
    "thit heo": "thit lon",
  },

  normalizeVi(str) {
    return String(str || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d")
      .replace(/[^a-z0-9\s]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  },

  _hasWordToken(words, tok) {
    if (!tok) return true;
    // Từ ngắn <= 3 ký tự (gà, cá, bò, phở, bún...) khớp nguyên từ để tránh nhầm "gà"->"gạo", "phở"->"phòng"
    if (tok.length <= 3) {
      return words.some((w) => w === tok);
    }
    return words.some((w) => w === tok || w.startsWith(tok));
  },

  // Chấm điểm độ khớp món ăn theo ranh giới từ (word-boundary), hỗ trợ tìm nhiều từ rời & không dấu
  scoreDishMatch(dish, rawQuery) {
    const qNorm = this.normalizeVi(rawQuery);
    if (!qNorm) return 0;

    const nameNorm = this.normalizeVi(dish.name || "");
    const nameWords = nameNorm.split(" ").filter(Boolean);
    const extraNorm = this.normalizeVi(
      `${(dish.ingredients || []).join(" ")} ${(dish.tasteTags || []).join(" ")}`
    );
    const allWords = nameWords.concat(extraNorm.split(" ").filter(Boolean));

    if (nameNorm === qNorm) return 100;
    const paddedName = ` ${nameNorm} `;
    if (paddedName.includes(` ${qNorm} `)) return 90;

    const tokens = qNorm.split(" ").filter(Boolean);
    if (tokens.every((t) => this._hasWordToken(nameWords, t))) return 80;
    if (tokens.every((t) => this._hasWordToken(allWords, t))) return 60;

    let expanded = qNorm;
    for (const [k, v] of Object.entries(this.DISH_SYNONYMS)) {
      if (expanded.includes(k)) expanded = expanded.replaceAll(k, v);
    }
    if (expanded !== qNorm) {
      const expTokens = expanded.split(" ").filter(Boolean);
      if (expTokens.every((t) => this._hasWordToken(nameWords, t))) return 75;
      if (expTokens.every((t) => this._hasWordToken(allWords, t))) return 55;
    }
    return 0;
  },

  matchesDishQuery(dish, rawQuery) {
    const qNorm = this.normalizeVi(rawQuery);
    if (!qNorm) return true;
    return this.scoreDishMatch(dish, qNorm) > 0;
  },

  mapGenderToApi(genderVi) {
    const g = String(genderVi || "").trim().toLowerCase();
    if (g === "nữ" || g === "nu" || g === "female") return "female";
    return "male";
  },

  mapActivityToApi(activityVi) {
    const a = String(activityVi || "").trim().toLowerCase();
    if (a.includes("ít") || a.includes("nhẹ") || a === "light") return "light";
    if (a.includes("cao") || a.includes("nặng") || a === "heavy") return "heavy";
    return "moderate";
  },

  mapDietToApi(dietVi) {
    const d = this.normalizeVi(dietVi);
    if (d.includes("chay")) return "vegetarian";
    if (d.includes("it tinh bot") || d.includes("low carb")) return "low_carb";
    if (d.includes("eat clean")) return "eat_clean";
    return "normal";
  },

  getReferenceProfile(genderVi, activityVi) {
    const gender = this.mapGenderToApi(genderVi);
    const activity = this.mapActivityToApi(activityVi);
    const kcal = this.ENERGY_REFERENCE[gender]?.[activity] || 2050;
    const proteinMin = this.PROTEIN_MIN_REFERENCE[gender] || 57;
    return { gender, activity, kcal, proteinMin };
  },
};
