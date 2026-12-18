/* /funcionarios: pedidos de mesa/retirada (acesso aceito pelo admin).
 * O pedido é montado no cardápio do cliente (modo funcionário, ver cart.js). */

const STAFF_FORM_KEY = "rey_staff_form";
const STAGE_LABELS = {
  confirmado: "Recebido",
  preparando: "Em preparo",
  pronto: "Pronto ✅",
  em_rota: "Em rota",
  entregue: "Entregue",
  cancelado: "Cancelado",
};
let staffMode = "mesa";
let staffZone = "";
let staffSending = false;

function escapeHTML(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function formatPrice(value) {
  return `R$ ${Number(value || 0).toFixed(2).replace(".", ",")}`;
}

function showToast(message) {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.classList.add("show");
  setTimeout(() => toast.classList.remove("show"), 2500);
}

function showLoginError(message) {
  const el = document.getElementById("staff-login-error");
  el.textContent = message || "";
  el.style.display = message ? "block" : "none";
}

function setStaffFlag(on) {
  try {
    if (on) sessionStorage.setItem(CART_STAFF_FLAG, "1");
    else sessionStorage.removeItem(CART_STAFF_FLAG);
  } catch (_) { /* sem sessionStorage */ }
}

/* ---------- formulário (guardado na aba para sobreviver à ida ao cardápio) ---------- */

function saveForm() {
  const form = {
    mode: staffMode,
    zone: staffZone,
    street: document.getElementById("staff-street").value,
    name: document.getElementById("staff-name").value,
    payment: document.getElementById("staff-payment").value,
    notes: document.getElementById("staff-notes").value,
  };
  try { sessionStorage.setItem(STAFF_FORM_KEY, JSON.stringify(form)); } catch (_) { /* ok */ }
}

function restoreForm() {
  let form = {};
  try { form = JSON.parse(sessionStorage.getItem(STAFF_FORM_KEY) || "{}"); } catch (_) { form = {}; }
  document.getElementById("staff-street").value = form.street || "";
  staffZone = form.zone || "";
  document.getElementById("staff-name").value = form.name || "";
  if (form.payment) document.getElementById("staff-payment").value = form.payment;
  document.getElementById("staff-notes").value = form.notes || "";
  setMode(["retirada", "entrega"].includes(form.mode) ? form.mode : "mesa");
}

function clearForm() {
  ["staff-street", "staff-name", "staff-notes"].forEach((id) => { document.getElementById(id).value = ""; });
  staffZone = "";
  document.getElementById("staff-payment").selectedIndex = 0;
  saveForm();
}

function setMode(mode) {
  staffMode = mode;
  document.querySelectorAll(".staff-seg-btn").forEach((b) => b.classList.toggle("is-active", b.dataset.mode === mode));
  document.getElementById("staff-delivery-box").style.display = mode === "entrega" ? "" : "none";
  document.getElementById("staff-name-label").textContent =
    mode === "mesa" ? "Nome do cliente (opcional)" : mode === "retirada" ? "Nome de quem vai retirar" : "Nome do cliente";
  document.querySelectorAll("#staff-zones [data-zone]").forEach((b) => b.classList.toggle("is-on", b.dataset.zone === staffZone));
  saveForm();
}

/* ---------- carrinho do funcionário ---------- */

function renderCart() {
  const cart = cartLoad();
  const box = document.getElementById("staff-cart");
  if (!cart.length) {
    box.innerHTML = `<div class="empty-items">Nenhum item ainda. Busque no cardápio acima.</div>`;
  } else {
    box.innerHTML = cart.map((line) => `
      <div class="staff-cart-line">
        <div class="staff-cart-name">${escapeHTML(line.name)}${line.obs ? `<span class="staff-cart-obs">Obs: ${escapeHTML(line.obs)}</span>` : ""}</div>
        <div class="pos-stepper">
          <button type="button" class="pos-step-btn" data-key="${escapeHTML(line.key)}" data-delta="-1" aria-label="Menos">−</button>
          <span class="pos-qty">${line.qty}</span>
          <button type="button" class="pos-step-btn" data-key="${escapeHTML(line.key)}" data-delta="1" aria-label="Mais">+</button>
          <span class="staff-cart-sub">${formatPrice(line.unit_price * line.qty)}</span>
        </div>
      </div>`).join("");
    box.querySelectorAll(".pos-step-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const line = cartLoad().find((l) => l.key === btn.dataset.key);
        if (line) cartSetQty(line.key, line.qty + Number(btn.dataset.delta));
        renderCart();
      });
    });
  }
  document.getElementById("staff-total").textContent = formatPrice(cartTotal(cart));
  if (window.staffMenuRefresh) window.staffMenuRefresh();
}

