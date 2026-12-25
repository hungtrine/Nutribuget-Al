(function initNutriBudgetApp() {
  const cfg = window.NBConfig;
  const api = window.NutriBudgetAPI;
  const ALL_DISHES = Array.isArray(window.NUTRIBUDGET_V3_DISHES) ? window.NUTRIBUDGET_V3_DISHES : [];
  const DISHES_BY_ID = Object.fromEntries(ALL_DISHES.map((d) => [d.id, d]));

  let activeAccountKey = "guest_demo";
  let userData = null;

  function formatVnd(n) {
    return `${Math.round(Number(n || 0)).toLocaleString("en-US")}đ`;
  }

  function escapeHtml(s) {
    return String(s ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function getTodayLocalIso(includeTime = true) {
    const now = new Date();
    const pad = (v) => String(v).padStart(2, "0");
    const datePart = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    if (!includeTime) return datePart;
    return `${datePart}T${pad(now.getHours())}:${pad(now.getMinutes())}`;
  }

  function getSavedUsers() {
    try {
      return JSON.parse(localStorage.getItem(cfg.STORAGE_KEYS.USERS) || "[]");
    } catch {
      return [];
    }
  }

  function saveUsers(users) {
    try {
      localStorage.setItem(cfg.STORAGE_KEYS.USERS, JSON.stringify(users));
    } catch (_) {}
  }

  function showToast(message, type = "success", duration = 2800) {
    const stack = document.getElementById("toast-stack");
    if (!stack) return;
    const item = document.createElement("div");
    item.className = `toast-item ${type === "warn" ? "warn" : type === "error" ? "error" : ""}`;
    item.textContent = message;
    stack.appendChild(item);
    setTimeout(() => {
      item.style.opacity = "0";
      item.style.transition = "opacity 200ms ease";
      setTimeout(() => item.remove(), 220);
    }, duration);
  }

  const appModal = document.getElementById("app-modal");
  const modalTitle = document.getElementById("modal-title");
  const modalBody = document.getElementById("modal-body");
  const modalFooter = document.getElementById("modal-footer");

  function closeModal() {
    appModal?.classList.add("hidden");
    if (modalBody) modalBody.innerHTML = "";
    if (modalFooter) modalFooter.innerHTML = "";
  }

  function openModal({ title = "Thông báo", bodyHtml = "", buttons = [] }) {
    if (!appModal || !modalTitle || !modalBody || !modalFooter) return;
    modalTitle.textContent = title;
    modalBody.innerHTML = bodyHtml;
    modalFooter.innerHTML = "";

    buttons.forEach((b) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = b.className || "btn-1d btn-ghost";
      btn.textContent = b.label;
      btn.addEventListener("click", () => {
        const shouldClose = b.onClick ? b.onClick() !== false : true;
        if (shouldClose) closeModal();
      });
      modalFooter.appendChild(btn);
    });

    appModal.classList.remove("hidden");
  }

  document.getElementById("modal-close-btn")?.addEventListener("click", closeModal);
  appModal?.addEventListener("click", (e) => {
    if (e.target === appModal) closeModal();
  });

  function defaultAccountData(label) {
    const sampleLunch = ALL_DISHES.find((d) => d.name.toLowerCase().includes("xôi gà")) || ALL_DISHES[1];

    return {
      label,
      profile: {
        age: 21,
        gender: "Nữ",
        weight: 54,
        height: 162,
        activity: "Vận động vừa",
        goal: "maintain",
        targetKcal: 2050,
        dailyBudget: 80000,
        allergies: "",
        dislikes: "",
        tasteQuick: "thanh đạm",
        spicy: 1,
        diet: "Bình thường",
        priority: "balanced",
        avoidYesterday: true,
        strictAllergen: false,
      },
      sessions: [
        {
          id: "s1",
          title: "Lập thực đơn hôm nay",
          messages: [
            {
              role: "bot",
              text: "Chào bạn! Hôm nay bạn muốn ăn gì hay đang có ngân sách tầm bao nhiêu, cứ nhắn tự nhiên cho mình biết nha. Mình có thể lên thực đơn trong ngày, lên lịch cả tuần 7 ngày, hoặc đổi riêng từng bữa (ví dụ: đổi bữa phụ từ sữa chua sang trái cây) giúp bạn.",
            },
          ],
        },
      ],
      activeSessionId: "s1",
      currentMenu: null,
      feedbackMap: {},
      feedbackTimestamps: {},
      eatenLoggedDates: {},
      diary: [],
      savedMenus: [
        sampleLunch && {
          id: "mh_init_1",
          time: "Hôm nay, 07:30",
          label: "Ăn uống cân bằng",
          totalCost: 76000,
          totalKcal: 1980,
          favorite: true,
        },
      ].filter(Boolean),
    };
  }

  // Bản cũ tự ghi sẵn một bữa sáng mẫu (id "dl_init_1") vào nhật ký. Bỏ mục đó khi mở lại dữ liệu cũ,
  // trừ khi người dùng đã sửa nó thành bữa ăn của mình.
  function isUntouchedSampleMeal(entry) {
    if (entry?.id !== "dl_init_1") return false;
    const dish = DISHES_BY_ID[entry.foodId];
    return (
      !dish ||
      (Number(entry.servings) === 1 && Number(entry.cost) === Number(dish.price) && Number(entry.kcal) === Number(dish.kcal))
    );
  }

  function loadAccountData(key, label) {
    try {
      const raw = localStorage.getItem(`${cfg.STORAGE_KEYS.ACCOUNT_PREFIX}${key}`);
      if (raw) {
        const parsed = JSON.parse(raw);
        return {
          ...defaultAccountData(label),
          ...parsed,
          label,
          profile: { ...defaultAccountData(label).profile, ...(parsed.profile || {}) },
          feedbackMap: Object.fromEntries(
            Object.entries(parsed.feedbackMap || {}).filter(([fid]) => Boolean(DISHES_BY_ID[fid]))
          ),
          feedbackTimestamps: parsed.feedbackTimestamps || {},
          eatenLoggedDates: parsed.eatenLoggedDates || {},
          diary: (parsed.diary || []).filter((entry) => !isUntouchedSampleMeal(entry)),
        };
      }
    } catch (_) {}
    return defaultAccountData(label);
  }

  function persistAccountData() {
    if (!activeAccountKey || !userData) return;
    try {
      localStorage.setItem(`${cfg.STORAGE_KEYS.ACCOUNT_PREFIX}${activeAccountKey}`, JSON.stringify(userData));
    } catch (_) {}
  }

  function filterDiaryByPeriod(diary = [], period = "day") {
    const now = new Date();
    const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    const daysBack = period === "week" ? 6 : period === "month" ? 29 : 0;
    const cutoff = startOfToday - daysBack * 86400000;

    return diary.filter((r) => {
      const t = new Date(r.time || "").getTime();
      if (!Number.isFinite(t)) return period === "day";
      return t >= cutoff;
    });
  }

  function computeMetrics(period = "day") {
    const days = period === "week" ? 7 : period === "month" ? 30 : 1;
    const dailyBudget = Number(userData?.profile?.dailyBudget || 80000);
    const dailyKcal = Number(userData?.profile?.targetKcal || 2050);
    const ref = cfg.getReferenceProfile(userData?.profile?.gender, userData?.profile?.activity);

    const records = filterDiaryByPeriod(userData?.diary || [], period);
    const spent = records.reduce((s, r) => s + Number(r.cost || 0) * Number(r.servings || 1), 0);
    const kcalActual = records.reduce((s, r) => s + Number(r.kcal || 0) * Number(r.servings || 1), 0);
    const protein = records.reduce((s, r) => s + Number(r.protein || 0) * Number(r.servings || 1), 0);
    const carbs = records.reduce((s, r) => s + Number(r.carbs || 0) * Number(r.servings || 1), 0);
    const lipid = records.reduce((s, r) => s + Number(r.lipid || 0) * Number(r.servings || 1), 0);

    const budgetTotal = dailyBudget * days;
    const targetKcalTotal = dailyKcal * days;

    const proteinTarget = Math.round(ref.proteinMin * days);
    const carbsTarget = Math.round((targetKcalTotal * 0.575) / 4);
    const lipidTarget = Math.round((targetKcalTotal * 0.225) / 9);

    return {
      days,
      recordCount: records.length,
      budget: budgetTotal,
      dailyBudget,
      spent: Math.round(spent),
      remainingBudget: Math.round(budgetTotal - spent),
      targetKcal: Math.round(targetKcalTotal),
      dailyKcal,
      kcalActual: Math.round(kcalActual),
      remainingKcal: Math.round(targetKcalTotal - kcalActual),
      protein: Number(protein.toFixed(1)),
      carbs: Number(carbs.toFixed(1)),
      lipid: Number(lipid.toFixed(1)),
      proteinTarget,
      carbsTarget,
      lipidTarget,
    };
  }

  function getYesterdayFoodIds() {
    const now = new Date();
    const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    const startYesterday = startToday - 86400000;
    const ids = new Set();
    (userData?.diary || []).forEach((r) => {
      const t = new Date(r.time || "").getTime();
      if (Number.isFinite(t) && t >= startYesterday && t < startToday && r.foodId) {
        ids.add(r.foodId);
      }
    });
    return [...ids];
  }

  function findDishByQuery(query) {
    const q = String(query || "").trim();
    if (!q) return null;
    let best = null;
    let bestScore = 0;
    for (const d of ALL_DISHES) {
      const sc = cfg.scoreDishMatch(d, q);
      if (sc > bestScore) {
        bestScore = sc;
        best = d;
      }
    }
    return bestScore > 0 ? best : null;
  }

  function extractSlotFromText(lower) {
    if (lower.includes("sáng")) return "Bữa sáng";
    if (lower.includes("trưa")) return "Bữa trưa";
    if (lower.includes("phụ") || lower.includes("chiều")) return "Bữa phụ";
    return "Bữa tối";
  }

  async function runOptimize(params) {
    const profile = { ...userData.profile, priority: params.priority || userData.profile.priority || "balanced" };
    const avoidFoodIds = getYesterdayFoodIds();
    if (api.isConnected()) {
      try {
        if (params.craving) {
          const found = findDishByQuery(params.craving);
          if (found) {
            const meal = found.apiMeals?.[0] || "lunch";
            const apiRes = await api.requestCraving({
              profile,
              budget: params.budget,
              foodId: found.id,
              meal,
              feedbackMap: userData.feedbackMap,
              feedbackTimestamps: userData.feedbackTimestamps,
              avoidFoodIds,
            });
            return api.normalizePlanFromApi(apiRes, DISHES_BY_ID, params);
          }
        } else {
          const apiRes = await api.requestRecommend({
            profile,
            budget: params.budget,
            feedbackMap: userData.feedbackMap,
            feedbackTimestamps: userData.feedbackTimestamps,
            avoidFoodIds,
          });
          return api.normalizePlanFromApi(apiRes, DISHES_BY_ID, params);
        }
      } catch (err) {
        if (!offlineDemoAllowed()) {
          showToast(err.message, "warn", 5000);
          return offlinePlaceholderPlan(params, err.network ? "" : err.message);
        }
        showToast(`FastAPI chưa phản hồi (${err.message}) — chuyển sang Demo offline.`, "warn");
      }
    }

    if (!offlineDemoAllowed()) return offlinePlaceholderPlan(params);

    return markOfflineDemo(menuCtrl.optimizeMenuEngine({
      dishes: ALL_DISHES,
      profile,
      feedbackMap: userData.feedbackMap,
      avoidFoodIds,
      priority: params.priority || profile.priority || "balanced",
      budget: params.budget || profile.dailyBudget,
      targetKcal: params.targetKcal || profile.targetKcal,
      craving: params.craving || "",
    }));
  }

  async function runReplan(params) {
    const todayEntries = filterDiaryByPeriod(userData.diary || [], "day");
    const consumedMealsApi = {};
    const fixedMealsLocal = {};

    todayEntries.forEach((entry) => {
      const refDish = entry.foodId ? DISHES_BY_ID[entry.foodId] : findDishByQuery(entry.name);
      if (!refDish) return;
      const slot = entry.slot || refDish.slot || "Bữa sáng";
      const apiMeal = cfg.SLOT_TO_API_MEAL[slot];
      if (apiMeal && apiMeal !== "snack" && !consumedMealsApi[apiMeal] && refDish.apiMeals?.includes(apiMeal)) {
        consumedMealsApi[apiMeal] = refDish.id;
      }
      if (!fixedMealsLocal[slot]) {
        fixedMealsLocal[slot] = { ...refDish, servings: Math.max(1, Math.round(Number(entry.servings || 1))) };
      }
    });

    if (api.isConnected() && Object.keys(consumedMealsApi).length > 0) {
      try {
        const apiRes = await api.requestReplan({
          profile: userData.profile,
          budget: params.budget,
          consumedMeals: consumedMealsApi,
          feedbackMap: userData.feedbackMap,
          feedbackTimestamps: userData.feedbackTimestamps,
          avoidFoodIds: getYesterdayFoodIds(),
        });
        const plan = api.normalizePlanFromApi(apiRes, DISHES_BY_ID, params);
        if (plan) {
          plan.specialMsg = plan.feasible
            ? `Đã cố định ${Object.keys(consumedMealsApi).length} bữa đã ăn và tái tối ưu các bữa còn lại bằng MILP.`
            : plan.specialMsg;
          return plan;
        }
      } catch (err) {
        if (!offlineDemoAllowed()) {
          showToast(err.message, "warn", 5000);
          return offlinePlaceholderPlan(params, err.network ? "" : err.message);
        }
        showToast(`Replan qua FastAPI lỗi (${err.message}) — dùng Demo offline.`, "warn");
      }
    }

    if (!offlineDemoAllowed()) {
      if (api.isConnected() && Object.keys(consumedMealsApi).length === 0) {
        // Chưa có bữa đã ăn hợp lệ -> tối ưu cả ngày bằng backend
        return runOptimize(params);
      }
      return offlinePlaceholderPlan(params);
    }

    const m = computeMetrics("day");
    const fixedSlotsCount = Object.keys(fixedMealsLocal).length;
    const plan = menuCtrl.optimizeMenuEngine({
      dishes: ALL_DISHES,
      profile: userData.profile,
      feedbackMap: userData.feedbackMap,
      priority: params.priority || userData.profile.priority,
      budget: params.budget || userData.profile.dailyBudget,
      targetKcal: params.targetKcal || userData.profile.targetKcal,
      fixedMeals: fixedMealsLocal,
      avoidFoodIds: getYesterdayFoodIds(),
    });

    plan.specialMsg =
      fixedSlotsCount > 0
        ? `Đã cố định ${fixedSlotsCount} bữa đã ghi trong nhật ký hôm nay và tối ưu lại các bữa còn lại (còn dư ${formatVnd(Math.max(0, m.remainingBudget))}, ${Math.max(0, m.remainingKcal)} kcal).`
        : `Chưa có bữa đã ăn nào khớp tập V3 trong nhật ký hôm nay — đã tối ưu lại thực đơn theo phần còn lại (${formatVnd(Math.max(20000, m.remainingBudget))}).`;

    return markOfflineDemo(plan);
  }

  async function runSwapMeal(slotName, mealIdx = -1) {
    if (!userData.currentMenu || !Array.isArray(userData.currentMenu.meals)) {
      userData.currentMenu = await runOptimize(menuCtrl.getParams());
    }
    const idx =
      mealIdx >= 0 && mealIdx < userData.currentMenu.meals.length
        ? mealIdx
        : userData.currentMenu.meals.findIndex((m) => m.slot === slotName);
    if (idx < 0) return null;

    const cur = userData.currentMenu.meals[idx];

    if (api.isConnected() && cur.dishId) {
      let failMessage = "";
      try {
        const apiMeal = cur.apiMeal || cfg.SLOT_TO_API_MEAL[slotName] || "dinner";
        const subRes = await api.requestSubstitute({
          profile: userData.profile,
          budget: userData.currentMenu.budget,
          foodId: cur.dishId,
          meal: apiMeal,
          feedbackMap: userData.feedbackMap,
          feedbackTimestamps: userData.feedbackTimestamps,
          avoidFoodIds: getYesterdayFoodIds(),
        });
        failMessage = subRes?.message || "";
        if (subRes?.feasible && Array.isArray(subRes.substitutions) && subRes.substitutions.length > 0) {
          const bestSub = subRes.substitutions[0];
          const refDish = DISHES_BY_ID[bestSub.food_id];
          if (Array.isArray(bestSub.meal_plan) && bestSub.meal_plan.length) {
            // Dùng nguyên thực đơn cả ngày đã được backend kiểm tra lại, không tự cộng tiền ở frontend
            const plan = api.normalizePlanFromApi(
              {
                ...subRes,
                meal_plan: bestSub.meal_plan,
                summary: {
                  budget: userData.currentMenu.budget,
                  total_cost: bestSub.total_daily_cost,
                  total_calories: bestSub.total_calories,
                  calories_target: userData.currentMenu.targetKcal,
                },
              },
              DISHES_BY_ID,
              { budget: userData.currentMenu.budget, targetKcal: userData.currentMenu.targetKcal }
            );
            if (plan) {
              userData.currentMenu = plan;
              const newDish = plan.meals.find((m) => m.dishId === bestSub.food_id) || refDish || { name: bestSub.food_name };
              return { oldDish: cur, newDish, source: "FastAPI" };
            }
          }
          if (refDish) {
            userData.currentMenu.meals[idx] = { ...refDish, dishId: refDish.id, slot: slotName, servings: 1, mealStatus: "recommended" };
            recalcMenuTotals(userData.currentMenu);
            return { oldDish: cur, newDish: refDish, source: "FastAPI" };
          }
        }
      } catch (err) {
        if (!offlineDemoAllowed()) {
          showToast(err.message, "warn", 5000);
          return null;
        }
      }
      if (!offlineDemoAllowed()) {
        showToast(`Chưa tìm được món thay thế đạt đủ ràng buộc cho bữa này. ${failMessage}`.trim(), "warn", failMessage ? 8000 : 4000);
        return null;
      }
    } else if (!offlineDemoAllowed()) {
      showToast(cfg.OFFLINE_MESSAGE, "warn", 5000);
      return null;
    }

    const candidates = ALL_DISHES.filter((d) => {
      const fitsSlot = Array.isArray(d.slots) ? d.slots.includes(slotName) : d.slot === slotName;
      return fitsSlot && d.id !== cur.dishId && userData.feedbackMap[d.id] !== "dislike";
    });
    const pool = candidates.length ? candidates : ALL_DISHES.filter((d) => d.id !== cur.dishId);
    const cheaperFirst = pool.slice().sort((a, b) => Math.abs(a.price - cur.price) - Math.abs(b.price - cur.price));
    const alt = cheaperFirst[Math.floor(Math.random() * Math.min(4, cheaperFirst.length))] || pool[0];
    if (!alt) return null;

    userData.currentMenu.meals[idx] = { ...alt, dishId: alt.id, slot: slotName, servings: 1, mealStatus: "recommended" };
    recalcMenuTotals(userData.currentMenu);
    return { oldDish: cur, newDish: alt, source: "Demo V3" };
  }

  function recalcMenuTotals(menu) {
    if (!menu || !Array.isArray(menu.meals)) return;
    menu.totalCost = Math.round(menu.meals.reduce((s, x) => s + Number(x.price || 0) * Number(x.servings || 1), 0));
    menu.totalKcal = Math.round(menu.meals.reduce((s, x) => s + Number(x.kcal || 0) * Number(x.servings || 1), 0));
    menu.totalProtein = Number(menu.meals.reduce((s, x) => s + Number(x.protein || 0) * Number(x.servings || 1), 0).toFixed(1));
    menu.totalCarbs = Number(menu.meals.reduce((s, x) => s + Number(x.carbs || 0) * Number(x.servings || 1), 0).toFixed(1));
    menu.totalLipid = Number(menu.meals.reduce((s, x) => s + Number(x.lipid || 0) * Number(x.servings || 1), 0).toFixed(1));
  }

  function planToMealCard(plan) {
    if (!plan || !Array.isArray(plan.meals) || !plan.meals.length) return null;
    const mealOrder = { breakfast: 1, lunch: 2, dinner: 3, snack: 4 };
    const slotToApi = cfg.SLOT_TO_API_MEAL;
    const meals = plan.meals
      .map((m) => {
        const q = Math.max(1, Number(m.servings || 1));
        const apiM = m.apiMeal || slotToApi[m.slot] || "lunch";
        return {
          meal: apiM,
          slot: m.slot || cfg.API_MEAL_TO_SLOT[apiM] || apiM,
          food_id: m.dishId || m.food_id,
          food_name: m.name || m.food_name,
          category: m.category || (DISHES_BY_ID[m.dishId || m.food_id]?.category || ""),
          quantity: q,
          price: Math.round(Number(m.price || 0) * q),
          calories: Number((Number(m.kcal || 0) * q).toFixed(1)),
          protein: Number((Number(m.protein || 0) * q).toFixed(1)),
          carbs: Number((Number(m.carbs || 0) * q).toFixed(1)),
          fat: Number((Number(m.lipid || 0) * q).toFixed(1)),
          meal_status: m.mealStatus || "recommended",
        };
      })
      .sort((a, b) => (mealOrder[a.meal] || 9) - (mealOrder[b.meal] || 9));

    const totalCost = Math.round(Number(plan.totalCost || 0));
    const budget = Math.round(Number(plan.budget || 80000));
    return {
      meals,
      summary: {
        total_cost: totalCost,
        budget,
        remaining_budget: budget - totalCost,
        total_calories: Math.round(Number(plan.totalKcal || 0)),
        calories_target: Math.round(Number(plan.targetKcal || 2050)),
        total_protein: Number(plan.totalProtein || 0),
        total_carbs: Number(plan.totalCarbs || 0),
        total_fat: Number(plan.totalLipid || 0),
      },
      tech_details: {
        solver: plan.solver || "Demo V3 Optimizer",
        status: plan.status || (plan.feasible ? "Optimal" : "Fallback"),
        validation: { all_pass: Boolean(plan.feasible) },
      },
      warnings: plan.specialMsg ? [plan.specialMsg] : [],
    };
  }

  function formatShortMoney(amount) {
    const v = Math.round(Number(amount || 0));
    if (v >= 1000 && v % 1000 === 0) return `${v / 1000}k`;
    return `${v.toLocaleString("en-US")}đ`;
  }

  async function generateSmartBotReply(rawText, files = []) {
    const text = String(rawText || "").trim();
    const lower = text.toLowerCase();
    const m = computeMetrics("day");
    const params = menuCtrl.getParams();
    const sess = getActiveSession();

    const fileAck = files.length
      ? `Mình đã nhận ${files.length} tệp đính kèm (${files.map((f) => f.name).join(", ")}), hiện tính năng đọc ảnh/tệp vẫn đang ở chế độ Demo nha. `
      : "";

    if (!text && files.length) {
      return { text: `${fileAck}Bạn nhắn thêm nhu cầu hoặc ngân sách hôm nay để mình lên thực đơn giúp bạn nhé!` };
    }

    // 1. Ưu tiên gọi Backend Stateful Dialogue Manager (/chat) khi FastAPI đang kết nối
    if (api.supportsChatEndpoint()) {
      try {
        const todayEntries = filterDiaryByPeriod(userData.diary || [], "day");
        const consumedMealsApi = {};
        todayEntries.forEach((entry) => {
          const refDish = entry.foodId ? DISHES_BY_ID[entry.foodId] : findDishByQuery(entry.name);
          if (!refDish) return;
          const slot = entry.slot || refDish.slot || "Bữa sáng";
          const apiMeal = cfg.SLOT_TO_API_MEAL[slot];
          if (apiMeal && apiMeal !== "snack" && !consumedMealsApi[apiMeal] && refDish.apiMeals?.includes(apiMeal)) {
            consumedMealsApi[apiMeal] = refDish.id;
          }
        });

        const activeMenuCard = userData.currentMenu ? planToMealCard(userData.currentMenu) : null;
        const chatRes = await api.requestChat({
          sessionId: getServerSessionId(sess),
          sessionState: sess?.sessionState || null,
          activeMenu: activeMenuCard,
          message: text,
          profile: userData.profile,
          budget: params.budget,
          feedbackMap: userData.feedbackMap,
          feedbackTimestamps: userData.feedbackTimestamps,
          consumedMeals: consumedMealsApi,
          avoidFoodIds: getYesterdayFoodIds(),
        });

        if (sess && chatRes?.session_state) {
          sess.sessionState = chatRes.session_state;
          // Đồng bộ ngân sách/mục tiêu nếu người dùng vừa cập nhật bằng lời nói trong chat
          const sp = chatRes.session_state.profile;
          if (sp) {
            if (Number(sp.budget) > 0 && Number(sp.budget) !== Number(userData.profile.dailyBudget)) {
              userData.profile.dailyBudget = Number(sp.budget);
              menuCtrl.syncInputsFromProfile(userData.profile);
            }
            if (Number(sp.calories_target) > 0 && Number(sp.calories_target) !== Number(userData.profile.targetKcal)) {
              userData.profile.targetKcal = Math.round(Number(sp.calories_target));
              menuCtrl.syncInputsFromProfile(userData.profile);
            }
            // Dị ứng khai trong chat phải vào hồ sơ, nếu không nút "Đổi món"/"Tối ưu" sẽ không biết
            if (Array.isArray(sp.allergies) && sp.allergies.join(", ") !== String(userData.profile.allergies || "")) {
              userData.profile.allergies = sp.allergies.join(", ");
              const allergyInput = document.getElementById("pf-allergies");
              if (allergyInput) allergyInput.value = userData.profile.allergies;
            }
          }
        }

        // Đồng bộ thực đơn mới thẳng sang Ngăn thực đơn bên trái (☰)
        // Phương án tham khảo của lượt đổi bữa bị từ chối chỉ hiện trong chat, không ghi đè thực đơn đang dùng
        const isReferenceOnly = chatRes?.meal_card?.tech_details?.status === "AlternativePlan" && Boolean(userData.currentMenu);
        (chatRes?.multiday_cards || []).forEach((c) => {
          c._status = api.assessMultidayCard(c, { engineResult: chatRes.engine_result, commitGuard: chatRes.commit_guard });
        });
        if (isReferenceOnly) {
          menuCtrl.showSituation("Yêu cầu chưa đạt đủ ràng buộc. Thực đơn đang dùng được giữ nguyên; phương án tham khảo nằm trong khung chat.", "warn");
        } else if (chatRes?.meal_card && chatRes.meal_card.meals?.length) {
          const syncedPlan = api.mealCardToMenuPlan(chatRes.meal_card, userData.profile.priority, {
            engineResult: chatRes.engine_result,
            commitGuard: chatRes.commit_guard,
          });
          if (syncedPlan) {
            userData.currentMenu = syncedPlan;
            menuCtrl.showSituation(syncedPlan.specialMsg, syncedPlan.feasible ? "info" : "warn");
            menuCtrl.renderMenu(syncedPlan, userData.feedbackMap);
          }
        } else if (Array.isArray(chatRes?.multiday_cards) && chatRes.multiday_cards.length) {
          const firstDay = chatRes.multiday_cards[0];
          const syncedPlan = api.mealCardToMenuPlan(firstDay, userData.profile.priority);
          if (syncedPlan) {
            userData.currentMenu = syncedPlan;
            menuCtrl.showSituation(`Đang hiển thị Ngày 1 trong lịch ${chatRes.multiday_cards.length} ngày.`, "info");
            menuCtrl.renderMenu(syncedPlan, userData.feedbackMap);
          }
        }

        if (chatRes?.session_saved === false) {
          menuCtrl.showSituation("Máy chủ chưa lưu được phiên này. Bạn vẫn dùng tiếp được, nhưng nội dung chat có thể mất khi máy chủ khởi động lại.", "warn");
        }
        if (chatRes?.meal_card) {
          chatRes.meal_card._status = api.assessMealCard(chatRes.meal_card, {
            engineResult: chatRes.engine_result,
            commitGuard: chatRes.commit_guard,
          });
        }
        return {
          text: `${fileAck}${chatRes.reply || "Mình đã xử lý xong yêu cầu của bạn rồi nha."}`,
          mealCard: chatRes.meal_card || null,
          multidayCards: chatRes.multiday_cards || null,
        };
      } catch (err) {
        if (err?.network) headerCtrl.setApiStatus(false, 0);
        if (!offlineDemoAllowed()) {
          // Lỗi 400/422 là lỗi dữ liệu -> báo đúng lỗi; lỗi mạng -> báo máy chủ chưa sẵn sàng
          return { text: err?.network ? cfg.OFFLINE_MESSAGE : `Mình chưa xử lý được yêu cầu: ${err.message}` };
        }
        showToast(`Backend chưa phản hồi (${err.message}) — chuyển sang chế độ Demo offline.`, "warn");
      }
    }

    // Không có backend và không bật Demo offline -> không tự sinh câu trả lời/thực đơn
    if (!offlineDemoAllowed()) {
      return { text: cfg.OFFLINE_MESSAGE };
    }

    // 2. Fallback Demo Offline (khi chưa bật FastAPI) — giữ giọng văn tự nhiên & Thẻ thực đơn
    if (
      lower.includes("dư") ||
      lower.includes("bao nhiêu tiền") ||
      lower.includes("đã chi") ||
      lower.includes("đã ăn bao nhiêu") ||
      (lower.includes("ngân sách") && !lower.includes("tối ưu"))
    ) {
      const remMoneyText =
        m.remainingBudget >= 0
          ? `còn dư ${formatShortMoney(m.remainingBudget)}`
          : `vượt nhẹ ${formatShortMoney(Math.abs(m.remainingBudget))}`;
      const remKcalText =
        m.remainingKcal >= 0
          ? `còn thiếu khoảng ${m.remainingKcal} kcal`
          : `nhỉnh hơn mục tiêu ${Math.abs(m.remainingKcal)} kcal`;
      return {
        text: `${fileAck}Tính tới giờ hôm nay bạn đã ghi ${m.recordCount} bữa với tổng chi ${formatVnd(m.spent)} trên ngân sách ${formatVnd(m.budget)} (${remMoneyText}). Năng lượng đã nạp là ${m.kcalActual} / ${m.targetKcal} kcal (${remKcalText}), gồm ${m.protein}g đạm, ${m.carbs}g tinh bột và ${m.lipid}g chất béo.`,
      };
    }

    if (lower.includes("tối ưu lại") || lower.includes("bữa còn lại") || lower.includes("replan") || lower.includes("đã ăn rồi")) {
      userData.currentMenu = await runReplan(params);
      menuCtrl.showSituation(userData.currentMenu.specialMsg, userData.currentMenu.feasible ? "info" : "warn");
      menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);
      return {
        text: `${fileAck}Mình đã giữ lại các bữa bạn đã ăn hôm nay và tính lại các bữa còn lại cho vừa vặn ngân sách ${formatShortMoney(userData.currentMenu.totalCost)} nha.`,
        mealCard: planToMealCard(userData.currentMenu),
      };
    }

    if (lower.includes("đổi ") || lower.includes("thay thế") || lower.includes("thay món")) {
      const slot = extractSlotFromText(lower);
      // Hỗ trợ nhanh đổi sang nhóm Trái cây ngay cả ở chế độ Offline
      if (lower.includes("trái cây") || lower.includes("hoa quả")) {
        if (!userData.currentMenu) userData.currentMenu = await runOptimize(params);
        const idx = userData.currentMenu.meals.findIndex((x) => x.slot === slot);
        const fruits = ALL_DISHES.filter((d) => d.category === "Trái cây");
        if (idx >= 0 && fruits.length) {
          const picked = fruits[Math.floor(Math.random() * fruits.length)];
          userData.currentMenu.meals[idx] = { ...picked, dishId: picked.id, slot, servings: 1, mealStatus: "recommended" };
          recalcMenuTotals(userData.currentMenu);
          menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);
          return {
            text: `${fileAck}Ok nha, mình đã đổi ${slot.toLowerCase()} sang ${picked.name} (nhóm Trái cây) và giữ nguyên các bữa còn lại cho bạn.`,
            mealCard: planToMealCard(userData.currentMenu),
          };
        }
      }
      const swapped = await runSwapMeal(slot);
      if (swapped) {
        menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);
        return {
          text: `${fileAck}Mình đã đổi ${slot.toLowerCase()} từ ${swapped.oldDish.name} sang ${swapped.newDish.name} rồi nè, tổng cả ngày bây giờ khoảng ${formatShortMoney(userData.currentMenu.totalCost)}.`,
          mealCard: planToMealCard(userData.currentMenu),
        };
      }
    }

    if (lower.includes("thèm") || lower.includes("muốn ăn")) {
      const dishQuery = text.replace(/.*(?:thèm|muốn ăn)\s*/i, "").replace(/[.?!]+$/, "").trim();
      menuCtrl.setCravingInput(dishQuery);
      userData.currentMenu = await runOptimize({ ...params, craving: dishQuery });
      menuCtrl.showSituation(userData.currentMenu.specialMsg, userData.currentMenu.cravingIncluded ? "info" : "warn");
      menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);

      if (userData.currentMenu.cravingIncluded === false) {
        return {
          text: `${fileAck}${userData.currentMenu.specialMsg || `Ngân sách hiện tại hơi chặt để đưa ${dishQuery} vào thực đơn. Mình tạm gửi phương án nhẹ ví hơn bên dưới nhé.`}`,
          mealCard: planToMealCard(userData.currentMenu),
        };
      }
      const label = userData.currentMenu.cravingDishName || dishQuery;
      return {
        text: `${fileAck}Mình đã xếp xong thực đơn hôm nay có món ${label} bạn thích rồi nè — cả ngày hết khoảng ${formatShortMoney(userData.currentMenu.totalCost)} với ${Math.round(userData.currentMenu.totalKcal)} kcal.`,
        mealCard: planToMealCard(userData.currentMenu),
      };
    }

    let nextPriority = params.priority;
    if (lower.includes("tiết kiệm") || lower.includes("rẻ")) nextPriority = "max_saving";
    else if (lower.includes("cân bằng")) nextPriority = "balanced";
    else if (lower.includes("đa dạng")) nextPriority = "diverse";
    else if (lower.includes("khẩu vị")) nextPriority = "taste_first";

    menuCtrl.setActivePriorityChip(nextPriority);
    userData.profile.priority = nextPriority;
    userData.currentMenu = await runOptimize({ ...params, priority: nextPriority, craving: "" });
    menuCtrl.showSituation(userData.currentMenu.specialMsg, userData.currentMenu.feasible ? "info" : "warn");
    menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);

    return {
      text: `${fileAck}Mình lên xong thực đơn hôm nay theo kiểu ${userData.currentMenu.label.toLowerCase()} rồi nè — tổng khoảng ${formatShortMoney(userData.currentMenu.totalCost)} và ${Math.round(userData.currentMenu.totalKcal)} kcal. Bạn muốn đổi riêng bữa nào cứ bấm nút Đổi ngay trên thẻ nhé.`,
      mealCard: planToMealCard(userData.currentMenu),
    };
  }

  async function checkBackendConnection(notify = false, { waitForWakeUp = false } = {}) {
    let res = await api.checkHealth();
    if (!res.ok && waitForWakeUp) {
      const detail = document.getElementById("api-detail-note");
      headerCtrl.setApiStatus(false, 0);
      showToast("Đang đánh thức máy chủ, có thể mất khoảng 1 phút...", "warn", 6000);
      res = await api.waitForBackend({
        onWaiting(attempt, elapsedMs) {
          if (detail) detail.textContent = `Đang chờ máy chủ khởi động... (${Math.round(elapsedMs / 1000)} giây)`;
        },
      });
    }
    headerCtrl.setApiStatus(res.ok, res.data?.food_records || 177);
    const detailNote = document.getElementById("api-detail-note");
    if (detailNote) {
      detailNote.textContent = res.ok
        ? `✅ Đã kết nối FastAPI (${api.getBaseUrl()}) — V${res.data?.engine_version || "3.0"} · Bộ giải ${res.data?.solver_backend || "MILP"} (${res.data?.food_records || 177} món).`
        : offlineDemoAllowed()
          ? `Đang chạy chế độ Demo Offline (177 món V3). Chưa kết nối được tới ${api.getBaseUrl()}.`
          : `Chưa kết nối được tới máy chủ ${api.getBaseUrl()}. Bấm nút trạng thái để thử lại.`;
    }
    if (notify) {
      showToast(
        res.ok
          ? "Đã kết nối thành công FastAPI MILP + Dialogue V3!"
          : offlineDemoAllowed()
            ? "Chưa thấy FastAPI chạy — tiếp tục dùng Demo offline."
            : "Chưa kết nối được máy chủ. Bạn thử lại sau ít phút nhé.",
        res.ok ? "success" : "warn"
      );
    }
  }

  const headerCtrl = initHeaderModule({
    onSelectTab(tabName) {
      document.querySelectorAll(".workspace-view").forEach((sec) => {
        sec.classList.toggle("hidden", sec.id !== `tab-${tabName}`);
      });
      if (tabName === "dashboard") {
        const activePeriod = document.querySelector(".dash-period-btn.active")?.dataset.period || "day";
        renderDashboard(activePeriod);
      }
      if (tabName === "diary") renderDiary();
      if (tabName === "catalog") renderCatalog();
      if (tabName === "profile") fillProfileForm();
    },
    onCheckApi(notify) {
      checkBackendConnection(notify);
    },
    onLogout() {
      persistAccountData();
      document.getElementById("chat-screen")?.classList.add("hidden");
      document.getElementById("login-screen")?.classList.remove("hidden");
      showToast("Đã đăng xuất an toàn.");
    },
  });

  const menuCtrl = initMenuModule({
    formatVnd,
    escapeHtml,
    getDishes: () => ALL_DISHES,
    getProfile: () => userData?.profile || {},
    getAvoidFoodIds: () => getYesterdayFoodIds(),
    async onOptimize(params) {
      userData.profile.dailyBudget = params.budget;
      userData.profile.targetKcal = params.targetKcal;
      userData.profile.priority = params.priority;
      userData.currentMenu = await runOptimize(params);
      menuCtrl.showSituation(userData.currentMenu.specialMsg, userData.currentMenu.feasible ? "info" : "warn");
      menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);
      persistAccountData();
      showToast("Đã tối ưu thực đơn mới!");
    },
    async onReoptimizeAfterEaten(params) {
      userData.currentMenu = await runReplan(params);
      menuCtrl.showSituation(userData.currentMenu.specialMsg, userData.currentMenu.feasible ? "info" : "warn");
      menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);
      persistAccountData();
      showToast("Đã tái tối ưu các bữa còn lại!");
    },
    async onSwapMeal(slotName, mealIdx) {
      const res = await runSwapMeal(slotName, mealIdx);
      if (res) {
        menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);
        persistAccountData();
        showToast(`Đã đổi ${slotName} sang ${res.newDish.name}.`);
      }
    },
    onQuickFeedback(dishId, fb) {
      const prev = userData.feedbackMap[dishId];
      const next = prev === fb ? "" : fb;
      userData.feedbackMap[dishId] = next;
      if (next) userData.feedbackTimestamps[dishId] = new Date().toISOString();

      if (next === "eaten") {
        const todayKey = `${getTodayLocalIso(false)}::${dishId}`;
        if (!userData.eatenLoggedDates[todayKey]) {
          const dish = DISHES_BY_ID[dishId];
          if (dish) {
            userData.diary.unshift({
              id: "dl_" + Date.now(),
              foodId: dish.id,
              name: dish.name,
              slot: dish.slot || "Bữa trưa",
              time: getTodayLocalIso(true),
              servings: 1,
              cost: dish.price,
              kcal: dish.kcal,
              protein: dish.protein,
              carbs: dish.carbs,
              lipid: dish.lipid,
            });
            userData.eatenLoggedDates[todayKey] = true;
            showToast(`Đã ghi nhận "${dish.name}" vào nhật ký hôm nay.`);
          }
        } else {
          showToast("Món này đã được ghi vào nhật ký hôm nay rồi.", "warn");
        }
      }

      menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);
      persistAccountData();
    },
    onSelectPlan(plan) {
      userData.currentMenu = plan;
      userData.profile.priority = plan.priority;
      userData.savedMenus.unshift({
        id: "mh_" + Date.now(),
        time: new Date().toLocaleString("vi-VN"),
        label: plan.label,
        totalCost: plan.totalCost,
        totalKcal: plan.totalKcal,
        favorite: false,
      });
      persistAccountData();
      showToast(`Đã áp dụng phương án "${plan.label}".`);
    },
    onSaveFavoriteMenu(plan) {
      const target = plan || userData.currentMenu;
      if (!target) return;
      userData.savedMenus.unshift({
        id: "mh_" + Date.now(),
        time: new Date().toLocaleString("vi-VN"),
        label: target.label,
        totalCost: target.totalCost,
        totalKcal: target.totalKcal,
        favorite: true,
      });
      menuCtrl.showSituation("Đã lưu thực đơn vào danh sách Yêu thích ★", "info");
      renderDiary();
      persistAccountData();
      showToast("Đã lưu thực đơn yêu thích ★");
    },
    onNewSession() {
      const id = "s_" + Date.now();
      userData.sessions.unshift({
        id,
        serverSessionId: newServerSessionId(),
        title: `Cuộc trò chuyện #${userData.sessions.length + 1}`,
        messages: [],
        sessionState: null,
      });
      userData.activeSessionId = id;
      menuCtrl.renderSessions(userData.sessions, userData.activeSessionId);
      renderMessages();
      headerCtrl.setDrawerOpen(false);
      persistAccountData();
    },
    onSelectSession(id) {
      userData.activeSessionId = id;
      menuCtrl.renderSessions(userData.sessions, userData.activeSessionId);
      renderMessages();
      headerCtrl.setDrawerOpen(false);
      persistAccountData();
    },
  });

  function getActiveSession() {
    return userData.sessions.find((s) => s.id === userData.activeSessionId) || userData.sessions[0];
  }

  // Mỗi cuộc trò chuyện có mã phiên ngẫu nhiên riêng gửi lên server (không dùng chung default_session
  // hay guest_demo::s1). Mã được lưu trong localStorage cùng cuộc trò chuyện.
  function newServerSessionId() {
    if (window.crypto?.randomUUID) return `nb-${window.crypto.randomUUID()}`;
    const rnd = Array.from(window.crypto?.getRandomValues?.(new Uint8Array(16)) || [], (b) =>
      b.toString(16).padStart(2, "0")
    ).join("");
    return `nb-${rnd || `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`}`;
  }

  function getServerSessionId(sess) {
    if (!sess) return null;
    if (!sess.serverSessionId) {
      sess.serverSessionId = newServerSessionId();
      persistAccountData();
    }
    return sess.serverSessionId;
  }

  function offlineDemoAllowed() {
    return Boolean(cfg.ALLOW_OFFLINE_DEMO);
  }

  // Thực đơn rỗng có trạng thái rõ ràng khi không có backend (không tự sinh số liệu)
  function offlinePlaceholderPlan(params = {}, reason = "") {
    return {
      solver: "Chưa kết nối",
      status: "Offline",
      feasible: false,
      statusReasons: [cfg.OFFLINE_MESSAGE],
      offline: true,
      label: "Chưa có thực đơn",
      budget: Number(params.budget || userData?.profile?.dailyBudget || 0),
      targetKcal: Number(params.targetKcal || userData?.profile?.targetKcal || 0),
      totalCost: 0,
      totalKcal: 0,
      totalProtein: 0,
      totalCarbs: 0,
      totalLipid: 0,
      meals: [],
      reason: "",
      specialMsg: reason ? `${cfg.OFFLINE_MESSAGE} (${reason})` : cfg.OFFLINE_MESSAGE,
    };
  }

  function markOfflineDemo(plan) {
    if (!plan) return plan;
    plan.offline = true;
    plan.feasible = false;
    plan.label = `[Demo offline] ${plan.label || "Thực đơn"}`;
    plan.specialMsg = `Demo offline – không phải kết quả MILP từ máy chủ. ${plan.specialMsg || ""}`.trim();
    return plan;
  }

  function buildMealCardElement(card, dayNumber = null) {
    const wrap = document.createElement("div");
    wrap.className = "chat-meal-card";
    const s = card.summary || {};

    const head = document.createElement("div");
    head.className = "chat-meal-card-head";
    const cardStatus = card._status || api.assessMealCard(card);
    const baseTitle = dayNumber ? `Thực đơn Ngày ${dayNumber}` : "Thực đơn đề xuất hôm nay";
    const titleLabel = cardStatus.feasible ? baseTitle : `${baseTitle} (phương án tham khảo)`;
    head.innerHTML = `
      <span class="chat-meal-card-title">${escapeHtml(titleLabel)}</span>
      <span class="chat-meal-card-totals">${formatVnd(s.total_cost)} · ${Math.round(Number(s.total_calories || 0)).toLocaleString("en-US")} kcal</span>
    `;
    wrap.appendChild(head);

    if (!cardStatus.feasible) {
      const warn = document.createElement("div");
      warn.className = "chat-meal-card-warn";
      warn.style.cssText = "margin:6px 0;padding:6px 10px;border-radius:8px;background:#fff4e5;color:#8a4b00;font-size:13px;";
      warn.textContent = `⚠ Chưa đạt yêu cầu: ${cardStatus.reasons.join(" ")} Bạn cân nhắc trước khi áp dụng.`;
      wrap.appendChild(warn);
    }

    const rows = document.createElement("div");
    rows.className = "chat-meal-rows";
    (card.meals || []).forEach((item) => {
      const row = document.createElement("div");
      row.className = "chat-meal-row";
      const qtyBadge = Number(item.quantity || 1) > 1 ? ` (×${item.quantity})` : "";
      const eatenBadge = item.meal_status === "consumed" ? " · Đã ăn" : "";
      const catSub = item.category ? ` · ${escapeHtml(item.category)}` : "";

      row.innerHTML = `
        <div class="chat-meal-left">
          <span class="chat-meal-slot">${escapeHtml(item.slot || item.meal)}${eatenBadge}</span>
          <span class="chat-meal-name">${escapeHtml(item.food_name)}${qtyBadge}</span>
          <span class="chat-meal-sub">${Math.round(Number(item.calories || 0))} kcal${catSub}</span>
        </div>
        <div class="chat-meal-right">
          <span class="chat-meal-price">${formatVnd(item.price)}</span>
          <button type="button" class="chat-swap-mini-btn">Đổi</button>
        </div>
      `;

      row.querySelector(".chat-swap-mini-btn")?.addEventListener("click", () => {
        const slotVi = cfg.API_MEAL_TO_SLOT[item.meal] || item.slot || "bữa tối";
        const promptMsg = dayNumber
          ? `Hãy thay đổi ${slotVi.toLowerCase()} ngày thứ ${dayNumber} nhưng giữ nguyên các bữa còn lại`
          : `Đổi món ${slotVi.toLowerCase()} giúp mình`;
        chatbotCtrl.sendPrompt(promptMsg);
      });

      rows.appendChild(row);
    });
    wrap.appendChild(rows);

    // Thanh dinh dưỡng thuần tiếng Việt (Đạm / Tinh bột / Chất béo — không dùng P/C/L)
    const macroStrip = document.createElement("div");
    macroStrip.className = "chat-macro-strip";
    macroStrip.innerHTML = `
      <span class="chat-macro-pill">Đạm ${Number(s.total_protein || 0).toFixed(1)}g</span>
      <span class="chat-macro-pill">Tinh bột ${Number(s.total_carbs || 0).toFixed(1)}g</span>
      <span class="chat-macro-pill">Chất béo ${Number(s.total_fat || 0).toFixed(1)}g</span>
    `;
    wrap.appendChild(macroStrip);

    // Mục gấp gọn Chi tiết tối ưu MILP cho giám khảo / người muốn kiểm tra kỹ thuật
    if (card.tech_details) {
      const td = card.tech_details;
      const allPass = td.validation?.all_pass;
      const details = document.createElement("details");
      details.className = "tech-details-box";
      details.innerHTML = `
        <summary>Xem chi tiết tối ưu (MILP)</summary>
        <div class="tech-details-body">
          <div><strong>Bộ giải:</strong> ${escapeHtml(td.solver || "MILP")} · <strong>Trạng thái:</strong> ${escapeHtml(td.status || "Optimal")}</div>
          <div><strong>Kiểm định ràng buộc:</strong> ${allPass === true && cardStatus.feasible ? "✅ Đạt các ràng buộc ngân sách, năng lượng & đa lượng đã mô hình hóa" : "⚠ Chưa đạt – phương án tham khảo"}</div>
          ${td.commit_guard_verified === true ? `<div><strong>Commit Guard (Catalog V3):</strong> ✅ Đã đối chiếu độc lập ${td.commit_guard_checked_items || 0} món (0% ảo giác)</div>` : ""}
          ${td.latency_ms ? `<div><strong>Thời gian xử lý:</strong> ${td.latency_ms} ms</div>` : ""}
        </div>
      `;
      wrap.appendChild(details);
    }

    return wrap;
  }

  function buildMultidayCardElement(cards) {
    const container = document.createElement("div");
    container.style.marginTop = "10px";

    const tabs = document.createElement("div");
    tabs.className = "multiday-tabs";

    const slotHolder = document.createElement("div");
    let activeIdx = 0;

    function renderDay(idx) {
      activeIdx = idx;
      tabs.querySelectorAll(".multiday-tab-btn").forEach((b, i) => b.classList.toggle("active", i === idx));
      slotHolder.innerHTML = "";
      const dayObj = cards[idx];
      if (dayObj) {
        slotHolder.appendChild(buildMealCardElement(dayObj, dayObj.day));
      }
    }

    cards.forEach((d, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `multiday-tab-btn ${idx === 0 ? "active" : ""}`;
      btn.textContent = `Ngày ${d.day}`;
      btn.addEventListener("click", () => {
        renderDay(idx);
        const synced = api.mealCardToMenuPlan(d, userData.profile.priority);
        if (synced) {
          userData.currentMenu = synced;
          menuCtrl.renderMenu(synced, userData.feedbackMap);
        }
      });
      tabs.appendChild(btn);
    });

    container.append(tabs, slotHolder);
    renderDay(0);
    return container;
  }

  function renderMessages() {
    const list = document.getElementById("messages-list");
    if (!list) return;
    const sess = getActiveSession();
    list.innerHTML = "";

    (sess?.messages || []).forEach((m, idx) => {
      const div = document.createElement("div");
      div.className = `msg-bubble ${m.role}`;

      const body = document.createElement("div");
      body.className = "msg-text-body";
      body.textContent = m.text || "";
      div.appendChild(body);

      if (m.role === "bot") {
        if (Array.isArray(m.multidayCards) && m.multidayCards.length) {
          div.appendChild(buildMultidayCardElement(m.multidayCards));
        } else if (m.mealCard && Array.isArray(m.mealCard.meals) && m.mealCard.meals.length) {
          div.appendChild(buildMealCardElement(m.mealCard));
        }

        const tools = document.createElement("div");
        tools.className = "msg-tools";

        const copyBtn = document.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "btn-3d btn-ghost";
        copyBtn.textContent = "Sao chép";
        copyBtn.addEventListener("click", async () => {
          try {
            let copyText = m.text || "";
            if (m.mealCard?.meals?.length) {
              const lines = m.mealCard.meals.map((x) => `${x.slot}: ${x.food_name} (${formatVnd(x.price)}, ${Math.round(x.calories)} kcal)`);
              copyText += "\n" + lines.join("\n");
            }
            await navigator.clipboard?.writeText(copyText);
            copyBtn.textContent = "Đã sao chép ✓";
            setTimeout(() => {
              copyBtn.textContent = "Sao chép";
            }, 1500);
          } catch {
            showToast("Trình duyệt không cho phép sao chép tự động.", "warn");
          }
        });

        const retryBtn = document.createElement("button");
        retryBtn.type = "button";
        retryBtn.className = "btn-3d btn-ghost";
        retryBtn.textContent = "Thử lại";
        retryBtn.addEventListener("click", () => {
          const prevUser = sess.messages.slice(0, idx).reverse().find((x) => x.role === "user");
          if (prevUser) handleSendMessage(prevUser.rawText || prevUser.text, []);
        });

        tools.append(copyBtn, retryBtn);
        div.appendChild(tools);
      }

      list.appendChild(div);
    });
    list.scrollTop = list.scrollHeight;
  }

  async function handleSendMessage(text, files = []) {
    const sess = getActiveSession();
    if (!sess) return;
    if (sess.messages.length <= 1 && text) {
      sess.title = text.slice(0, 28);
    }
    const fileNote = files.length ? ` [Đính kèm: ${files.map((f) => f.name).join(", ")}]` : "";
    sess.messages.push({
      role: "user",
      rawText: text,
      text: `${text}${fileNote}`.trim(),
    });
    renderMessages();

    const delayMs = api.isConnected() ? 0 : 180;
    await new Promise((r) => setTimeout(r, delayMs));

    try {
      const replyObj = await generateSmartBotReply(text, files);
      const botMsg =
        typeof replyObj === "string"
          ? { role: "bot", text: replyObj }
          : {
              role: "bot",
              text: replyObj.text || "",
              mealCard: replyObj.mealCard || null,
              multidayCards: replyObj.multidayCards || null,
            };
      sess.messages.push(botMsg);
    } catch (err) {
      sess.messages.push({ role: "bot", text: `Có lỗi nhỏ khi xử lý yêu cầu: ${err.message}` });
    } finally {
      chatbotCtrl.setThinking(false);
      menuCtrl.renderSessions(userData.sessions, userData.activeSessionId);
      renderMessages();
      persistAccountData();
    }
  }

  const chatbotCtrl = initChatbotModule({
    getDishes: () => ALL_DISHES,
    formatVnd,
    escapeHtml,
    onSendMessage: handleSendMessage,
    onClearChat() {
      const sess = getActiveSession();
      if (sess) {
        const oldSid = sess.serverSessionId;
        sess.messages = [];
        sess.sessionState = null;
        sess.serverSessionId = newServerSessionId();
        renderMessages();
        persistAccountData();
        showToast("Đã xóa nội dung cuộc trò chuyện.");
        if (oldSid) {
          api.resetSession(oldSid).then((ok) => {
            if (!ok) showToast("Chưa xóa được phiên cũ trên máy chủ (đã chuyển sang phiên mới).", "warn");
          });
        }
      }
    },
  });

  const PERIOD_LABELS = { day: "Hôm nay", week: "7 ngày", month: "30 ngày" };

  function renderDashboard(period = "day") {
    const m = computeMetrics(period);
    const label = PERIOD_LABELS[period] || "Hôm nay";
    const overBudget = m.remainingBudget < 0;

    document.getElementById("dash-kpis").innerHTML = `
      <div class="kpi-box">
        <div class="muted-note">Ngân sách (${label})</div>
        <div class="kpi-val">${formatVnd(m.budget)}</div>
      </div>
      <div class="kpi-box">
        <div class="muted-note">Đã chi (${m.recordCount} bữa)</div>
        <div class="kpi-val">${formatVnd(m.spent)}</div>
      </div>
      <div class="kpi-box">
        <div class="muted-note">${overBudget ? "Vượt ngân sách" : "Còn lại"}</div>
        <div class="kpi-val ${overBudget ? "over" : ""}">${formatVnd(Math.abs(m.remainingBudget))}</div>
      </div>
      <div class="kpi-box">
        <div class="muted-note">Năng lượng (${label})</div>
        <div class="kpi-val">${m.kcalActual.toLocaleString("en-US")} / ${m.targetKcal.toLocaleString("en-US")} kcal</div>
      </div>
    `;

    const pPct = Math.min(100, Math.round((m.protein / Math.max(1, m.proteinTarget)) * 100));
    const cPct = Math.min(100, Math.round((m.carbs / Math.max(1, m.carbsTarget)) * 100));
    const lPct = Math.min(100, Math.round((m.lipid / Math.max(1, m.lipidTarget)) * 100));

    document.getElementById("dash-macros").innerHTML = `
      <div>
        <div class="macro-row-head"><span>Chất đạm (Protein)</span><span>${m.protein}g / ${m.proteinTarget}g (${pPct}%)</span></div>
        <div class="macro-bar-track"><div class="macro-bar-fill" style="width:${pPct}%"></div></div>
      </div>
      <div>
        <div class="macro-row-head"><span>Tinh bột (Carbohydrate)</span><span>${m.carbs}g / ${m.carbsTarget}g (${cPct}%)</span></div>
        <div class="macro-bar-track"><div class="macro-bar-fill" style="width:${cPct}%"></div></div>
      </div>
      <div>
        <div class="macro-row-head"><span>Chất béo (Lipid)</span><span>${m.lipid}g / ${m.lipidTarget}g (${lPct}%)</span></div>
        <div class="macro-bar-track"><div class="macro-bar-fill" style="width:${lPct}%"></div></div>
      </div>
    `;

    const likedCount = Object.values(userData.feedbackMap).filter((v) => v === "like").length;
    const priorityVi = cfg.PRIORITY_LABELS[userData.profile.priority] || userData.profile.priority;
    document.getElementById("dash-trends").textContent =
      `Tổng quan ${label}: ${m.recordCount} bản ghi ăn uống • Hồ sơ khẩu vị: ${likedCount} món yêu thích • Chế độ ưu tiên: ${priorityVi}.`;
  }

  document.querySelectorAll(".dash-period-btn").forEach((b) => {
    b.addEventListener("click", () => {
      document.querySelectorAll(".dash-period-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      renderDashboard(b.dataset.period);
    });
  });

  function renderDiary() {
    const timeEl = document.getElementById("diary-time");
    if (timeEl && !timeEl.value) timeEl.value = getTodayLocalIso(true);

    const dList = document.getElementById("diary-list");
    if (dList) {
      dList.innerHTML = userData.diary.length
        ? userData.diary
            .map(
              (r) => `
          <div class="record-row">
            <div>
              <strong>${escapeHtml(r.name)}</strong> • ${r.servings} khẩu phần • ${escapeHtml((r.time || "").replace("T", " "))}
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <span><strong>${formatVnd(Number(r.cost || 0) * Number(r.servings || 1))}</strong> • ${Math.round(Number(r.kcal || 0) * Number(r.servings || 1))} kcal</span>
              <button type="button" class="btn-3d btn-ghost edit-diary-btn" data-id="${escapeHtml(r.id)}">Sửa</button>
              <button type="button" class="btn-3d btn-ghost del-diary-btn" data-id="${escapeHtml(r.id)}">Xóa</button>
            </div>
          </div>
        `
            )
            .join("")
        : `<div class="muted-note">Chưa có món nào trong nhật ký.</div>`;

      dList.querySelectorAll(".del-diary-btn").forEach((b) => {
        b.addEventListener("click", () => {
          userData.diary = userData.diary.filter((x) => x.id !== b.dataset.id);
          renderDiary();
          persistAccountData();
          showToast("Đã xóa mục khỏi nhật ký.");
        });
      });

      dList.querySelectorAll(".edit-diary-btn").forEach((b) => {
        b.addEventListener("click", () => {
          const item = userData.diary.find((x) => x.id === b.dataset.id);
          if (!item) return;
          openModal({
            title: `Chỉnh sửa: ${item.name}`,
            bodyHtml: `
              <div class="field-1d">
                <label for="edit-diary-cost">Chi phí / khẩu phần (đ)</label>
                <input id="edit-diary-cost" type="number" min="0" step="1" value="${Number(item.cost || 0)}" />
              </div>
              <div class="field-1d">
                <label for="edit-diary-servings">Số khẩu phần</label>
                <input id="edit-diary-servings" type="number" min="0.5" step="0.5" value="${Number(item.servings || 1)}" />
              </div>
              <div class="field-1d">
                <label for="edit-diary-kcal">Năng lượng / khẩu phần (kcal)</label>
                <input id="edit-diary-kcal" type="number" min="0" step="any" value="${Number(item.kcal || 0)}" />
              </div>
            `,
            buttons: [
              { label: "Hủy", className: "btn-1d btn-ghost" },
              {
                label: "Lưu thay đổi",
                className: "btn-1d btn-secondary-sm",
                onClick() {
                  const newCost = Number(document.getElementById("edit-diary-cost")?.value);
                  const newServings = Number(document.getElementById("edit-diary-servings")?.value);
                  const newKcal = Number(document.getElementById("edit-diary-kcal")?.value);
                  if (Number.isFinite(newCost) && newCost >= 0) item.cost = newCost;
                  if (Number.isFinite(newServings) && newServings > 0) item.servings = newServings;
                  if (Number.isFinite(newKcal) && newKcal >= 0) item.kcal = newKcal;
                  renderDiary();
                  persistAccountData();
                  showToast("Đã cập nhật nhật ký ăn uống.");
                },
              },
            ],
          });
        });
      });
    }

    const mList = document.getElementById("menu-history-list");
    if (mList) {
      mList.innerHTML = userData.savedMenus.length
        ? userData.savedMenus
            .map(
              (m) => `
          <div class="record-row">
            <div><strong>${escapeHtml(m.label)}</strong> ${m.favorite ? "★ Yêu thích" : ""} • ${escapeHtml(m.time)}</div>
            <div style="display:flex;align-items:center;gap:8px;">
              <span>${formatVnd(m.totalCost)} • ${Math.round(m.totalKcal)} kcal</span>
              <button type="button" class="btn-3d btn-ghost del-saved-menu-btn" data-id="${escapeHtml(m.id)}">Xóa</button>
            </div>
          </div>
        `
            )
            .join("")
        : `<div class="muted-note">Chưa có thực đơn nào được lưu.</div>`;

      mList.querySelectorAll(".del-saved-menu-btn").forEach((b) => {
        b.addEventListener("click", () => {
          userData.savedMenus = userData.savedMenus.filter((x) => x.id !== b.dataset.id);
          renderDiary();
          persistAccountData();
        });
      });
    }
  }

  document.getElementById("diary-dish-name")?.addEventListener("change", (e) => {
    const matched = ALL_DISHES.find((d) => d.name.toLowerCase() === e.target.value.trim().toLowerCase());
    if (!matched) return;
    const costEl = document.getElementById("diary-cost");
    const kcalEl = document.getElementById("diary-kcal");
    if (costEl) costEl.value = matched.price;
    if (kcalEl) kcalEl.value = Math.round(matched.kcal);
  });

  document.getElementById("diary-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const nameVal = (document.getElementById("diary-dish-name")?.value || "").trim();
    if (!nameVal) return;
    const matched = ALL_DISHES.find((d) => d.name.toLowerCase() === nameVal.toLowerCase());
    userData.diary.unshift({
      id: "dl_" + Date.now(),
      foodId: matched?.id || "",
      name: nameVal,
      slot: matched?.slot || "Bữa trưa",
      time: document.getElementById("diary-time")?.value || getTodayLocalIso(true),
      servings: Number(document.getElementById("diary-servings")?.value || 1),
      cost: Number(document.getElementById("diary-cost")?.value || 0),
      kcal: Number(document.getElementById("diary-kcal")?.value || 0),
      protein: matched?.protein ?? 15,
      carbs: matched?.carbs ?? 40,
      lipid: matched?.lipid ?? 10,
    });
    e.target.reset();
    const timeEl = document.getElementById("diary-time");
    if (timeEl) timeEl.value = getTodayLocalIso(true);
    renderDiary();
    persistAccountData();
    showToast(`Đã lưu "${nameVal}" vào nhật ký.`);
  });

  function renderCatalog() {
    const q = (document.getElementById("cat-search")?.value || "").trim().toLowerCase();
    const cat = document.getElementById("cat-category")?.value || "";
    const mealSlot = document.getElementById("cat-meal-slot")?.value || "";
    const maxP = Number(document.getElementById("cat-max-price")?.value || 0);
    const maxK = Number(document.getElementById("cat-max-kcal")?.value || 0);
    const spicy = document.getElementById("cat-spicy")?.value ?? "";

    const filtered = ALL_DISHES.filter((d) => {
      if (q && !cfg.matchesDishQuery(d, q)) {
        return false;
      }
      if (cat && d.category !== cat) return false;
      if (mealSlot && !(Array.isArray(d.slots) ? d.slots.includes(mealSlot) : d.slot === mealSlot)) return false;
      if (maxP && d.price > maxP) return false;
      if (maxK && d.kcal > maxK) return false;
      if (spicy !== "" && String(d.spicy) !== spicy) return false;
      return true;
    });

    const countEl = document.getElementById("catalog-count");
    if (countEl) countEl.textContent = `Hiển thị ${filtered.length} / ${ALL_DISHES.length} món (V3)`;

    const grid = document.getElementById("catalog-grid");
    if (!grid) return;

    grid.innerHTML =
      filtered
        .map(
          (d) => `
      <div class="dish-card">
        <div class="dish-card-head">
          <strong>${escapeHtml(d.name)}</strong>
          <span class="dish-id-chip">${escapeHtml(d.id)}</span>
        </div>
        <div>${escapeHtml(d.category)} • <strong>${formatVnd(d.price)}</strong> • ${Math.round(d.kcal)} kcal</div>
        <div>P:${d.protein}g • C:${d.carbs}g • L:${d.lipid}g • Khẩu phần: ${d.servingSizeG}g</div>
        <div class="muted-note">Khung bữa: ${escapeHtml(d.mealType)} • Cay: ${d.spicy}</div>
        <div class="muted-note">Dị ứng: ${escapeHtml(d.allergenLabel || "Chưa xác định")}</div>
        <div class="muted-note">Vi chất: ${escapeHtml(d.micronutrients)}</div>
        <div class="meal-actions-row" style="margin-top:auto;padding-top:4px;">
          <button type="button" class="btn-3d btn-ghost cat-crave-btn" data-name="${escapeHtml(d.name)}">🍽️ Thèm món này</button>
          <button type="button" class="btn-3d btn-ghost cat-log-btn" data-id="${escapeHtml(d.id)}">+ Nhật ký</button>
        </div>
      </div>
    `
        )
        .join("") || `<div class="muted-note">Không tìm thấy món ăn phù hợp bộ lọc.</div>`;

    grid.querySelectorAll(".cat-crave-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        headerCtrl.setActiveTab("chatbot");
        chatbotCtrl.sendPrompt(`Hôm nay tôi thèm ${btn.dataset.name}`);
      });
    });

    grid.querySelectorAll(".cat-log-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const d = DISHES_BY_ID[btn.dataset.id];
        if (!d) return;
        userData.diary.unshift({
          id: "dl_" + Date.now(),
          foodId: d.id,
          name: d.name,
          slot: d.slot || "Bữa trưa",
          time: getTodayLocalIso(true),
          servings: 1,
          cost: d.price,
          kcal: d.kcal,
          protein: d.protein,
          carbs: d.carbs,
          lipid: d.lipid,
        });
        persistAccountData();
        showToast(`Đã thêm "${d.name}" vào nhật ký ăn uống.`);
      });
    });
  }

  ["cat-search", "cat-category", "cat-meal-slot", "cat-max-price", "cat-max-kcal", "cat-spicy"].forEach((id) => {
    document.getElementById(id)?.addEventListener("input", renderCatalog);
    document.getElementById(id)?.addEventListener("change", renderCatalog);
  });

  function fillProfileForm() {
    const p = userData.profile;
    document.getElementById("pf-age").value = p.age;
    document.getElementById("pf-gender").value = p.gender === "Nữ" ? "Nữ" : "Nam";
    document.getElementById("pf-weight").value = p.weight;
    document.getElementById("pf-height").value = p.height;
    document.getElementById("pf-activity").value = p.activity;
    document.getElementById("pf-goal").value = p.goal;
    document.getElementById("pf-kcal").value = p.targetKcal;
    document.getElementById("pf-budget").value = p.dailyBudget;
    document.getElementById("pf-allergies").value = p.allergies;
    document.getElementById("pf-dislikes").value = p.dislikes;
    document.getElementById("pf-taste-quick").value = p.tasteQuick;
    document.getElementById("pf-spicy").value = String(p.spicy ?? 1);
    document.getElementById("pf-diet").value = p.diet;
    const avoidEl = document.getElementById("pf-avoid-yesterday");
    if (avoidEl) avoidEl.checked = p.avoidYesterday !== false;
    const strictEl = document.getElementById("pf-strict-allergen");
    if (strictEl) strictEl.checked = true; // luôn bật, không cho tắt

    const apiInput = document.getElementById("api-base-url-input");
    if (apiInput) apiInput.value = api.getBaseUrl();
  }

  document.getElementById("apply-ref-kcal-btn")?.addEventListener("click", () => {
    const g = document.getElementById("pf-gender")?.value || "Nữ";
    const a = document.getElementById("pf-activity")?.value || "Vận động vừa";
    const ref = cfg.getReferenceProfile(g, a);
    const kcalEl = document.getElementById("pf-kcal");
    if (kcalEl) kcalEl.value = ref.kcal;
    showToast(`Đã áp dụng chuẩn tham chiếu: ${ref.kcal} kcal/ngày (Protein ≥ ${ref.proteinMin}g).`);
  });

  document.getElementById("profile-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    userData.profile = {
      ...userData.profile,
      age: Number(document.getElementById("pf-age").value || 21),
      gender: document.getElementById("pf-gender").value,
      weight: Number(document.getElementById("pf-weight").value || 55),
      height: Number(document.getElementById("pf-height").value || 165),
      activity: document.getElementById("pf-activity").value,
      goal: document.getElementById("pf-goal").value,
      targetKcal: Number(document.getElementById("pf-kcal").value || 2050),
      dailyBudget: Number(document.getElementById("pf-budget").value || 80000),
      allergies: document.getElementById("pf-allergies").value,
      dislikes: document.getElementById("pf-dislikes").value,
      tasteQuick: document.getElementById("pf-taste-quick").value,
      spicy: Number(document.getElementById("pf-spicy").value || 0),
      diet: document.getElementById("pf-diet").value,
      avoidYesterday: Boolean(document.getElementById("pf-avoid-yesterday")?.checked),
      strictAllergen: true,
    };

    menuCtrl.syncInputsFromProfile(userData.profile);
    userData.currentMenu = await runOptimize(menuCtrl.getParams());
    menuCtrl.showSituation(userData.currentMenu.specialMsg, userData.currentMenu.feasible ? "info" : "warn");
    menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);
    persistAccountData();
    showToast("Đã lưu hồ sơ cá nhân & tính lại thực đơn!");
  });

  document.getElementById("test-api-btn")?.addEventListener("click", async () => {
    const urlInput = document.getElementById("api-base-url-input");
    if (urlInput?.value) api.setBaseUrl(urlInput.value);
    await checkBackendConnection(true);
  });

  document.getElementById("delete-account-btn")?.addEventListener("click", () => {
    openModal({
      title: "Xác nhận xóa tài khoản",
      bodyHtml: `<p class="muted-note">Toàn bộ dữ liệu cá nhân, nhật ký ăn uống, thực đơn đã lưu và thông tin đăng nhập của tài khoản hiện tại sẽ bị xóa khỏi trình duyệt. Bạn có chắc chắn muốn tiếp tục?</p>`,
      buttons: [
        { label: "Hủy", className: "btn-1d btn-ghost" },
        {
          label: "Xóa vĩnh viễn",
          className: "btn-1d btn-danger",
          onClick() {
            try {
              localStorage.removeItem(`${cfg.STORAGE_KEYS.ACCOUNT_PREFIX}${activeAccountKey}`);
              localStorage.removeItem(cfg.STORAGE_KEYS.REMEMBER);
            } catch (_) {}
            const remaining = getSavedUsers().filter((u) => {
              const k = u.gmail ? `gmail_${u.gmail.toLowerCase()}` : `user_${u.username.toLowerCase()}`;
              return k !== activeAccountKey;
            });
            saveUsers(remaining);
            headerCtrl.setDrawerOpen(false);
            document.getElementById("chat-screen")?.classList.add("hidden");
            document.getElementById("login-screen")?.classList.remove("hidden");
            showToast("Đã xóa tài khoản và toàn bộ dữ liệu liên quan.");
          },
        },
      ],
    });
  });

  async function onAuthenticated(key, label) {
    activeAccountKey = key;
    userData = loadAccountData(key, label);

    const badge = document.getElementById("user-badge");
    if (badge) {
      badge.textContent = label;
      badge.title = `${label} (bấm để mở hồ sơ)`;
    }
    const hero = document.getElementById("hero-title-text");
    if (hero) hero.textContent = `Hôm nay bạn muốn ăn gì, ${label}?`;

    document.getElementById("login-screen")?.classList.add("hidden");
    document.getElementById("chat-screen")?.classList.remove("hidden");

    headerCtrl.setActiveTab("chatbot");
    menuCtrl.syncInputsFromProfile(userData.profile);
    menuCtrl.refreshDatalist(ALL_DISHES);

    await checkBackendConnection(false, { waitForWakeUp: true });

    if (!userData.currentMenu || userData.currentMenu.offline) {
      const initialPlan = await runOptimize(menuCtrl.getParams());
      // Trong lúc chờ, người dùng có thể đã chat/tối ưu xong: không ghi đè thực đơn mới hơn
      if (!userData.currentMenu || userData.currentMenu.offline) userData.currentMenu = initialPlan;
    }
    menuCtrl.showSituation(userData.currentMenu.specialMsg, userData.currentMenu.feasible ? "info" : "warn");
    menuCtrl.renderMenu(userData.currentMenu, userData.feedbackMap);
    menuCtrl.renderSessions(userData.sessions, userData.activeSessionId);
    renderMessages();
    renderCatalog();
    persistAccountData();
  }

  initAuthModule({
    STORAGE_REMEMBER_KEY: cfg.STORAGE_KEYS.REMEMBER,
    getSavedUsers,
    saveUsers,
    onAuthenticated,
  });
})();
