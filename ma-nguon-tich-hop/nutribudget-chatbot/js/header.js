function initHeaderModule(ctx = {}) {
  const toggleBtn = document.getElementById("mobile-nav-btn");
  const workspaceGrid = document.getElementById("workspace-grid");
  const drawerSidebar = document.getElementById("menu-drawer-sidebar");
  const expandBtn = document.getElementById("expand-menu-btn");
  const apiStatusBtn = document.getElementById("api-status-btn");
  const apiStatusText = document.getElementById("api-status-text");

  function setFocusMode(focused) {
    workspaceGrid?.classList.toggle("menu-focus-mode", focused);
    if (expandBtn) {
      expandBtn.textContent = focused ? "⤡" : "⤢";
      expandBtn.title = focused ? "Thu gọn về chế độ chia đôi" : "Mở rộng ngăn thực đơn toàn màn hình";
    }
  }

  function setDrawerOpen(open) {
    if (!open) setFocusMode(false);
    toggleBtn?.classList.toggle("rotated", open);
    toggleBtn?.setAttribute("aria-expanded", String(open));
    workspaceGrid?.classList.toggle("sidebar-collapsed", !open);
    drawerSidebar?.classList.toggle("collapsed", !open);
  }

  function setActiveTab(tabName) {
    document.querySelectorAll(".nav-pill").forEach((p) => {
      p.classList.toggle("active", p.dataset.tab === tabName);
    });
    if (typeof ctx.onSelectTab === "function") {
      ctx.onSelectTab(tabName);
    }
  }

  function setApiStatus(connected, count = 177) {
    if (!apiStatusBtn || !apiStatusText) return;
    apiStatusBtn.classList.toggle("connected", connected);
    apiStatusText.textContent = connected ? `FastAPI (${count})` : "Chưa kết nối";
    apiStatusBtn.title = connected
      ? "Đã kết nối FastAPI MILP Backend (bấm để kiểm tra lại)"
      : "Đang chạy chế độ Demo cục bộ trên 177 món V3 (bấm để thử kết nối FastAPI)";
  }

  toggleBtn?.addEventListener("click", () => {
    const isOpen = toggleBtn.getAttribute("aria-expanded") === "true";
    setDrawerOpen(!isOpen);
  });

  expandBtn?.addEventListener("click", () => {
    const isFocused = workspaceGrid?.classList.contains("menu-focus-mode");
    setFocusMode(!isFocused);
  });

  document.querySelectorAll(".nav-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      setFocusMode(false);
      setActiveTab(pill.dataset.tab);
    });
  });

  apiStatusBtn?.addEventListener("click", () => {
    if (typeof ctx.onCheckApi === "function") ctx.onCheckApi(true);
  });

  // Tên tài khoản: bấm vào thì mở trang Hồ sơ & Khẩu vị
  document.getElementById("user-badge")?.addEventListener("click", () => {
    setFocusMode(false);
    setActiveTab("profile");
  });

  document.getElementById("logout-btn")?.addEventListener("click", () => {
    setDrawerOpen(false);
    if (typeof ctx.onLogout === "function") ctx.onLogout();
  });

  return { setDrawerOpen, setFocusMode, setActiveTab, setApiStatus };
}