/* ---------- sessão ---------- */

let waitTimer = null;

function stopWaiting() {
  if (waitTimer) { clearInterval(waitTimer); waitTimer = null; }
}

function showLogin(status, name) {
  setStaffFlag(false);
  document.getElementById("staff-login").style.display = "block";
  document.getElementById("staff-panel").style.display = "none";
  const waiting = status === "pending";
  document.getElementById("staff-ask").style.display = waiting ? "none" : "";
  document.getElementById("staff-wait").style.display = waiting ? "" : "none";
  document.getElementById("staff-wait-name").textContent = name || "";
  if (status === "rejected") showLoginError("O gerente recusou o acesso.");
  else if (waiting) showLoginError("");
  if (waiting) startWaiting(); else stopWaiting();
}

function showPanel() {
  stopWaiting();
  setStaffFlag(true);
  document.getElementById("staff-login").style.display = "none";
  document.getElementById("staff-panel").style.display = "block";
  restoreForm();
  renderCart();
  loadOrders();
  if (window.staffMenuInit) window.staffMenuInit();
}

/* Só consulta enquanto espera a resposta do gerente (a cada 4 s). */
function startWaiting() {
  if (waitTimer) return;
  waitTimer = setInterval(() => { if (!document.hidden) checkSession(); }, 4000);
}

async function checkSession() {
  try {
    const res = await fetch("/api/funcionarios/sessao", { cache: "no-store" });
    const data = await res.json();
    if (data.ok) showPanel();
    else if (data.status === "pending") showLogin("pending", data.name);
    else showLogin(data.status, data.name);
  } catch (error) {
    console.error(error);
    showLogin();
  }
}

document.getElementById("staff-ask-btn").addEventListener("click", async () => {
  const input = document.getElementById("staff-name-input");
  const name = input.value.trim();
  if (name.length < 2) { showLoginError("Digite seu nome."); return; }
  try {
    const res = await fetch("/api/funcionarios/solicitar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) { showLoginError(data.error || "Não foi possível pedir acesso."); return; }
    showLoginError("");
    input.value = "";
    showLogin("pending", data.name);
  } catch (error) {
    console.error(error);
    showLoginError("Não foi possível enviar o pedido. Tente novamente.");
  }
});

document.getElementById("staff-name-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter") document.getElementById("staff-ask-btn").click();
});

document.getElementById("staff-wait-cancel").addEventListener("click", async () => {
  await fetch("/api/funcionarios/logout", { method: "POST" }).catch(() => {});
  showLoginError("");
  showLogin();
});

document.getElementById("staff-claiton-toggle").addEventListener("click", () => {
  const box = document.getElementById("staff-claiton-box");
  box.style.display = box.style.display === "none" ? "" : "none";
  if (box.style.display === "") document.getElementById("staff-claiton-pw").focus();
});

async function loginClaiton() {
  const input = document.getElementById("staff-claiton-pw");
  if (!input.value) { showLoginError("Digite a senha."); return; }
  try {
    const res = await fetch("/api/funcionarios/login-claiton", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: input.value }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) { showLoginError(data.error || "Senha incorreta."); return; }
    showLoginError("");
    input.value = "";
    showPanel();
  } catch (error) {
    console.error(error);
    showLoginError("Não foi possível entrar. Tente novamente.");
  }
}

document.getElementById("staff-claiton-btn").addEventListener("click", loginClaiton);
document.getElementById("staff-claiton-pw").addEventListener("keydown", (event) => {
  if (event.key === "Enter") loginClaiton();
});

document.getElementById("staff-logout-btn").addEventListener("click", async () => {
  await fetch("/api/funcionarios/logout", { method: "POST" }).catch(() => {});
  showLogin();
});

/* ---------- enviar pedido ---------- */

document.getElementById("staff-send-btn").addEventListener("click", async () => {
  if (staffSending) return;
  const cart = cartLoad();
  if (!cart.length) { showToast("Adicione pelo menos um item"); return; }
  const street = document.getElementById("staff-street").value.trim();
  const name = document.getElementById("staff-name").value.trim();
  if (staffMode === "retirada" && !name) { showToast("Digite o nome de quem vai retirar"); return; }
  if (staffMode === "entrega") {
    if (!staffZone) { showToast("Escolha o bairro"); return; }
    if (!name) { showToast("Digite o nome do cliente"); return; }
    if (street.length < 3) { showToast("Digite o endereço"); return; }
  }

  staffSending = true;
  const btn = document.getElementById("staff-send-btn");
  btn.disabled = true;
  try {
    const res = await fetch("/api/funcionarios/pedidos", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode: staffMode,
        zone: staffZone,
        street,
        customer_name: name,
        payment_method: document.getElementById("staff-payment").value,
        notes: document.getElementById("staff-notes").value.trim(),
        items: cart.map((l) => ({ name: l.name, qty: l.qty, unit_price: l.unit_price, pizza_count: l.pizza_count || 0, obs: l.obs || "", type: l.type, id: l.id, sel: l.sel })),
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) { showToast(data.error || "Código expirado"); showLogin(); return; }
    if (!res.ok || !data.ok) { showToast(data.error || "Não foi possível enviar o pedido"); return; }
    cartClear();
    clearForm();
    renderCart();
    showToast(`Pedido #${data.order_id} enviado para a cozinha`);
    loadOrders();
  } catch (error) {
    console.error(error);
    showToast("Sem conexão. Tente de novo.");
  } finally {
    staffSending = false;
    btn.disabled = false;
  }
});

