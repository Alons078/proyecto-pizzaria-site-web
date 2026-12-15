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
let staffSending = false;
let staffFee = null;   // controle da taxa de entrega (cartAttachDeliveryFee), criado em setupDelivery()
const staffById = (id) => document.getElementById(id);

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

function selectedZone() {
  const btn = document.querySelector("#staff-address-field .zone-option.selected");
  return btn ? btn.dataset.zone : "";
}

function saveForm() {
  const form = {
    mode: staffMode,
    table: staffById("staff-table").value,
    name: staffById("staff-name").value,
    phone: staffById("staff-phone").value,
    zone: selectedZone(),
    street: staffById("staff-street").value,
    payment: staffById("staff-payment").value,
    troco: staffById("staff-troco").value,
    notes: staffById("staff-notes").value,
  };
  try { sessionStorage.setItem(STAFF_FORM_KEY, JSON.stringify(form)); } catch (_) { /* ok */ }
}

function restoreForm() {
  let form = {};
  try { form = JSON.parse(sessionStorage.getItem(STAFF_FORM_KEY) || "{}"); } catch (_) { form = {}; }
  staffById("staff-table").value = form.table || "";
  staffById("staff-name").value = form.name || "";
  staffById("staff-phone").value = form.phone || "";
  if (form.payment) staffById("staff-payment").value = form.payment;
  staffById("staff-troco").value = form.troco || "";
  staffById("staff-notes").value = form.notes || "";
  // Zona e rua: o clique no botão é quem liga o endereço escondido (cart.js).
  const zoneBtn = [...document.querySelectorAll("#staff-address-field .zone-option")].find((b) => b.dataset.zone === form.zone);
  if (zoneBtn && !zoneBtn.classList.contains("selected")) zoneBtn.click();
  const street = staffById("staff-street");
  street.value = form.street || "";
  street.dispatchEvent(new Event("input", { bubbles: true }));
  setMode(["retirada", "entrega"].includes(form.mode) ? form.mode : "mesa");
}

function clearForm() {
  ["staff-table", "staff-name", "staff-phone", "staff-street", "staff-troco", "staff-notes"].forEach((id) => { staffById(id).value = ""; });
  staffById("staff-street").dispatchEvent(new Event("input", { bubbles: true }));
  document.querySelectorAll("#staff-address-field .zone-option").forEach((b) => b.classList.remove("selected"));
  document.querySelector("#staff-address-field .zone-address-wrap").style.display = "none";
  staffById("staff-address").value = "";
  staffById("staff-address").dispatchEvent(new Event("input", { bubbles: true }));
  staffById("staff-payment").selectedIndex = 0;
  updateTroco();
  saveForm();
}

const MODE_NAME_LABEL = {
  mesa: "Nome do cliente (opcional)",
  retirada: "Nome de quem vai retirar",
  entrega: "Nome do cliente",
};

function setMode(mode) {
  staffMode = mode;
  document.querySelectorAll(".staff-seg-btn").forEach((b) => b.classList.toggle("is-active", b.dataset.mode === mode));
  staffById("staff-table-field").style.display = mode === "mesa" ? "" : "none";
  staffById("staff-phone-field").style.display = mode === "entrega" ? "" : "none";
  staffById("staff-delivery-box").style.display = mode === "entrega" ? "" : "none";
  staffById("staff-name-label").textContent = MODE_NAME_LABEL[mode] || MODE_NAME_LABEL.mesa;
  // A taxa só existe na entrega: a marca escondida liga/desliga o cálculo (cart.js).
  const flag = staffById("staff-delivery-flag");
  flag.value = mode === "entrega" ? CART_DELIVERY_VALUE : "";
  flag.dispatchEvent(new Event("change"));
  updateTroco();
  updateTotal();
  saveForm();
}

/* ---------- entrega: taxa e troco ---------- */

