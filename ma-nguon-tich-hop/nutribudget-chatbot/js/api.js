// Lớp kết nối FastAPI Backend V3 (nutribudget_engine.py + dialogue_manager.py)
window.NutriBudgetAPI = (function () {
  const cfg = window.NBConfig;

  function detectDefaultUrl() {
    if (window.location.protocol.startsWith("http") && window.location.pathname.startsWith("/app")) {
      return window.location.origin;
    }
    return cfg.DEFAULT_API_BASE_URL;
  }

  let baseUrl = (function () {
    try {
      const saved = localStorage.getItem(cfg.STORAGE_KEYS.API_URL);
      return saved || detectDefaultUrl();
    } catch {
      return detectDefaultUrl();
    }
  })();

  let connected = false;
  let lastHealth = null;

  function setBaseUrl(url) {
    const clean = String(url || "").trim().replace(/\/+$/, "");
    if (!clean) return baseUrl;
    baseUrl = clean;
    try {
      localStorage.setItem(cfg.STORAGE_KEYS.API_URL, baseUrl);
    } catch {}
    return baseUrl;
  }

  function getBaseUrl() {
    return baseUrl;
  }

  function isConnected() {
    return connected;
  }

  function supportsChatEndpoint() {
    return Boolean(connected && lastHealth && lastHealth.nlu_enabled);
  }

  async function fetchJson(path, options = {}, timeoutMs = 90000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await fetch(`${baseUrl}${path}`, {
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        ...options,
        signal: controller.signal,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const err = new Error(formatApiError(res.status, data));
        err.status = res.status;
        err.payload = data;
        throw err;
      }
      return data;
    } catch (err) {
      if (err && err.status) throw err;
      const netErr = new Error(
        err?.name === "AbortError"
          ? "Máy chủ phản hồi quá lâu. Có thể máy chủ đang khởi động, bạn thử lại sau ít phút nhé."
          : "Không kết nối được máy chủ NutriBudget. Kiểm tra mạng rồi thử lại nhé."
      );
      netErr.status = 0;
      netErr.network = true;
      connected = false; // để giao diện chuyển sang trạng thái "chưa kết nối"
      throw netErr;
    } finally {
      clearTimeout(timer);
    }
  }

  async function checkHealth() {
    try {
      const data = await fetchJson("/health", { method: "GET" }, 2500);
      connected = data?.status === "ready";
      lastHealth = data;
      return { ok: connected, data };
    } catch (err) {
      connected = false;
      lastHealth = null;
      return { ok: false, error: err?.message || "Không thể kết nối Backend" };
    }
  }

  // ===== Chuyển lỗi API (400/404/422/5xx) thành câu tiếng Việt dễ hiểu =====
  const FIELD_LABELS = {
    message: "Nội dung tin nhắn",
    budget: "Ngân sách",
    age: "Tuổi",
    calories_target: "Mục tiêu năng lượng",
    session_id: "Mã phiên",
    food_id: "Món ăn",
    meal: "Bữa ăn",
    action: "Chức năng",
  };

  function describe422Item(item) {
    const loc = Array.isArray(item?.loc) ? item.loc.filter((x) => x !== "body") : [];
    const field = loc.length ? String(loc[loc.length - 1]) : "";
    const label = FIELD_LABELS[field] || field || "Dữ liệu";
    const ctx = item?.ctx || {};
    switch (item?.type) {
      case "missing":
        return `${label} đang bị thiếu.`;
      case "string_too_short":
        return `${label} không được để trống.`;
      case "greater_than":
        return `${label} phải lớn hơn ${ctx.gt}.`;
      case "greater_than_equal":
        return `${label} phải từ ${ctx.ge} trở lên.`;
      case "less_than_equal":
        return `${label} không được vượt quá ${ctx.le}.`;
      case "less_than":
        return `${label} phải nhỏ hơn ${ctx.lt}.`;
      default:
        if (String(item?.type || "").endsWith("_parsing") || String(item?.type || "").endsWith("_type")) {
          return `${label} sai định dạng.`;
        }
        return `${label} chưa hợp lệ.`;
    }
  }

  function formatApiError(status, data) {
    const detail = data?.detail;
    if (status === 422) {
      const items = Array.isArray(detail) ? detail : [];
      const msgs = items.map(describe422Item);
      return msgs.length ? `Thông tin gửi lên chưa hợp lệ: ${msgs.join(" ")}` : "Thông tin gửi lên chưa hợp lệ.";
    }
    if (status === 404) {
      return typeof detail === "string" && detail ? detail : "Không tìm thấy dữ liệu yêu cầu.";
    }
    if (status === 400) {
      const raw = typeof detail === "string" ? detail.trim() : "";
      // KeyError của Python trả về dạng 'food_id' -> báo thiếu trường
      const keyErr = raw.match(/^'([a-z_]+)'$/i);
      if (keyErr) return `Yêu cầu còn thiếu thông tin: ${FIELD_LABELS[keyErr[1]] || keyErr[1]}.`;
      if (/^Unsupported action/i.test(raw)) return "Chức năng này chưa được hỗ trợ.";
      return raw ? `Yêu cầu chưa hợp lệ: ${raw}` : "Yêu cầu chưa hợp lệ.";
    }
    if (status >= 500) return "Máy chủ đang gặp lỗi, bạn thử lại sau ít phút nhé.";
    return typeof detail === "string" && detail ? detail : `Lỗi HTTP ${status}`;
  }

  // ===== Đánh giá trạng thái thực đơn từ dữ liệu backend (không mặc định feasible=true) =====
  // Chỉ coi là "đạt" khi: engine báo feasible, validation all_pass (nếu có), commit guard verified (nếu có),
  // tổng chi phí không vượt ngân sách và không có extra_budget.
  function assessPlanStatus({ engineFeasible, validation, commitGuardVerified, candidateValidation, totalCost, budget, extraBudget, hasMeals }) {
    const reasons = [];
    // Engine V3.3: cổng kiểm định riêng (candidate_validation); thiếu trường này thì bỏ qua (tương thích V3.2)
    if (candidateValidation && candidateValidation.verified === false) {
      const why = Array.isArray(candidateValidation.reasons) ? candidateValidation.reasons.filter((r) => r !== "all_pass") : [];
      reasons.push(`Bộ kiểm định engine từ chối phương án${why.length ? ` (${why.join(", ")})` : ""}.`);
    }
    if (!hasMeals) reasons.push("Không có món nào trong phương án.");
    if (engineFeasible === false) reasons.push("Bộ tối ưu báo không tìm được phương án đạt đủ ràng buộc.");
    if (validation && typeof validation === "object") {
      if (validation.all_pass === false || validation.feasible === false) {
        const failed = Object.entries(validation)
          .filter(([k, v]) => k.endsWith("_pass") && k !== "all_pass" && v === false)
          .map(([k]) => k.replace(/_pass$/, ""));
        reasons.push(`Chưa đạt kiểm định ràng buộc${failed.length ? ` (${failed.join(", ")})` : ""}.`);
      }
    } else if (engineFeasible !== true) {
      reasons.push("Thiếu kết quả kiểm định từ máy chủ.");
    }
    if (commitGuardVerified === false) reasons.push("Commit Guard phát hiện sai lệch dữ liệu món.");
    const b = Number(budget);
    const c = Number(totalCost);
    if (Number.isFinite(b) && Number.isFinite(c) && b > 0 && c > b) {
      reasons.push(`Vượt ngân sách ${Math.round(c - b).toLocaleString("en-US")}đ.`);
    } else if (Number(extraBudget || 0) > 0) {
      reasons.push(`Cần thêm ${Math.round(Number(extraBudget)).toLocaleString("en-US")}đ ngân sách.`);
    }
    return { feasible: reasons.length === 0, reasons };
  }

  function assessMealCard(card, { engineResult = null, commitGuard = null } = {}) {
    if (!card) return { feasible: false, reasons: ["Không có thực đơn."] };
    const s = card.summary || {};
    const td = card.tech_details || {};
    const cgVerified =
      commitGuard && typeof commitGuard.verified === "boolean"
        ? commitGuard.verified && Number(commitGuard.checked_items || 0) > 0
        : typeof td.commit_guard_verified === "boolean"
          ? td.commit_guard_verified
          : undefined;
    return assessPlanStatus({
      engineFeasible:
        engineResult && typeof engineResult.feasible === "boolean"
          ? engineResult.feasible
          : typeof td.validation?.feasible === "boolean"
            ? td.validation.feasible
            : undefined,
      validation: td.validation || s.validation || null,
      commitGuardVerified: cgVerified,
      candidateValidation: engineResult?.candidate_validation || null,
      totalCost: s.total_cost,
      budget: s.budget,
      extraBudget: engineResult?.extra_budget,
      hasMeals: Array.isArray(card.meals) && card.meals.length > 0,
    });
  }

  // Đánh giá một ngày trong lịch nhiều ngày. Thẻ ngày không kèm tech_details.validation, nên dựa vào kết quả
  // kiểm định cả lịch của engine. Backend chỉ đưa vào lịch những ngày đã đạt kiểm định; khi đổi bữa của một ngày
  // bị từ chối thì lịch cũ (đã đạt) được trả lại nguyên vẹn, nên engine_result của lượt đó không áp cho lịch.
  function assessMultidayCard(card, { engineResult = null, commitGuard = null } = {}) {
    if (!card) return { feasible: false, reasons: ["Không có thực đơn."] };
    const s = card.summary || {};
    const isScheduleRun = engineResult?.action === "multiday";
    return assessPlanStatus({
      engineFeasible: !engineResult ? undefined : isScheduleRun ? engineResult.feasible === true : true,
      validation: null,
      commitGuardVerified: commitGuard ? Boolean(commitGuard.verified) && Number(commitGuard.checked_items || 0) > 0 : false,
      candidateValidation: isScheduleRun ? engineResult.candidate_validation || null : null,
      totalCost: s.total_cost,
      budget: s.budget,
      hasMeals: Array.isArray(card.meals) && card.meals.length > 0,
    });
  }

  async function fetchFoods() {
    return fetchJson("/foods", { method: "GET" }, 4000);
  }

  function splitCsvList(val) {
    return String(val || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }

  // Lọc bỏ hoàn toàn các mã món cũ (VD: m4, m8) không nằm trong tập V3 để tránh lỗi 400
  function buildHistoryPayload(feedbackMap = {}, feedbackTimestamps = {}) {
    const allowedFb = new Set(["like", "eaten", "skip", "dislike"]);
    const validIds = new Set((window.NUTRIBUDGET_V3_DISHES || []).map((d) => d.id));
    const nowIso = new Date().toISOString();
    return Object.entries(feedbackMap || {})
      .filter(([foodId, fb]) => allowedFb.has(fb) && (validIds.size === 0 || validIds.has(foodId)))
      .map(([foodId, fb]) => ({
        food_id: foodId,
        feedback_type: fb,
        timestamp: feedbackTimestamps[foodId] || nowIso,
      }));
  }

  function buildBasePayload(profile, budgetOverride, feedbackMap, feedbackTimestamps, avoidFoodIds = []) {
    const age = Math.round(Number(profile?.age || 21)); // gửi tuổi thật, backend tự kiểm tra 10–100
    return {
      age,
      gender: cfg.mapGenderToApi(profile?.gender),
      activity: cfg.mapActivityToApi(profile?.activity),
      weight: Number(profile?.weight || 0) > 0 ? Number(profile.weight) : undefined,
      height: Number(profile?.height || 0) > 0 ? Number(profile.height) : undefined,
      goal: profile?.goal || "maintain",
      budget: Number(budgetOverride || profile?.dailyBudget || 80000),
      calories_target: Number(profile?.targetKcal || 0) > 0 ? Number(profile.targetKcal) : undefined,
      priority: profile?.priority || "balanced",
      allergies: splitCsvList(profile?.allergies),
      dislikes: splitCsvList(profile?.dislikes),
      max_spicy: Number(profile?.spicy ?? 2),
      diet: cfg.mapDietToApi(profile?.diet),
      strict_allergen: splitCsvList(profile?.allergies).length > 0, // backend cũng tự bật khi có khai dị ứng
      avoid_food_ids: profile?.avoidYesterday !== false ? avoidFoodIds || [] : [],
      history: buildHistoryPayload(feedbackMap, feedbackTimestamps),
    };
  }

  function normalizePlanFromApi(apiRes, dishesLookup = {}, fallbackMeta = {}) {
    if (!apiRes) return null;
    const rawPlan = Array.isArray(apiRes.meal_plan) ? apiRes.meal_plan : [];
    const summary = apiRes.summary || {};
    const mealOrder = { breakfast: 1, lunch: 2, dinner: 3, snack: 4 };

    const meals = rawPlan
      .slice()
      .sort((a, b) => (mealOrder[a.meal] || 9) - (mealOrder[b.meal] || 9))
      .map((item) => {
        const qty = Math.max(1, Number(item.quantity || 1));
        const ref = dishesLookup[item.food_id] || {};
        return {
          dishId: item.food_id,
          food_id: item.food_id,
          name: item.food_name || ref.name || item.food_id,
          category: item.category || ref.category || "",
          slot: cfg.API_MEAL_TO_SLOT[item.meal] || item.meal,
          apiMeal: item.meal,
          servings: qty,
          price: Math.round(Number(item.price || 0) / qty),
          kcal: Number((Number(item.calories || 0) / qty).toFixed(1)),
          protein: Number((Number(item.protein || 0) / qty).toFixed(1)),
          carbs: Number((Number(item.carbs || 0) / qty).toFixed(1)),
          lipid: Number((Number(item.fat || 0) / qty).toFixed(1)),
          mealStatus: item.meal_status || "recommended",
          preferenceScore: item.preference_score ?? 0,
        };
      });

    const budget = Number(summary.budget ?? fallbackMeta.budget ?? 80000);
    const totalCost = Math.round(Number(summary.total_cost ?? meals.reduce((s, m) => s + m.price * m.servings, 0)));
    const totalKcal = Math.round(Number(summary.total_calories ?? meals.reduce((s, m) => s + m.kcal * m.servings, 0)));
    const targetKcal = Math.round(Number(summary.calories_target ?? fallbackMeta.targetKcal ?? 2050));
    const sumMeals = (key) => meals.reduce((acc, m) => acc + Number(m[key] || 0) * m.servings, 0);
    const totalProtein = Number(Number(summary.total_protein ?? sumMeals("protein")).toFixed(1));
    const totalCarbs = Number(Number(summary.total_carbs ?? sumMeals("carbs")).toFixed(1));
    const totalLipid = Number(Number(summary.total_fat ?? sumMeals("lipid")).toFixed(1));
    const budgetDelta = budget - totalCost;
    const kcalDelta = totalKcal - targetKcal;
    const extraBudget = Number(apiRes.extra_budget || 0);
    const minFeasibleBudget = apiRes.min_feasible_budget ?? apiRes.minimum_required_budget ?? (extraBudget > 0 ? budget + extraBudget : null);

    const status = assessPlanStatus({
      engineFeasible: typeof apiRes.feasible === "boolean" ? apiRes.feasible : undefined,
      validation: summary.validation || null,
      commitGuardVerified: apiRes.commit_guard ? Boolean(apiRes.commit_guard.verified) : undefined,
      candidateValidation: apiRes.candidate_validation || null,
      totalCost,
      budget,
      extraBudget,
      hasMeals: meals.length > 0,
    });

    let specialMsg = "";
    if (!apiRes.feasible) {
      specialMsg =
        apiRes.message ||
        (minFeasibleBudget
          ? `Ngân sách ${budget.toLocaleString("en-US")}đ chưa đủ (cần tối thiểu ${Math.round(minFeasibleBudget).toLocaleString("en-US")}đ).`
          : `Chưa tìm được thực đơn khả thi với ngân sách ${budget.toLocaleString("en-US")}đ.`);
    } else if (!status.feasible) {
      specialMsg = `Phương án chưa đạt yêu cầu: ${status.reasons.join(" ")}`;
    } else if (Array.isArray(apiRes.warnings) && apiRes.warnings.length) {
      specialMsg = apiRes.warnings.join(" ");
    }

    return {
      solver: apiRes.solver_backend || "FastAPI Adaptive MILP",
      status: apiRes.status,
      feasible: status.feasible,
      statusReasons: status.reasons,
      priority: fallbackMeta.priority || "balanced",
      label: "Thực đơn tối ưu (MILP)",
      budget,
      targetKcal,
      totalCost,
      totalKcal,
      totalProtein,
      totalCarbs,
      totalLipid,
      diversityScore: summary.diversity_score,
      preferenceScore: summary.preference_score,
      cravingIncluded: apiRes.action === "craving" ? status.feasible : true,
      minBudgetForCraving: minFeasibleBudget,
      extraBudget,
      meals,
      reason: `${budgetDelta >= 0 ? `Dư ${budgetDelta.toLocaleString("en-US")}đ` : `Vượt ${Math.abs(budgetDelta).toLocaleString("en-US")}đ`} • Lệch ${kcalDelta >= 0 ? `+${kcalDelta}` : kcalDelta} kcal • Đạm ${totalProtein}g · Tinh bột ${totalCarbs}g · Chất béo ${totalLipid}g.`,
      specialMsg,
      raw: apiRes,
    };
  }

  function mealCardToMenuPlan(mealCard, fallbackPriority = "balanced", context = {}) {
    if (!mealCard || !Array.isArray(mealCard.meals) || !mealCard.meals.length) return null;
    const s = mealCard.summary || {};
    const meals = mealCard.meals.map((m) => {
      const qty = Math.max(1, Number(m.quantity || 1));
      return {
        dishId: m.food_id,
        food_id: m.food_id,
        name: m.food_name,
        category: m.category || "",
        slot: m.slot || cfg.API_MEAL_TO_SLOT[m.meal] || m.meal,
        apiMeal: m.meal,
        servings: qty,
        price: Math.round(Number(m.price || 0) / qty),
        kcal: Number((Number(m.calories || 0) / qty).toFixed(1)),
        protein: Number((Number(m.protein || 0) / qty).toFixed(1)),
        carbs: Number((Number(m.carbs || 0) / qty).toFixed(1)),
        lipid: Number((Number(m.fat || 0) / qty).toFixed(1)),
        mealStatus: m.meal_status || "recommended",
      };
    });
    const budget = Number(s.budget || 80000);
    const totalCost = Math.round(Number(s.total_cost || 0));
    const totalKcal = Math.round(Number(s.total_calories || 0));
    const targetKcal = Math.round(Number(s.calories_target || 2050));
    const delta = budget - totalCost;
    const status = mealCard._status || assessMealCard(mealCard, context);
    const warnText = (mealCard.warnings || []).join(" ");
    return {
      solver: mealCard.tech_details?.solver || "FastAPI MILP",
      status: mealCard.tech_details?.status,
      feasible: status.feasible,
      statusReasons: status.reasons,
      priority: fallbackPriority,
      label: cfg.PRIORITY_LABELS[fallbackPriority] || "Thực đơn tối ưu",
      budget,
      targetKcal,
      totalCost,
      totalKcal,
      totalProtein: Number(s.total_protein || 0),
      totalCarbs: Number(s.total_carbs || 0),
      totalLipid: Number(s.total_fat || 0),
      meals,
      reason: `${delta >= 0 ? `Dư ${delta.toLocaleString("en-US")}đ` : `Vượt ${Math.abs(delta).toLocaleString("en-US")}đ`} • Đạm ${s.total_protein || 0}g · Tinh bột ${s.total_carbs || 0}g · Chất béo ${s.total_fat || 0}g.`,
      specialMsg: status.feasible
        ? warnText
        : `Đây là phương án tham khảo, chưa đạt yêu cầu: ${status.reasons.join(" ")}${warnText ? ` ${warnText}` : ""}`,
    };
  }

  async function requestRecommend({ profile, budget, feedbackMap, feedbackTimestamps, avoidFoodIds }) {
    return fetchJson("/recommend", {
      method: "POST",
      body: JSON.stringify({ action: "recommend", ...buildBasePayload(profile, budget, feedbackMap, feedbackTimestamps, avoidFoodIds) }),
    });
  }

  async function requestCraving({ profile, budget, foodId, meal, feedbackMap, feedbackTimestamps, avoidFoodIds }) {
    return fetchJson("/recommend", {
      method: "POST",
      body: JSON.stringify({ action: "craving", food_id: foodId, meal, ...buildBasePayload(profile, budget, feedbackMap, feedbackTimestamps, avoidFoodIds) }),
    });
  }

  async function requestSubstitute({ profile, budget, foodId, meal, feedbackMap, feedbackTimestamps, avoidFoodIds }) {
    return fetchJson("/recommend", {
      method: "POST",
      body: JSON.stringify({ action: "substitute", food_id: foodId, meal, ...buildBasePayload(profile, budget, feedbackMap, feedbackTimestamps, avoidFoodIds) }),
    });
  }

  async function requestReplan({ profile, budget, consumedMeals, feedbackMap, feedbackTimestamps, avoidFoodIds }) {
    return fetchJson("/recommend", {
      method: "POST",
      body: JSON.stringify({ action: "replan", consumed_meals: consumedMeals, ...buildBasePayload(profile, budget, feedbackMap, feedbackTimestamps, avoidFoodIds) }),
    });
  }

  async function requestChat({
    sessionId,
    sessionState,
    activeMenu,
    message,
    profile,
    budget,
    feedbackMap,
    feedbackTimestamps,
    consumedMeals,
    avoidFoodIds,
  }) {
    const payload = {
      session_id: requireSessionId(sessionId),
      session_state: sessionState || null,
      active_menu: activeMenu || null,
      message,
      consumed_meals: consumedMeals || {},
      allergies_synced: true, // dị ứng khai trong chat đã được chép vào hồ sơ, nên bỏ ở hồ sơ là bỏ thật
      ...buildBasePayload(profile, budget, feedbackMap, feedbackTimestamps, avoidFoodIds),
    };
    return fetchJson("/chat", { method: "POST", body: JSON.stringify(payload) }, 90000);
  }

  function requireSessionId(sessionId) {
    const sid = String(sessionId || "").trim();
    if (!sid || sid === "default_session") {
      throw new Error("Thiếu mã phiên riêng cho cuộc trò chuyện. Hãy tải lại trang rồi thử lại.");
    }
    return sid;
  }

  // Trả về true nếu reset thành công; không nuốt lỗi im lặng
  async function resetSession(sessionId) {
    try {
      await fetchJson(
        "/session/reset",
        { method: "POST", body: JSON.stringify({ session_id: requireSessionId(sessionId) }) },
        8000
      );
      return true;
    } catch (err) {
      console.warn("Reset session thất bại:", err?.message);
      return false;
    }
  }

  // Chờ máy chủ thức dậy (gói hosting miễn phí ngủ sau ~15 phút không dùng, mất ~1 phút để khởi động lại)
  async function waitForBackend({ maxWaitMs = 90000, intervalMs = 4000, onWaiting } = {}) {
    const start = Date.now();
    let attempt = 0;
    while (Date.now() - start < maxWaitMs) {
      attempt += 1;
      try {
        const data = await fetchJson("/health", { method: "GET" }, 10000);
        connected = data?.status === "ready";
        lastHealth = data;
        if (connected) return { ok: true, data };
      } catch (_) {
        connected = false;
        lastHealth = null;
      }
      if (typeof onWaiting === "function") onWaiting(attempt, Date.now() - start);
      await new Promise((r) => setTimeout(r, intervalMs));
    }
    return { ok: false, error: "Máy chủ chưa phản hồi" };
  }

  return {
    getBaseUrl,
    setBaseUrl,
    isConnected,
    supportsChatEndpoint,
    getLastHealth: () => lastHealth,
    checkHealth,
    fetchFoods,
    normalizePlanFromApi,
    mealCardToMenuPlan,
    requestRecommend,
    requestCraving,
    requestSubstitute,
    requestReplan,
    requestChat,
    resetSession,
    waitForBackend,
    formatApiError,
    assessPlanStatus,
    assessMealCard,
    assessMultidayCard,
  };
})();
