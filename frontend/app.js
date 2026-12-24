const $ = (id) => document.getElementById(id);
const fmt = (n) => Math.round(n).toLocaleString("en-US");
const SESSION_KEY = "budget_ai_session";

let session = loadSession();
let currentUser = null;
let refreshTimer = null;

function loadSession() {
  try {
    return JSON.parse(localStorage.getItem(SESSION_KEY) || "null");
  } catch {
    return null;
  }
}

function saveSession(data) {
  session = {
    access_token: data.access_token,
    refresh_token: data.refresh_token || session?.refresh_token || null,
  };
  localStorage.setItem(SESSION_KEY, JSON.stringify(session));
}

function clearSession() {
  session = null;
  currentUser = null;
  localStorage.removeItem(SESSION_KEY);
  if (refreshTimer) {
    clearInterval(refreshTimer);
    refreshTimer = null;
  }
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function showMsg(elId, text, type = "error") {
  const el = $(elId);
  el.textContent = text;
  el.className = `msg ${type}`;
}

function hideMsg(elId) {
  $(elId).className = "msg hidden";
}

function showAuth(message = "", type = "error") {
  $("auth-view").classList.remove("hidden");
  $("app-view").classList.add("hidden");
  $("user-bar").classList.add("hidden");
  $("updated").textContent = "";
  if (message) showMsg("auth-msg", message, type);
  else hideMsg("auth-msg");
}

function showApp(user) {
  currentUser = user;
  $("user-label").textContent = user.full_name || user.email;
  $("auth-view").classList.add("hidden");
  $("app-view").classList.remove("hidden");
  $("user-bar").classList.remove("hidden");
  $("spent_on").valueAsDate = new Date();
  loadLimits();
  refresh();
  if (refreshTimer) clearInterval(refreshTimer);
  refreshTimer = setInterval(refresh, 30000);
}

async function tryRefreshToken() {
  if (!session?.refresh_token) return false;
  try {
    const res = await fetch("/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: session.refresh_token }),
    });
    if (!res.ok) return false;
    const data = await res.json();
    saveSession(data);
    return true;
  } catch {
    return false;
  }
}

async function api(path, opts = {}, { auth = true, retry = true } = {}) {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  if (auth && session?.access_token) {
    headers.Authorization = `Bearer ${session.access_token}`;
  }
  const res = await fetch(path, { ...opts, headers });
  if (res.status === 401 && auth && retry) {
    const refreshed = await tryRefreshToken();
    if (refreshed) return api(path, opts, { auth, retry: false });
    clearSession();
    showAuth("Your session expired. Please sign in again.");
    throw new Error("Session expired");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(typeof err.detail === "string" ? err.detail : "Request failed");
  }
  return res.json();
}

// --- Auth tabs & forms ---
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
    $("login-form").classList.toggle("hidden", tab !== "login");
    $("signup-form").classList.toggle("hidden", tab !== "signup");
    $("forgot-form").classList.toggle("hidden", tab !== "forgot");
    hideMsg("auth-msg");
  });
});

$("login-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  hideMsg("auth-msg");
  try {
    const data = await api("/auth/login", {
      method: "POST",
      body: JSON.stringify({
        email: $("login-email").value.trim(),
        password: $("login-password").value,
      }),
    }, { auth: false });
    saveSession(data);
    $("login-password").value = "";
    showApp(data.user);
  } catch (e) {
    showMsg("auth-msg", e.message, "error");
  }
});

$("signup-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  hideMsg("auth-msg");
  try {
    const data = await api("/auth/signup", {
      method: "POST",
      body: JSON.stringify({
        full_name: $("signup-name").value.trim(),
        email: $("signup-email").value.trim(),
        password: $("signup-password").value,
      }),
    }, { auth: false });
    if (data.needs_email_confirmation) {
      showMsg("auth-msg", data.message, "success");
      $("signup-form").reset();
      return;
    }
    saveSession(data);
    $("signup-form").reset();
    showApp(data.user);
  } catch (e) {
    showMsg("auth-msg", e.message, "error");
  }
});

$("forgot-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  hideMsg("auth-msg");
  try {
    const data = await api("/auth/forgot-password", {
      method: "POST",
      body: JSON.stringify({ email: $("forgot-email").value.trim() }),
    }, { auth: false });
    showMsg("auth-msg", data.message, "success");
  } catch (e) {
    showMsg("auth-msg", e.message, "error");
  }
});

$("logout-btn").addEventListener("click", async () => {
  try { await api("/auth/logout", { method: "POST" }); } catch {}
  clearSession();
  $("expenses").innerHTML = "";
  $("cards").innerHTML = "";
  $("advice").textContent = 'Press "Get advice" to analyze your spending.';
  showAuth("Signed out.", "success");
});

// --- Profile modal ---
$("profile-btn").addEventListener("click", () => {
  hideMsg("profile-msg");
  $("profile-email").value = currentUser?.email || "";
  $("profile-name").value = currentUser?.full_name || "";
  $("new-password").value = "";
  $("profile-modal").classList.remove("hidden");
});

