const $ = (id) => document.getElementById(id);
const fmt = (n) => Math.round(n).toLocaleString("en-US");

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(typeof err.detail === "string" ? err.detail : "Request failed");
  }
  return res.json();
}

function renderStatus(data) {
  const names = { daily: "Today", weekly: "This week", monthly: "This month" };
  $("cards").innerHTML = ["daily", "weekly", "monthly"].map((k) => {
    const s = data.status[k];
    const limit = s.limit ? `of ${fmt(s.limit)} TZS` : "no limit set";
    const sub = s.limit
      ? (s.remaining >= 0 ? `${fmt(s.remaining)} TZS left` : `Over by ${fmt(-s.remaining)} TZS`)
      : "Set your earnings to track";
    return `<div class="card ${s.level}">
      <h3>${names[k]}</h3>
      <div class="big">${fmt(s.spent)} TZS</div>
      <div class="bar"><div style="width:${Math.min(s.percent, 100)}%"></div></div>
      <div class="sub">${limit} · ${s.limit ? s.percent + "%" : ""}</div>
      <div class="sub">${sub}</div>
    </div>`;
  }).join("");

  $("alerts").innerHTML = data.alerts.length
    ? data.alerts.map((a) => `<div class="alert ${a.level}">${a.level === "over" ? "🚨" : "⚠️"} ${a.message}</div>`).join("")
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
    <td>${e.spent_on}</td><td>${escapeHtml(e.purpose)}</td>
    <td>${fmt(e.amount)} ${e.currency}</td><td>${fmt(e.amount_tzs ?? e.amount)}</td>
    <td><button class="del" onclick="removeExpense(${e.id})">✕</button></td></tr>`).join("")
    || `<tr><td colspan="5">No expenses yet.</td></tr>`;
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function loadLimits() {
  const l = await api("/limits");
  if (l.income_input) { $("income").value = l.income_input; $("income_period").value = l.income_period; }
  $("daily").value = l.daily || "";
  $("weekly").value = l.weekly || "";
}

async function refresh() {
  try {
    renderStatus(await api("/status"));
    await loadExpenses();
  } catch (e) { console.error(e); }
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
    $("amount").value = ""; $("purpose").value = "";
    refresh();
  } catch (e) { alert(e.message); }
});

$("limits-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = {};
  if ($("income").value) { body.income = parseFloat($("income").value); body.income_period = $("income_period").value; }
  if ($("daily").value) body.daily = parseFloat($("daily").value);
  if ($("weekly").value) body.weekly = parseFloat($("weekly").value);
  try {
    await api("/limits", { method: "PUT", body: JSON.stringify(body) });
    await loadLimits();
    refresh();
  } catch (e) { alert(e.message); }
});

$("advice-btn").addEventListener("click", async () => {
  $("advice").textContent = "Thinking...";
  try { $("advice").textContent = (await api("/advice")).advice; }
  catch (e) { $("advice").textContent = "Error: " + e.message; }
});

$("spent_on").valueAsDate = new Date();
loadLimits();
refresh();
setInterval(refresh, 30000);  // keep dashboard live