function setupDelivery() {
  staffFee = cartAttachDeliveryFee({
    deliverySelect: staffById("staff-delivery-flag"),
    addressInput: staffById("staff-address"),
    mount: staffById("staff-fee-mount"),
    onChange: () => { updateTotal(); updateTroco(); },
  });
  cartAttachDeliveryZone(staffById("staff-address-field"));
  // Depois do cart.js: aí a zona já está marcada quando o formulário é guardado.
  document.querySelectorAll("#staff-address-field .zone-option").forEach((b) => b.addEventListener("click", saveForm));
}

function grandTotal() {
  return cartTotal(cartLoad()) + (staffMode === "entrega" && staffFee ? staffFee.feeAmount() : 0);
}

function updateTotal() {
  const feeText = staffMode === "entrega" && staffFee ? staffFee.feeText() : null;
  staffById("staff-fee-row").style.display = feeText ? "block" : "none";
  staffById("staff-fee-value").textContent = feeText || "";
  staffById("staff-total").textContent = formatPrice(grandTotal());
}

function updateTroco() {
  const show = staffMode === "entrega" && staffById("staff-payment").value === "Dinheiro";
  staffById("staff-troco-field").style.display = show ? "" : "none";
  const out = staffById("staff-troco-result");
  out.classList.remove("troco-warning");
  const raw = staffById("staff-troco").value.trim();
  if (!show || !raw) { out.textContent = ""; return; }
  const paid = Number(raw);
  if (!Number.isFinite(paid) || paid < grandTotal()) {
    out.textContent = `Valor menor que o total do pedido (${formatPrice(grandTotal())}).`;
    out.classList.add("troco-warning");
    return;
  }
  out.textContent = `Troco: ${formatPrice(paid - grandTotal())}`;
}

/* ---------- carrinho do funcionário ---------- */

/* Chave da linha com a observação: a mesma pizza com observações diferentes
 * vira linhas diferentes (a cozinha precisa saber qual é qual). */
function noteKey(baseKey, note) {
  const text = String(note || "").trim().toLowerCase();
  if (!text) return baseKey;
  let h = 5381;
  for (let i = 0; i < text.length; i++) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0;
  return `${baseKey}-obs-${h.toString(36)}`;
}

function setLineNote(key, note) {
  const cart = cartLoad();
  const line = cart.find((l) => l.key === key);
  if (!line) return;
  const base = line.base_key || line.key;
  line.base_key = base;
  line.note = String(note || "").trim().slice(0, 300);
  const newKey = noteKey(base, line.note);
  const twin = cart.find((l) => l !== line && l.key === newKey);
  if (twin) { twin.qty += line.qty; cart.splice(cart.indexOf(line), 1); } else { line.key = newKey; }
  cartSave(cart);
}

let noteEditKey = null;   // linha com o campo de observação aberto

