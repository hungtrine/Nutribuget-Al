function initAuthModule(ctx = {}) {
  const cfg = window.NBConfig;
  const GOOGLE_CLIENT_ID = "1079203445399-11rgrf2ckbs73gfn7nb61ohi1vbfd0be.apps.googleusercontent.com";
  const EMAILJS_PUBLIC_KEY = "sGwboPIanul77c7_6";
  const EMAILJS_SERVICE_ID = "service_r89wouk";
  const EMAILJS_TEMPLATE_ID = "template_dk6p24v";
  const USERS_KEY = cfg.STORAGE_KEYS.USERS;
  const REMEMBER_KEY = ctx.STORAGE_REMEMBER_KEY || cfg.STORAGE_KEYS.REMEMBER;

  try {
    if (window.emailjs && EMAILJS_PUBLIC_KEY) {
      emailjs.init({ publicKey: EMAILJS_PUBLIC_KEY });
    }
  } catch (_) {}

  const loginForm = document.getElementById("login-form");
  const registerForm = document.getElementById("register-form");
  const forgotForm = document.getElementById("forgot-form");
  const authHeading = document.getElementById("auth-heading");
  const authNotice = document.getElementById("auth-notice");
  const loginIdentifier = document.getElementById("login-identifier");
  const loginPassword = document.getElementById("login-password");
  const rememberCheck = document.getElementById("remember-account");

  let failedLoginCount = 0;
  let lockedUntil = 0;

  function showNotice(msg, isError = false) {
    if (!authNotice) return;
    authNotice.textContent = msg;
    authNotice.classList.toggle("is-error", isError);
    authNotice.classList.remove("hidden");
  }

  function hideNotice() {
    if (!authNotice) return;
    authNotice.textContent = "";
    authNotice.classList.remove("is-error");
    authNotice.classList.add("hidden");
  }

  function hashPasswordSync(plain, salt = "nutribudget_v1") {
    const str = `${salt}::${String(plain ?? "")}`;
    let h1 = 0x811c9dc5;
    let h2 = 0x01000193;
    for (let i = 0; i < str.length; i++) {
      const ch = str.charCodeAt(i);
      h1 ^= ch;
      h1 = Math.imul(h1, 0x01000193);
      h2 ^= ch + i;
      h2 = Math.imul(h2, 0x85ebca6b);
    }
    return `${(h1 >>> 0).toString(16).padStart(8, "0")}${(h2 >>> 0).toString(16).padStart(8, "0")}`;
  }

  function readUsers() {
    if (typeof ctx.getSavedUsers === "function") {
      const list = ctx.getSavedUsers();
      if (Array.isArray(list)) return list;
    }
    try {
      return JSON.parse(localStorage.getItem(USERS_KEY) || "[]");
    } catch {
      return [];
    }
  }

  function writeUsers(users) {
    if (typeof ctx.saveUsers === "function") {
      ctx.saveUsers(users);
      return;
    }
    try {
      localStorage.setItem(USERS_KEY, JSON.stringify(users));
    } catch (_) {}
  }

  function restoreRememberedIdentifier() {
    try {
      const saved = localStorage.getItem(REMEMBER_KEY);
      if (saved && loginIdentifier) {
        loginIdentifier.value = saved;
        if (rememberCheck) rememberCheck.checked = true;
      }
    } catch (_) {}
  }

  function persistRememberedIdentifier(identifier) {
    try {
      if (rememberCheck?.checked && identifier) {
        localStorage.setItem(REMEMBER_KEY, identifier);
      } else {
        localStorage.removeItem(REMEMBER_KEY);
      }
    } catch (_) {}
  }

  function setMode(mode) {
    hideNotice();
    loginForm?.classList.toggle("hidden", mode !== "login");
    registerForm?.classList.toggle("hidden", mode !== "register");
    forgotForm?.classList.toggle("hidden", mode !== "forgot");
    if (authHeading) {
      authHeading.textContent =
        mode === "register"
          ? "Đăng ký tài khoản"
          : mode === "forgot"
          ? "Khôi phục mật khẩu"
          : "Đăng nhập hệ thống";
    }
  }

  document.querySelectorAll(".toggle-pw-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      const input = document.getElementById(btn.dataset.target || "");
      if (!input) return;
      const isHidden = input.type === "password";
      input.type = isHidden ? "text" : "password";
      btn.textContent = isHidden ? "🙈" : "👁️";
    });
  });

  document.getElementById("open-register-btn")?.addEventListener("click", (e) => {
    e.preventDefault();
    setMode("register");
  });

  document.getElementById("open-forgot-btn")?.addEventListener("click", (e) => {
    e.preventDefault();
    setMode("forgot");
  });

  document.getElementById("back-from-reg-btn")?.addEventListener("click", (e) => {
    e.preventDefault();
    setMode("login");
  });

  document.getElementById("back-to-login-btn")?.addEventListener("click", (e) => {
    e.preventDefault();
    setMode("login");
  });

  registerForm?.addEventListener("submit", (e) => {
    e.preventDefault();
    hideNotice();

    const username = (document.getElementById("reg-username")?.value || "").trim();
    const gmail = (document.getElementById("reg-gmail")?.value || "").trim().toLowerCase();
    const password = document.getElementById("reg-password")?.value || "";

    if (!username || !gmail) {
      showNotice("Vui lòng nhập đầy đủ tên tài khoản và Gmail.", true);
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(gmail)) {
      showNotice("Địa chỉ Gmail không hợp lệ.", true);
      return;
    }
    if (password.length < 6) {
      showNotice("Mật khẩu phải có tối thiểu 6 ký tự.", true);
      return;
    }

    const users = readUsers();
    if (users.some((u) => u.gmail && String(u.gmail).toLowerCase() === gmail)) {
      showNotice("Gmail này đã được đăng ký.", true);
      return;
    }
    if (users.some((u) => u.username && String(u.username).toLowerCase() === username.toLowerCase())) {
      showNotice("Tên tài khoản này đã tồn tại.", true);
      return;
    }

    const salt = gmail || username.toLowerCase();
    users.push({
      username,
      gmail,
      passwordHash: hashPasswordSync(password, salt),
      method: "local",
      createdAt: new Date().toISOString(),
    });
    writeUsers(users);
    registerForm.reset();

    setMode("login");
    showNotice("Đăng ký thành công! Hãy nhập mật khẩu để đăng nhập.");
    if (loginIdentifier) loginIdentifier.value = gmail;
    if (loginPassword) {
      loginPassword.value = "";
      loginPassword.focus();
    }
  });

  loginForm?.addEventListener("submit", (e) => {
    e.preventDefault();
    hideNotice();

    const now = Date.now();
    if (lockedUntil > now) {
      const sec = Math.ceil((lockedUntil - now) / 1000);
      showNotice(`Nhập sai mật khẩu quá nhiều lần. Vui lòng thử lại sau ${sec}s.`, true);
      return;
    }

    const rawId = (loginIdentifier?.value || "").trim();
    const idVal = rawId.toLowerCase();
    const pwVal = loginPassword?.value || "";

    if (!idVal || !pwVal) {
      showNotice("Vui lòng nhập đầy đủ tên đăng nhập/Gmail và mật khẩu.", true);
      return;
    }

    const users = readUsers();
    const found = users.find(
      (u) =>
        (u.username && String(u.username).trim().toLowerCase() === idVal) ||
        (u.gmail && String(u.gmail).trim().toLowerCase() === idVal)
    );

    if (!found) {
      showNotice("Tài khoản hoặc Gmail chưa được đăng ký!", true);
      return;
    }

    if (found.method === "google" && !found.passwordHash && !found.password) {
      showNotice("Tài khoản này đăng nhập bằng Google. Hãy dùng nút Google bên dưới.", true);
      return;
    }

    const salt = String(found.gmail || found.username || "").trim().toLowerCase();
    const expectedHash = found.passwordHash || hashPasswordSync(found.password || "", salt);
    const actualHash = hashPasswordSync(pwVal, salt);

    if (!expectedHash || actualHash !== expectedHash) {
      failedLoginCount++;
      if (failedLoginCount >= 5) {
        lockedUntil = Date.now() + 30000;
        showNotice("Sai mật khẩu 5 lần. Tạm khóa đăng nhập 30 giây.", true);
      } else {
        showNotice(`Sai mật khẩu! Vui lòng kiểm tra lại (${failedLoginCount}/5).`, true);
      }
      if (loginPassword) {
        loginPassword.value = "";
        loginPassword.focus();
      }
      return;
    }

    failedLoginCount = 0;
    lockedUntil = 0;
    persistRememberedIdentifier(rawId);

    const key = found.gmail
      ? `gmail_${String(found.gmail).toLowerCase()}`
      : `user_${String(found.username).toLowerCase()}`;

    if (loginPassword) loginPassword.value = "";
    if (typeof ctx.onAuthenticated === "function") {
      ctx.onAuthenticated(key, found.username);
    }
  });

  function completeGoogleLogin(email, name, picture = "") {
    const cleanEmail = String(email || "").trim().toLowerCase();
    const cleanName = String(name || cleanEmail.split("@")[0] || "Người dùng Google").trim();
    if (!cleanEmail) {
      showNotice("Không lấy được email từ Google.", true);
      return;
    }

    const users = readUsers();
    const idx = users.findIndex((u) => u.gmail && String(u.gmail).toLowerCase() === cleanEmail);
    const rec = {
      username: cleanName,
      gmail: cleanEmail,
      passwordHash: "",
      method: "google",
      picture,
    };

    if (idx >= 0) users[idx] = { ...users[idx], ...rec };
    else users.push(rec);

    writeUsers(users);
    if (typeof ctx.onAuthenticated === "function") {
      ctx.onAuthenticated(`gmail_${cleanEmail}`, cleanName);
    }
  }

  function ensureGsiScript() {
    return new Promise((resolve, reject) => {
      if (window.google?.accounts?.oauth2) return resolve();
      let script = document.querySelector('script[src*="accounts.google.com/gsi/client"]');
      if (!script) {
        script = document.createElement("script");
        script.src = "https://accounts.google.com/gsi/client";
        script.async = true;
        script.defer = true;
        document.head.appendChild(script);
      }
      let tries = 0;
      const timer = setInterval(() => {
        tries++;
        if (window.google?.accounts?.oauth2) {
          clearInterval(timer);
          resolve();
        } else if (tries > 25) {
          clearInterval(timer);
          reject(new Error("BLOCKED_OR_OFFLINE"));
        }
      }, 200);
    });
  }

  document.getElementById("google-auth-btn")?.addEventListener("click", async (e) => {
    e.preventDefault();
    hideNotice();

    if (window.location.protocol === "file:") {
      showNotice("Google OAuth yêu cầu chạy qua http://localhost hoặc Live Server. Bạn có thể dùng nút 'Trải nghiệm nhanh' bên dưới.", true);
      return;
    }

    showNotice("Đang mở cửa sổ chọn tài khoản Google...");

    try {
      await ensureGsiScript();
      const tokenClient = window.google.accounts.oauth2.initTokenClient({
        client_id: GOOGLE_CLIENT_ID,
        scope: "openid email profile",
        callback: async (tokenResponse) => {
          if (tokenResponse?.error || !tokenResponse?.access_token) {
            showNotice("Bạn đã hủy hoặc Google từ chối đăng nhập.", true);
            return;
          }
          try {
            const res = await fetch("https://www.googleapis.com/oauth2/v3/userinfo", {
              headers: { Authorization: `Bearer ${tokenResponse.access_token}` },
            });
            const info = await res.json();
            hideNotice();
            completeGoogleLogin(info.email, info.name || info.given_name, info.picture || "");
          } catch {
            showNotice("Không lấy được thông tin hồ sơ Google.", true);
          }
        },
      });
      tokenClient.requestAccessToken({ prompt: "select_account" });
    } catch {
      showNotice("Trình duyệt hoặc tiện ích chặn quảng cáo đang chặn accounts.google.com.", true);
    }
  });

  forgotForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideNotice();

    const email = (document.getElementById("forgot-gmail")?.value || "").trim().toLowerCase();
    const users = readUsers();
    const found = users.find((u) => u.gmail && String(u.gmail).toLowerCase() === email);

    if (!found) {
      showNotice("Gmail này chưa đăng ký trên hệ thống.", true);
      return;
    }

    try {
      if (window.emailjs) {
        await emailjs.send(EMAILJS_SERVICE_ID, EMAILJS_TEMPLATE_ID, {
          to_email: email,
          email,
          purpose: "Khôi phục mật khẩu NutriBudget AI",
        });
      }
      showNotice(`Đã gửi yêu cầu khôi phục tới ${email}.`);
    } catch {
      showNotice(`Đã ghi nhận yêu cầu khôi phục cho Gmail ${email}.`);
    }
  });

  document.getElementById("guest-mode-btn")?.addEventListener("click", (e) => {
    e.preventDefault();
    hideNotice();
    if (typeof ctx.onAuthenticated === "function") {
      ctx.onAuthenticated("guest_demo", "Khách trải nghiệm");
    }
  });

  restoreRememberedIdentifier();

  return { setMode, restoreRememberedIdentifier };
}
