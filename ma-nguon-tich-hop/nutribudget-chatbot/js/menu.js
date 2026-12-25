function initMenuModule(ctx = {}) {
  const cfg = window.NBConfig;
  const sidebar = document.getElementById("menu-drawer-sidebar");
  const cravingInput = document.getElementById("craving-dish-input");
  const budgetInput = document.getElementById("quick-budget-input");
  const kcalInput = document.getElementById("quick-kcal-input");
  const statusBadge = document.getElementById("active-menu-status-badge");
  const situationAlert = document.getElementById("special-situation-alert");
  const menuContainer = document.getElementById("shared-menu-container");
  const comparisonSection = document.getElementById("plan-comparison-section");
  const comparisonGrid = document.getElementById("plan-comparison-grid");
  const sessionsList = document.getElementById("chat-sessions-list");
  const datalist = document.getElementById("dish-suggestions-list");

  const PRIORITY_LABELS = cfg.PRIORITY_LABELS;

  const SLOT_WEIGHTS = {
    "Bữa sáng": { budget: 0.24, kcal: 0.24 },
    "Bữa trưa": { budget: 0.34, kcal: 0.34 },
    "Bữa tối": { budget: 0.30, kcal: 0.30 },
    "Bữa phụ": { budget: 0.12, kcal: 0.12 },
  };

  let currentPriority = "balanced";
  let lastRenderedMenu = null;
  let lastFeedbackMap = {};

  function formatComma(n) {
    const digits = String(n ?? "").replace(/\D/g, "");
    if (!digits) return "";
    return Number(digits).toLocaleString("en-US");
  }

  function parseNum(val, fallback = NaN) {
    if (typeof val === "number") return Number.isFinite(val) ? val : fallback;
    const digits = String(val ?? "").replace(/\D/g, "");
    return digits ? Number(digits) : fallback;
  }

  function bindCommaField(el, defaultVal) {
    if (!el || el.dataset.commaBound === "1") return;
    el.dataset.commaBound = "1";
    el.setAttribute("type", "text");
    el.setAttribute("inputmode", "numeric");
    el.setAttribute("autocomplete", "off");

    const initNum = parseNum(el.value, defaultVal);
    el.value = Number.isFinite(initNum) && initNum > 0 ? formatComma(initNum) : "";

    el.addEventListener("input", () => {
      const caret = el.selectionStart ?? el.value.length;
      const digitsLeft = el.value.slice(0, caret).replace(/\D/g, "").length;
      const formatted = formatComma(el.value);
      el.value = formatted;

      let pos = 0;
      let seen = 0;
      while (pos < formatted.length && seen < digitsLeft) {
        if (/\d/.test(formatted[pos])) seen++;
        pos++;
      }
      el.setSelectionRange(pos, pos);
    });
  }

  bindCommaField(budgetInput, 80000);
  bindCommaField(kcalInput, 2050);

  function fmtMoney(n) {
    return typeof ctx.formatVnd === "function"
      ? ctx.formatVnd(n)
      : `${Math.round(Number(n || 0)).toLocaleString("en-US")}đ`;
  }

  function esc(s) {
    return typeof ctx.escapeHtml === "function"
      ? ctx.escapeHtml(s)
      : String(s || "")
          .replaceAll("&", "&amp;")
          .replaceAll("<", "&lt;")
          .replaceAll(">", "&gt;")
          .replaceAll('"', "&quot;");
  }

  function dishMatchesSlot(dish, slot) {
    if (Array.isArray(dish.slots) && dish.slots.length) {
      return dish.slots.includes(slot);
    }
    return dish.slot === slot;
  }

  function setActivePriorityChip(priority) {
    currentPriority = PRIORITY_LABELS[priority] ? priority : "balanced";
    document.querySelectorAll(".priority-mini-row .priority-chip").forEach((chip) => {
      chip.classList.toggle("active", chip.dataset.priority === currentPriority);
    });
    if (statusBadge) {
      statusBadge.textContent = PRIORITY_LABELS[currentPriority];
    }
  }

  document.querySelectorAll(".priority-mini-row .priority-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      setActivePriorityChip(chip.dataset.priority || "balanced");
      const params = getParams();
      if (typeof ctx.onOptimize === "function") ctx.onOptimize(params);
    });
  });

  function getParams() {
    const profile = typeof ctx.getProfile === "function" ? ctx.getProfile() : {};
    const fallbackBudget = Number(profile?.dailyBudget) > 0 ? Number(profile.dailyBudget) : 80000;
    const fallbackKcal = Number(profile?.targetKcal) > 0 ? Number(profile.targetKcal) : 2050;

    const parsedBudget = parseNum(budgetInput?.value, NaN);
    const parsedKcal = parseNum(kcalInput?.value, NaN);

    return {
      craving: (cravingInput?.value || "").trim(),
      budget: Number.isFinite(parsedBudget) && parsedBudget > 0 ? parsedBudget : fallbackBudget,
      targetKcal: Number.isFinite(parsedKcal) && parsedKcal > 0 ? parsedKcal : fallbackKcal,
      priority: currentPriority,
    };
  }

  function syncInputsFromProfile(profile = {}) {
    if (budgetInput && Number(profile.dailyBudget) > 0) {
      budgetInput.value = formatComma(profile.dailyBudget);
    }
    if (kcalInput && Number(profile.targetKcal) > 0) {
      kcalInput.value = formatComma(profile.targetKcal);
    }
    if (profile.priority) {
      setActivePriorityChip(profile.priority);
    }
  }

  function setCravingInput(val = "") {
    if (cravingInput) cravingInput.value = val;
  }

  function refreshDatalist(dishes = []) {
    if (!datalist) return;
    const names = [...new Set((dishes || []).map((d) => d.name).filter(Boolean))];
    datalist.innerHTML = names.map((n) => `<option value="${esc(n)}"></option>`).join("");
  }

  function showSituation(msg = "", type = "warn") {
    if (!situationAlert) return;
    if (!msg) {
      situationAlert.textContent = "";
      situationAlert.classList.add("hidden");
      situationAlert.classList.remove("info");
      return;
    }
    situationAlert.textContent = msg;
    situationAlert.classList.toggle("info", type === "info");
    situationAlert.classList.remove("hidden");
  }

  function findBestDish(dishes, query) {
    if (!query) return null;
    let best = null;
    let bestScore = 0;
    for (const d of dishes) {
      const sc = cfg.scoreDishMatch(d, query);
      if (sc > bestScore) {
        bestScore = sc;
        best = d;
      }
    }
    return bestScore > 0 ? best : null;
  }

  function optimizeMenuEngine({
    dishes = [],
    profile = {},
    feedbackMap = {},
    priority = "balanced",
    budget = 80000,
    targetKcal = 2050,
    minProtein = null,
    craving = "",
    fixedMeals = {},
    avoidFoodIds = [],
    slots = ["Bữa sáng", "Bữa trưa", "Bữa tối", "Bữa phụ"],
  }) {
    const safeDishes = Array.isArray(dishes) && dishes.length ? dishes : [];
    const refProf = cfg.getReferenceProfile(profile.gender, profile.activity);
    const proteinTarget = Number(minProtein || refProf.proteinMin || 55);

    const allergies = String(profile.allergies || "")
      .split(",")
      .map((s) => cfg.normalizeVi(s))
      .filter(Boolean);
    const dislikes = String(profile.dislikes || "")
      .split(",")
      .map((s) => cfg.normalizeVi(s))
      .filter(Boolean);
    const tasteKeywords = String(profile.tasteQuick || "")
      .split(",")
      .map((s) => cfg.normalizeVi(s))
      .filter(Boolean);

    const maxSpicy = Number(profile.spicy ?? 2);
    const diet = String(profile.diet || "Bình thường");
    const strictAllergen = allergies.length > 0; // giống backend: có khai dị ứng thì luôn lọc nghiêm ngặt
    const avoidSet = new Set(profile.avoidYesterday !== false ? avoidFoodIds || [] : []);

    function isFeasible(dish, ignoreAvoid = false) {
      if (Number(dish.spicy ?? 0) > maxSpicy) return false;
      if (feedbackMap[dish.id] === "dislike") return false;
      if (!ignoreAvoid && avoidSet.has(dish.id)) return false;

      if (strictAllergen && allergies.length > 0 && dish.allergenLabel === "Chưa xác định") {
        return false;
      }

      const hay = cfg.normalizeVi(
        [
          dish.name || "",
          dish.category || "",
          (dish.allergens || []).join(" "),
          (dish.ingredients || []).join(" "),
        ].join(" ")
      );

      if (allergies.some((a) => hay.includes(a))) return false;
      if (dislikes.some((d) => hay.includes(d))) return false;

      if (diet === "Chay") {
        const nonVeg = ["thit", "heo", "lon", "bo", "ga", "vit", "ca", "tom", "cua", "muc", "oc", "suon", "gio", "cha", "luon", "ech", "hai san", "trung", "tim", "gan", "bau duc"];
        if (nonVeg.some((w) => hay.includes(w)) && !hay.includes("chay")) return false;
      } else if (diet === "Ít tinh bột") {
        if (Number(dish.carbs || 0) > 48) return false;
      } else if (diet === "Eat clean") {
        if (Number(dish.lipid || 0) > 18) return false;
      }
      return true;
    }

    let feasiblePool = safeDishes.filter((d) => isFeasible(d, false));
    if (feasiblePool.length < slots.length) {
      feasiblePool = safeDishes.filter((d) => isFeasible(d, true));
    }

    let specialMsg = "";
    const pool = feasiblePool.length >= slots.length ? feasiblePool : safeDishes;
    if (feasiblePool.length < slots.length) {
      specialMsg = `Bộ lọc hồ sơ (${diet}${allergies.length ? `, dị ứng: ${profile.allergies}` : ""}) quá hẹp — hệ thống đã nới lỏng một phần để tìm đủ bữa.`;
    }

    const rawWeights = slots.map((s) => SLOT_WEIGHTS[s] || { budget: 1 / slots.length, kcal: 1 / slots.length });
    const sumBW = rawWeights.reduce((a, b) => a + b.budget, 0) || 1;
    const sumKW = rawWeights.reduce((a, b) => a + b.kcal, 0) || 1;

    let cravingDish = null;
    let cravingNotFound = false;
    let cravingBlocked = false;

    if (craving) {
      const found = findBestDish(safeDishes, craving);
      if (!found) {
        cravingNotFound = true;
        specialMsg = `Không tìm thấy "${craving}" trong tập 177 món V3 — đã chọn món thay thế hợp ngân sách & dinh dưỡng.`;
      } else if (!isFeasible(found, true)) {
        cravingBlocked = true;
        specialMsg = `"${found.name}" vi phạm cấu hình hồ sơ (${diet} / dị ứng / độ cay) — đã tự đổi sang món an toàn hơn.`;
      } else {
        cravingDish = found;
      }
    }

    // Chọn 1 khung bữa chính duy nhất ưu tiên cho món thèm (tránh cố nhét món thèm vào 2 bữa)
    const preferredCravingSlot = cravingDish
      ? slots.find((s) => !(fixedMeals && fixedMeals[s]) && dishMatchesSlot(cravingDish, s)) || cravingDish.slot
      : null;

    function buildSlotDomains(forceCravingInPreferredSlot = false) {
      return slots.map((slot, i) => {
        if (fixedMeals && fixedMeals[slot]) {
          const fixed = fixedMeals[slot];
          return [
            {
              ...fixed,
              dishId: fixed.dishId || fixed.id,
              slot,
              servings: Math.max(1, Number(fixed.servings || 1)),
              mealStatus: "consumed",
            },
          ];
        }

        if (forceCravingInPreferredSlot && cravingDish && slot === preferredCravingSlot) {
          return [
            {
              ...cravingDish,
              dishId: cravingDish.id,
              slot,
              servings: 1,
              mealStatus: "recommended",
            },
          ];
        }

        const bySlot = pool.filter((d) => dishMatchesSlot(d, slot));
        const baseList = bySlot.length ? bySlot : pool;
        const slotBudget = budget * (rawWeights[i].budget / sumBW);
        const slotKcal = targetKcal * (rawWeights[i].kcal / sumKW);

        const rankedDishes = baseList
          .map((d) => {
            const unitCost = Number(d.price || 0);
            const unitKcal = Number(d.kcal || 0);
            const unitProtein = Number(d.protein || 0);
            const isLiked = feedbackMap[d.id] === "like";
            const isCravingHere = cravingDish && cravingDish.id === d.id && slot === preferredCravingSlot;
            const tasteMatch = tasteKeywords.some((tk) =>
              (d.tasteTags || []).some((t) => cfg.normalizeVi(t).includes(tk))
            );

            let linearScore = 0;
            if (isCravingHere) linearScore += 300;
            if (isLiked) linearScore += 32;
            if (tasteMatch) linearScore += 14;

            if (priority === "max_saving") {
              linearScore += Math.max(0, 80 - unitCost / 800) + (unitCost <= slotBudget ? 18 : -12) + unitProtein * 0.3;
            } else if (priority === "taste_first") {
              linearScore += (isLiked ? 65 : 10) + (tasteMatch ? 24 : 0) - Math.abs(unitKcal - slotKcal) / 35;
            } else if (priority === "diverse") {
              const hash = String(d.id || "").split("").reduce((acc, c) => acc + c.charCodeAt(0), 0);
              linearScore += unitProtein * 0.9 + (hash % 23) - Math.abs(unitCost - slotBudget) / 2200;
            } else {
              linearScore +=
                65 -
                Math.abs(unitCost - slotBudget) / 1400 -
                Math.abs(unitKcal - slotKcal) / 28 +
                unitProtein * 0.5;
            }

            return { dish: d, linearScore };
          })
          .sort((a, b) => b.linearScore - a.linearScore)
          .slice(0, 6)
          .map((x) => x.dish);

        if (
          cravingDish &&
          slot === preferredCravingSlot &&
          !rankedDishes.some((x) => x.id === cravingDish.id)
        ) {
          rankedDishes.unshift(cravingDish);
        }

        const vars = [];
        for (const d of rankedDishes) {
          vars.push({
            ...d,
            dishId: d.id,
            slot,
            servings: 1,
            mealStatus: "recommended",
          });

          if (slot === "Bữa phụ" && priority !== "max_saving") {
            const doubleCost = Number(d.price || 0) * 2;
            const doubleKcal = Number(d.kcal || 0) * 2;
            if (doubleCost <= slotBudget * 1.8 && doubleKcal <= slotKcal * 1.9) {
              vars.push({
                ...d,
                dishId: d.id,
                slot,
                servings: 2,
                mealStatus: "recommended",
              });
            }
          }
        }
        return vars;
      });
    }

    function computeObjective(chosen, ignoreBudgetCap = false) {
      let cost = 0;
      let kcal = 0;
      let protein = 0;
      let preferenceGain = 0;
      let cravingCount = 0;

      const seenDishIds = new Set();
      const seenCategories = new Set();
      let duplicateDishCount = 0;
      let duplicateCatPenalty = 0;

      for (const item of chosen) {
        const q = Number(item.servings || 1);
        cost += Number(item.price || 0) * q;
        kcal += Number(item.kcal || 0) * q;
        protein += Number(item.protein || 0) * q;

        if (seenDishIds.has(item.dishId)) duplicateDishCount++;
        seenDishIds.add(item.dishId);

        if (item.category && seenCategories.has(item.category)) duplicateCatPenalty += 3500;
        if (item.category) seenCategories.add(item.category);

        if (feedbackMap[item.dishId] === "like") preferenceGain += 7000 * q;
        if (cravingDish && cravingDish.id === item.dishId) cravingCount++;
        if (q > 1) preferenceGain -= 2200 * (q - 1);
      }

      // Thưởng món thèm TỐI ĐA 1 LẦN DUY NHẤT trong cả ngày (vá triệt để lỗi lặp Sáng + Trưa)
      if (cravingCount > 0) preferenceGain += 38000;

      // Phạt lặp món cực nặng và không giảm hệ số theo chế độ để đảm bảo mỗi bữa 1 món khác nhau
      const hardDuplicatePenalty = duplicateDishCount * 250000;

      const overBudgetPen = !ignoreBudgetCap && cost > budget ? (cost - budget) * 6.0 + 45000 : 0;
      const underBudgetReward = !ignoreBudgetCap && cost <= budget ? Math.min(20000, (budget - cost) * 0.25) : 0;
      const kcalDiffPen = Math.abs(kcal - targetKcal) * 38;
      const proteinShortagePen = protein < proteinTarget ? (proteinTarget - protein) * 1500 : 0;

      if (ignoreBudgetCap) {
        return cost * 2.5 + hardDuplicatePenalty + proteinShortagePen * 0.4 + kcalDiffPen * 0.15;
      }

      if (priority === "max_saving") {
        return cost * 1.6 + overBudgetPen + hardDuplicatePenalty + proteinShortagePen + kcalDiffPen * 0.28 + duplicateCatPenalty * 0.3 - preferenceGain;
      }
      if (priority === "taste_first") {
        return cost * 0.4 + overBudgetPen + hardDuplicatePenalty + proteinShortagePen + kcalDiffPen * 0.45 + duplicateCatPenalty * 0.4 - preferenceGain * 1.6;
      }
      if (priority === "diverse") {
        return cost * 0.65 + overBudgetPen + hardDuplicatePenalty + proteinShortagePen + kcalDiffPen * 0.6 + duplicateCatPenalty * 2.2 - preferenceGain;
      }
      return cost * 0.8 + overBudgetPen + hardDuplicatePenalty + proteinShortagePen + kcalDiffPen * 0.9 + duplicateCatPenalty * 0.7 - underBudgetReward * 0.2 - preferenceGain;
    }

    function solveDomains(slotDomains, ignoreBudgetCap = false) {
      let best = slotDomains.map((dom) => dom[0]).filter(Boolean);
      let bestObj = best.length ? computeObjective(best, ignoreBudgetCap) : Infinity;

      function search(idx, current, usedIds) {
        if (idx === slotDomains.length) {
          if (!current.length) return;
          const obj = computeObjective(current, ignoreBudgetCap);
          if (obj < bestObj) {
            bestObj = obj;
            best = current.slice();
          }
          return;
        }
        const dom = slotDomains[idx];
        const uniqueCandidates = dom.filter((c) => !usedIds.has(c.dishId));
        const iterList = uniqueCandidates.length > 0 ? uniqueCandidates : dom;

        for (const candidate of iterList) {
          current.push(candidate);
          const alreadyUsed = usedIds.has(candidate.dishId);
          usedIds.add(candidate.dishId);
          search(idx + 1, current, usedIds);
          if (!alreadyUsed) usedIds.delete(candidate.dishId);
          current.pop();
        }
      }

      if (slotDomains.every((dom) => dom.length > 0)) {
        search(0, [], new Set());
      }
      return { meals: best, objective: bestObj };
    }

    const mainDomains = buildSlotDomains(false);
    const solved = solveDomains(mainDomains, false);
    const bestMeals = solved.meals;

    const totalCost = Math.round(bestMeals.reduce((s, m) => s + Number(m.price || 0) * Number(m.servings || 1), 0));
    const totalKcal = Math.round(bestMeals.reduce((s, m) => s + Number(m.kcal || 0) * Number(m.servings || 1), 0));
    const totalProtein = Number(bestMeals.reduce((s, m) => s + Number(m.protein || 0) * Number(m.servings || 1), 0).toFixed(1));
    const totalCarbs = Number(bestMeals.reduce((s, m) => s + Number(m.carbs || 0) * Number(m.servings || 1), 0).toFixed(1));
    const totalLipid = Number(bestMeals.reduce((s, m) => s + Number(m.lipid || 0) * Number(m.servings || 1), 0).toFixed(1));

    // Kiểm tra minh bạch: món thèm có thật sự được đưa vào thực đơn hay bị loại do thiếu ngân sách?
    const cravingIncluded = !cravingDish ? true : bestMeals.some((m) => m.dishId === cravingDish.id);
    let minBudgetForCraving = null;
    let extraBudget = 0;

    if (cravingDish && !cravingIncluded) {
      const forcedDomains = buildSlotDomains(true);
      const minPlan = solveDomains(forcedDomains, true);
      minBudgetForCraving = Math.round(
        minPlan.meals.reduce((s, m) => s + Number(m.price || 0) * Number(m.servings || 1), 0)
      );
      extraBudget = Math.max(0, minBudgetForCraving - budget);
      specialMsg = `Ngân sách ${fmtMoney(budget)} chưa đủ để đưa "${cravingDish.name}" (${fmtMoney(cravingDish.price)}) vào thực đơn đủ 4 bữa. Cần tối thiểu khoảng ${fmtMoney(minBudgetForCraving)} (cần thêm ${fmtMoney(extraBudget)}). Tạm giữ thực đơn phù hợp ngân sách hiện tại.`;
    }

    const budgetDelta = budget - totalCost;
    const kcalDelta = totalKcal - targetKcal;

    return {
      solver: "Demo V3 Optimizer",
      feasible: totalCost <= budget,
      priority,
      label: PRIORITY_LABELS[priority] || priority,
      budget,
      targetKcal,
      totalCost,
      totalKcal,
      totalProtein,
      totalCarbs,
      totalLipid,
      cravingDishName: cravingDish?.name || "",
      cravingIncluded: cravingNotFound || cravingBlocked ? false : cravingIncluded,
      minBudgetForCraving,
      extraBudget,
      meals: bestMeals,
      reason: `[Demo V3] ${PRIORITY_LABELS[priority] || priority} • Chế độ: ${diet} • ${
        budgetDelta >= 0 ? `Dư ${fmtMoney(budgetDelta)}` : `Vượt ${fmtMoney(Math.abs(budgetDelta))}`
      } • ${kcalDelta >= 0 ? `+${kcalDelta}` : kcalDelta} kcal so với mục tiêu • P:${totalProtein}g C:${totalCarbs}g L:${totalLipid}g.`,
      specialMsg,
    };
  }

  function renderMenu(plan, feedbackMap = {}) {
    if (!menuContainer) return;
    lastRenderedMenu = plan;
    lastFeedbackMap = feedbackMap || {};

    if (!plan || !Array.isArray(plan.meals) || !plan.meals.length) {
      const note = plan?.offline
        ? esc(plan.specialMsg || "Chưa kết nối được máy chủ.")
        : `Chưa có thực đơn khả thi. Hãy thử điều chỉnh ngân sách hoặc bấm "Tối ưu thực đơn".`;
      menuContainer.innerHTML = `<div class="muted-note">${note}</div>`;
      return;
    }

    const budgetOk = plan.totalCost <= plan.budget;
    // Trạng thái lấy từ backend (feasible + validation + commit guard), không suy từ việc có món
    const planOk = plan.feasible === true && budgetOk;
    const pillText = planOk ? "Đạt yêu cầu" : plan.offline ? "Demo offline" : budgetOk ? "Chưa đạt yêu cầu" : "Vượt ngân sách";
    const kcalDiff = Math.round(plan.totalKcal - plan.targetKcal);

    menuContainer.innerHTML = `
      <div class="menu-summary-card">
        <div class="menu-summary-top">
          <strong>${esc(plan.label)}</strong>
          <span class="status-pill-soft ${planOk ? "" : "warn"}" title="${esc((plan.statusReasons || []).join(" "))}">${pillText}</span>
        </div>
        <div class="menu-stats-line">
          <span>Chi phí ước tính: <strong>${fmtMoney(plan.totalCost)}</strong> / ${fmtMoney(plan.budget)}</span>
          <span>Năng lượng: <strong>${Math.round(plan.totalKcal)}</strong> / ${Math.round(plan.targetKcal)} kcal (${kcalDiff >= 0 ? "+" : ""}${kcalDiff})</span>
          <span>Đa lượng: <strong>P ${plan.totalProtein}g</strong> • C ${plan.totalCarbs ?? "-"}g • L ${plan.totalLipid ?? "-"}g</span>
        </div>
        <div class="muted-note">${esc(plan.reason || "")}</div>
      </div>
      <div class="meals-list">
        ${plan.meals
          .map((m, idx) => {
            const fb = feedbackMap[m.dishId] || "";
            const q = Number(m.servings || 1);
            const itemCost = Math.round(Number(m.price || 0) * q);
            const itemKcal = Math.round(Number(m.kcal || 0) * q);
            const isConsumed = m.mealStatus === "consumed";
            return `
              <div class="meal-item-card">
                <div class="meal-item-head">
                  <span class="meal-slot-tag ${isConsumed ? "consumed" : ""}">${esc(m.slot)}${q > 1 ? ` ×${q}` : ""}${isConsumed ? " • Đã cố định" : ""}</span>
                  <strong>${fmtMoney(itemCost)}</strong>
                </div>
                <div class="meal-dish-name">${esc(m.name)}${q > 1 ? ` (${q} phần)` : ""}</div>
                <div class="muted-note">${itemKcal} kcal • P:${Number(((m.protein || 0) * q).toFixed(1))}g • C:${Number(((m.carbs || 0) * q).toFixed(1))}g • L:${Number(((m.lipid || 0) * q).toFixed(1))}g</div>
                <div class="meal-actions-row">
                  <button type="button" class="btn-3d btn-ghost swap-meal-btn" data-slot="${esc(m.slot)}" data-index="${idx}">Đổi món</button>
                  <button type="button" class="btn-3d btn-ghost fb-btn ${fb === "like" ? "active" : ""}" data-id="${esc(m.dishId)}" data-fb="like" title="Thích món này">👍</button>
                  <button type="button" class="btn-3d btn-ghost fb-btn ${fb === "dislike" ? "active" : ""}" data-id="${esc(m.dishId)}" data-fb="dislike" title="Không thích món này">👎</button>
                  <button type="button" class="btn-3d btn-ghost fb-btn ${fb === "eaten" ? "active" : ""}" data-id="${esc(m.dishId)}" data-fb="eaten">Đã ăn</button>
                </div>
              </div>
            `;
          })
          .join("")}
      </div>
    `;

    menuContainer.querySelectorAll(".swap-meal-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (typeof ctx.onSwapMeal === "function") {
          ctx.onSwapMeal(btn.dataset.slot, Number(btn.dataset.index));
        }
      });
    });

    menuContainer.querySelectorAll(".fb-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (typeof ctx.onQuickFeedback === "function") {
          ctx.onQuickFeedback(btn.dataset.id, btn.dataset.fb);
        }
      });
    });
  }

  function renderSessions(sessions = [], activeId = "") {
    if (!sessionsList) return;
    sessionsList.innerHTML = (sessions || [])
      .map((s) => {
        const activeCls = s.id === activeId ? "active" : "";
        return `<button type="button" class="session-item-btn ${activeCls}" data-id="${esc(s.id)}">${esc(s.title || "Cuộc trò chuyện")}</button>`;
      })
      .join("");

    sessionsList.querySelectorAll(".session-item-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (typeof ctx.onSelectSession === "function") ctx.onSelectSession(btn.dataset.id);
      });
    });
  }

  document.getElementById("generate-menu-now-btn")?.addEventListener("click", () => {
    const params = getParams();
    if (typeof ctx.onOptimize === "function") ctx.onOptimize(params);
  });

  document.getElementById("reoptimize-after-eaten-btn")?.addEventListener("click", () => {
    const params = getParams();
    if (typeof ctx.onReoptimizeAfterEaten === "function") ctx.onReoptimizeAfterEaten(params);
  });

  document.getElementById("compare-plans-btn")?.addEventListener("click", () => {
    if (!comparisonSection || !comparisonGrid) return;
    const params = getParams();
    const allDishes = typeof ctx.getDishes === "function" ? ctx.getDishes() : [];
    const profile = typeof ctx.getProfile === "function" ? ctx.getProfile() : {};
    const avoidFoodIds = typeof ctx.getAvoidFoodIds === "function" ? ctx.getAvoidFoodIds() : [];
    const keys = ["max_saving", "taste_first", "balanced", "diverse"];

    const plans = keys.map((k) =>
      optimizeMenuEngine({
        dishes: allDishes,
        profile,
        feedbackMap: lastFeedbackMap,
        avoidFoodIds,
        ...params,
        priority: k,
      })
    );

    comparisonGrid.innerHTML = plans
      .map((p) => {
        const ok = p.totalCost <= p.budget;
        return `
          <div class="comparison-card">
            <div class="comparison-card-top">
              <strong>${esc(p.label)}</strong>
              <span class="status-pill-soft ${ok ? "" : "warn"}">${fmtMoney(p.totalCost)}</span>
            </div>
            <div class="muted-note">${Math.round(p.totalKcal)} kcal • P:${p.totalProtein}g • C:${p.totalCarbs}g • L:${p.totalLipid}g</div>
            <button type="button" class="btn-3d btn-ghost pick-plan-btn">Chọn phương án này</button>
          </div>
        `;
      })
      .join("");

    comparisonGrid.querySelectorAll(".pick-plan-btn").forEach((btn, idx) => {
      btn.addEventListener("click", () => {
        const chosen = plans[idx];
        setActivePriorityChip(chosen.priority);
        renderMenu(chosen, lastFeedbackMap);
        comparisonSection.classList.add("hidden");
        if (typeof ctx.onSelectPlan === "function") ctx.onSelectPlan(chosen);
      });
    });

    comparisonSection.classList.remove("hidden");
  });

  document.getElementById("close-comparison-btn")?.addEventListener("click", () => {
    comparisonSection?.classList.add("hidden");
  });

  document.getElementById("save-favorite-menu-btn")?.addEventListener("click", () => {
    if (typeof ctx.onSaveFavoriteMenu === "function") ctx.onSaveFavoriteMenu(lastRenderedMenu);
  });

  document.getElementById("new-chat-btn")?.addEventListener("click", () => {
    if (typeof ctx.onNewSession === "function") ctx.onNewSession();
  });

  return {
    getParams,
    syncInputsFromProfile,
    setCravingInput,
    refreshDatalist,
    showSituation,
    renderMenu,
    renderSessions,
    optimizeMenuEngine,
    setActivePriorityChip,
    setDrawerOpen: (open) => {
      sidebar?.classList.toggle("collapsed", !open);
    },
  };
}