function renderCart() {
  const cart = cartLoad();
  const box = staffById("staff-cart");
  if (!cart.length) {
    box.innerHTML = `<div class="empty-items">Nenhum item ainda. Busque no cardápio acima.</div>`;
  } else {
    box.innerHTML = cart.map((line) => `
      <div class="staff-cart-line">
        <div class="staff-cart-name">${escapeHTML(line.name)}</div>
        ${noteEditKey === line.key ? `
          <div class="staff-note-edit">
            <input type="text" class="staff-note-input" maxlength="300" value="${escapeHTML(line.note || "")}" placeholder="Ex.: sem cebola" data-key="${escapeHTML(line.key)}">
            <button type="button" class="add-item-btn staff-note-ok" data-key="${escapeHTML(line.key)}">OK</button>
          </div>`
          : `<div class="staff-note-row">${line.note ? `<span class="staff-note-text">📝 ${escapeHTML(line.note)}</span>` : ""}
              <button type="button" class="staff-note-btn" data-key="${escapeHTML(line.key)}">${line.note ? "Editar obs." : "+ Observação"}</button></div>`}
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
    box.querySelectorAll(".staff-note-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        noteEditKey = btn.dataset.key;
        renderCart();
        const input = box.querySelector(".staff-note-input");
        if (input) input.focus();
      });
    });
    const finishNote = (input) => {
      setLineNote(input.dataset.key, input.value);
      noteEditKey = null;
      renderCart();
    };
    box.querySelectorAll(".staff-note-input").forEach((input) => {
      input.addEventListener("keydown", (event) => { if (event.key === "Enter") finishNote(input); });
    });
    box.querySelectorAll(".staff-note-ok").forEach((btn) => {
      btn.addEventListener("click", () => finishNote(box.querySelector(".staff-note-input")));
    });
  }
  updateTotal();
  updateTroco();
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

let deliveryReady = false;

function showPanel() {
  stopWaiting();
  if (!deliveryReady) { setupDelivery(); deliveryReady = true; }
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

staffById("staff-send-btn").addEventListener("click", async () => {
  if (staffSending) return;
  const cart = cartLoad();
  if (!cart.length) { showToast("Adicione pelo menos um item"); return; }
  const table = staffById("staff-table").value.trim();
  const name = staffById("staff-name").value.trim();
  if (staffMode === "mesa" && !table) { showToast("Digite o número da mesa"); return; }
  if (staffMode === "retirada" && !name) { showToast("Digite o nome de quem vai retirar"); return; }
  if (staffMode === "entrega") {
    if (!name) { showToast("Digite o nome do cliente"); return; }
    if (!staffById("staff-address").value.trim()) { showToast("Escolha o bairro e digite a rua e o número"); return; }
  }

  staffSending = true;
  const btn = staffById("staff-send-btn");
  btn.disabled = true;
  try {
    // Entrega: confere a taxa antes de enviar (se não achar a zona, vai "a combinar").
    if (staffMode === "entrega" && staffFee && !staffFee.isResolved()) {
      await staffFee.calculate();
      updateTotal();
      updateTroco();
    }
    const payload = {
      mode: staffMode,
      table,
      customer_name: name,
      payment_method: staffById("staff-payment").value,
      notes: staffById("staff-notes").value.trim(),
      items: cart.map((l) => ({ name: l.name, qty: l.qty, unit_price: l.unit_price, pizza_count: l.pizza_count || 0, type: l.type, id: l.id, sel: l.sel, note: l.note || "" })),
    };
    if (staffMode === "entrega") {
      payload.address = staffById("staff-address").value.trim();
      payload.customer_phone = staffById("staff-phone").value.trim();
      const troco = staffById("staff-troco").value.trim();
      if (payload.payment_method === "Dinheiro" && troco) payload.troco_paid_with = Number(troco);
    }
    const res = await fetch("/api/funcionarios/pedidos", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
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
  const items = o.items.map((i) => `<li>${i.qty}x ${escapeHTML(i.name)}${i.note ? `<br><em class="item-note">📝 ${escapeHTML(i.note)}</em>` : ""}</li>`).join("");
  const done = o.stage === "entregue" || o.stage === "cancelado";
  return `
    <article class="staff-order stage-${escapeHTML(o.stage)}${done ? " is-done" : ""}">
      <header class="staff-order-head">
        <strong>#${o.id} · ${o.is_mesa ? "🍽️" : o.is_delivery ? "🛵" : "🏪"} ${escapeHTML(o.label)}</strong>
        <span class="staff-stage">${STAGE_LABELS[o.stage] || escapeHTML(o.stage)}</span>
      </header>
      <ul class="staff-order-items">${items}</ul>
      ${o.is_delivery && o.address ? `<p class="field-hint">📍 ${escapeHTML(o.address)}</p>` : ""}
      <p class="field-hint">${time} · ${formatPrice(o.total)} · ${escapeHTML(o.payment_method)}${o.notes ? ` · Obs: ${escapeHTML(o.notes)}` : ""}</p>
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
["staff-table", "staff-name", "staff-phone", "staff-street", "staff-payment", "staff-troco", "staff-notes"].forEach((id) => {
  staffById(id).addEventListener("input", saveForm);
});
staffById("staff-payment").addEventListener("change", () => { updateTroco(); saveForm(); });
staffById("staff-troco").addEventListener("input", updateTroco);

document.getElementById("staff-add-btn")?.addEventListener("click", saveForm);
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