$("close-profile").addEventListener("click", () => {
  $("profile-modal").classList.add("hidden");
});

$("profile-modal").addEventListener("click", (ev) => {
  if (ev.target === $("profile-modal")) $("profile-modal").classList.add("hidden");
});

$("profile-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    const user = await api("/auth/me", {
      method: "PATCH",
      body: JSON.stringify({ full_name: $("profile-name").value.trim() }),
    });
    currentUser = user;
    $("user-label").textContent = user.full_name || user.email;
    showMsg("profile-msg", "Name updated.", "success");
  } catch (e) {
    showMsg("profile-msg", e.message, "error");
  }
});

$("password-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    const data = await api("/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ password: $("new-password").value }),
    });
    $("new-password").value = "";
    showMsg("profile-msg", data.message, "success");
  } catch (e) {
    showMsg("profile-msg", e.message, "error");
  }
});

// --- Dashboard ---
function renderStatus(data) {
  const names = { daily: "Today", weekly: "This week", monthly: "This month" };
  $("cards").innerHTML = ["daily", "weekly", "monthly"].map((k) => {
    const s = data.status[k];
    const hasLimit = s.limit !== null && s.limit !== undefined;
    const limit = hasLimit ? `of ${fmt(s.limit)} TZS` : "no limit set";
    const sub = hasLimit
      ? (s.remaining >= 0 ? `${fmt(s.remaining)} TZS left` : `Over by ${fmt(-s.remaining)} TZS`)
      : "Set your earnings to track";
    return `<div class="card ${s.level}">
      <h3>${names[k]}</h3>
      <div class="big">${fmt(s.spent)} TZS</div>
      <div class="bar"><div style="width:${Math.min(s.percent, 100)}%"></div></div>
      <div class="sub">${limit}${hasLimit ? " · " + s.percent + "%" : ""}</div>
      <div class="sub">${sub}</div>
    </div>`;
  }).join("");

  $("alerts").innerHTML = data.alerts.length
    ? data.alerts.map((a) => `<div class="alert ${a.level}">${a.level === "over" ? "🚨" : "⚠️"} ${escapeHtml(a.message)}</div>`).join("")
    : `<div class="alert ok">✅ You are within your limits.</div>`;
  const notice = data.auto_limits
    ? `Auto daily limit: ${fmt(data.base_daily)} TZS/day (today: ${fmt(data.status.daily.limit)}). `
    : "";
  $("basis").textContent = notice + (data.limit_basis ? "Basis: " + data.limit_basis : "");
  $("updated").textContent = "Updated " + new Date().toLocaleTimeString();
}

async function loadExpenses() {
  const rows = await api("/expenses?limit=30");
  $("expenses").innerHTML = rows.map((e) => `<tr>
    <td>${escapeHtml(e.spent_on)}</td><td>${escapeHtml(e.purpose)}</td>
    <td>${fmt(e.amount)} ${escapeHtml(e.currency)}</td><td>${fmt(e.amount_tzs ?? e.amount)}</td>
    <td><button class="del" onclick="removeExpense(${Number(e.id)})">✕</button></td></tr>`).join("")
    || `<tr><td colspan="5">No expenses yet.</td></tr>`;
}

async function loadLimits() {
  try {
    const l = await api("/limits");
    $("income").value = l.income_input || "";
    $("income_period").value = l.income_period || "monthly";
    $("daily").value = l.daily || "";
    $("weekly").value = l.weekly || "";
  } catch (e) {
    console.error(e);
  }
}

async function refresh() {
  if (!session?.access_token) return;
  try {
    renderStatus(await api("/status"));
    await loadExpenses();
  } catch (e) {
    console.error(e);
  }
}

async function removeExpense(id) {
  await api(`/expenses/${id}`, { method: "DELETE" });
  refresh();
}

$("expense-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = {
    amount: parseFloat($("amount").value),
    currency: $("currency").value,
    purpose: $("purpose").value,
  };
  if ($("spent_on").value) body.spent_on = $("spent_on").value;
  try {
    await api("/expenses", { method: "POST", body: JSON.stringify(body) });
    $("amount").value = "";
    $("purpose").value = "";
    refresh();
  } catch (e) {
    alert(e.message);
  }
});

$("limits-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = {};
  if ($("income").value) {
    body.income = parseFloat($("income").value);
    body.income_period = $("income_period").value;
  }
  if ($("daily").value) body.daily = parseFloat($("daily").value);
  if ($("weekly").value) body.weekly = parseFloat($("weekly").value);
  try {
    await api("/limits", { method: "PUT", body: JSON.stringify(body) });
    await loadLimits();
    refresh();
  } catch (e) {
    alert(e.message);
  }
});

$("advice-btn").addEventListener("click", async () => {
  $("advice").textContent = "Thinking...";
  try {
    $("advice").textContent = (await api("/advice")).advice;
  } catch (e) {
    $("advice").textContent = "Error: " + e.message;
  }
});

// --- Boot ---
(async function boot() {
  if (!session?.access_token) {
    showAuth();
    return;
  }
  try {
    const user = await api("/auth/me");
    showApp(user);
  } catch {
    showAuth();
  }
})();