/* ---------- pedidos desta noite ---------- */

function orderCard(o) {
  const time = String(o.created_at || "").slice(11, 16);
  const items = o.items.map((i) => `<li>${i.qty}x ${escapeHTML(i.name)}${i.obs ? ` <em>(${escapeHTML(i.obs)})</em>` : ""}</li>`).join("");
  const done = o.stage === "entregue" || o.stage === "cancelado";
  return `
    <article class="staff-order stage-${escapeHTML(o.stage)}${done ? " is-done" : ""}">
      <header class="staff-order-head">
        <strong>#${o.id} · ${o.is_mesa ? "🍽️" : o.is_delivery ? "🛵" : "🏪"} ${escapeHTML(o.label)}</strong>
        <span class="staff-stage">${STAGE_LABELS[o.stage] || escapeHTML(o.stage)}</span>
      </header>
      <ul class="staff-order-items">${items}</ul>
      <p class="field-hint">${time} · ${formatPrice(o.total)} · ${escapeHTML(o.payment_method)}${o.notes ? ` · Obs: ${escapeHTML(o.notes)}` : ""}</p>
      ${o.is_delivery && o.address ? `<p class="field-hint">📍 ${escapeHTML(o.address)}</p>` : ""}
      ${o.stage === "pronto" && !o.is_delivery ? `<button type="button" class="save-btn staff-deliver-btn" data-id="${o.id}">${o.is_mesa ? "Entregue na mesa" : "Cliente retirou"}</button>` : ""}
    </article>`;
}

async function loadOrders() {
  const box = document.getElementById("staff-orders");
  try {
    const res = await fetch("/api/funcionarios/pedidos", { cache: "no-store" });
    if (res.status === 401) { showLogin(); return; }
    const data = await res.json();
    const orders = data.orders || [];
    if (!orders.length) { box.innerHTML = `<div class="empty-items">Nenhum pedido feito aqui nesta noite.</div>`; return; }
    const active = orders.filter((o) => o.stage !== "entregue" && o.stage !== "cancelado");
    const done = orders.filter((o) => o.stage === "entregue" || o.stage === "cancelado");
    box.innerHTML = active.map(orderCard).join("")
      + (done.length ? `<h3 class="pos-category-title staff-done-title">Finalizados (${done.length})</h3>${done.map(orderCard).join("")}` : "");
    box.querySelectorAll(".staff-deliver-btn").forEach((btn) => btn.addEventListener("click", () => markDelivered(btn)));
  } catch (error) {
    console.error(error);
    box.innerHTML = `<div class="empty-items">Erro ao carregar os pedidos.</div>`;
  }
}

async function markDelivered(btn) {
  btn.disabled = true;
  try {
    const res = await fetch(`/api/funcionarios/pedidos/${btn.dataset.id}/entregue`, { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) { showLogin(); return; }
    if (!res.ok || !data.ok) showToast(data.error || "Não foi possível marcar");
  } catch (_) {
    showToast("Sem conexão. Tente de novo.");
  }
  loadOrders();
}

/* ---------- eventos ---------- */

document.querySelectorAll(".staff-seg-btn").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
["staff-street", "staff-name", "staff-payment", "staff-notes"].forEach((id) => {
  document.getElementById(id).addEventListener("input", saveForm);
});
document.getElementById("staff-zones").addEventListener("click", (e) => {
  const b = e.target.closest("[data-zone]");
  if (!b) return;
  staffZone = b.dataset.zone;
  setMode(staffMode);
});
document.getElementById("staff-refresh-btn").addEventListener("click", loadOrders);
// Sem polling (plano pequeno do Render): atualiza ao voltar para a aba.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && document.getElementById("staff-panel").style.display !== "none") {
    renderCart();
    loadOrders();
  }
});

window.addEventListener("pageshow", (event) => { if (event.persisted) checkSession(); });

checkSession();
