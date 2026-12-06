/* Painel admin em 5 abas (Hoje, Cardápio, Vitrine, Relatórios, Ajustes).
 * Só organiza a tela: os dados continuam todos no admin.js. */

const ADM_VIEW_KEY = "rey-admin-view";
const ADM_SUB_KEY = "rey-admin-sub";
const admSubState = (() => { try { return JSON.parse(localStorage.getItem(ADM_SUB_KEY) || "{}"); } catch (_) { return {}; } })();
let admDirty = false;
let admMenuTerm = "";
let admMenuFilter = "todos";

/* ---------- abas principais ---------- */

function admShowView(name) {
  const views = [...document.querySelectorAll(".adm-view")];
  const view = views.find((v) => v.dataset.view === name) || views[0];
  views.forEach((v) => { v.hidden = v !== view; });
  document.querySelectorAll(".adm-nav-btn").forEach((b) => {
    const on = b.dataset.view === view.dataset.view;
    b.classList.toggle("active", on);
    if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  document.getElementById("adm-title").textContent = view.dataset.title;
  document.getElementById("adm-sub").textContent = view.dataset.sub;
  try { localStorage.setItem(ADM_VIEW_KEY, view.dataset.view); } catch (_) { /* ok */ }
  window.scrollTo({ top: 0 });
}

document.querySelectorAll(".adm-nav-btn").forEach((b) => b.addEventListener("click", () => admShowView(b.dataset.view)));
document.getElementById("adm-status-pill").addEventListener("click", () => admShowView("hoje"));

// Links internos: data-goto="aba", data-sub="sub-aba", data-open="id de um <details>".
document.addEventListener("click", (event) => {
  const link = event.target.closest("[data-goto]");
  if (!link) return;
  admShowView(link.dataset.goto);
  if (link.dataset.sub) admPickSub(document.querySelector(`.adm-view[data-view="${link.dataset.goto}"]`), link.dataset.sub);
  if (link.dataset.open) { const d = document.getElementById(link.dataset.open); if (d) { d.open = true; d.scrollIntoView({ block: "start" }); } }
});

/* ---------- sub-abas (Cardápio e Relatórios) ---------- */

function admSubTargets(view) {
  return [...view.querySelectorAll(":scope > [data-sub-label]")];
}

function admRenderSubtabs(view) {
  const bar = view.querySelector(".adm-subtabs");
  if (!bar) return;
  const targets = admSubTargets(view);
  const labels = targets.map((t) => t.dataset.subLabel);
  const current = labels.includes(admSubState[view.dataset.view]) ? admSubState[view.dataset.view] : labels[0];
  bar.innerHTML = labels.map((l) => `<button type="button" role="tab" data-label="${escapeHTML(l)}">${escapeHTML(l)}</button>`).join("");
  bar.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => admPickSub(view, b.dataset.label)));
  admPickSub(view, current, true);
}

function admPickSub(view, label, quiet) {
  if (!view) return;
  admSubState[view.dataset.view] = label;
  if (!quiet) { try { localStorage.setItem(ADM_SUB_KEY, JSON.stringify(admSubState)); } catch (_) { /* ok */ } }
  view.querySelectorAll(".adm-subtabs button").forEach((b) => {
    const on = b.dataset.label === label;
    b.classList.toggle("active", on);
    b.setAttribute("aria-selected", String(on));
  });
  admSubTargets(view).forEach((t) => { t.hidden = t.dataset.subLabel !== label; });
  if (view.dataset.view === "cardapio") admApplyMenuFilter();
}

const admMenuView = document.querySelector('.adm-view[data-view="cardapio"]');
const admRelView = document.querySelector('.adm-view[data-view="relatorios"]');
admRenderSubtabs(admRelView);
admRenderSubtabs(admMenuView);

// Seções novas entram/saem pelo admin.js: refaz as sub-abas quando isso acontece.
new MutationObserver((list) => {
  if (list.some((m) => [...m.addedNodes, ...m.removedNodes].some((n) => n.nodeType === 1 && n.matches?.("[data-sub-label]")))) {
    admRenderSubtabs(admMenuView);
  }
}).observe(admMenuView, { childList: true });

// "+ Adicionar nova seção" e "+ Adicionar produto" levam até a sub-aba certa.
document.getElementById("add-section-btn")?.addEventListener("click", () => {
  setTimeout(() => {
    const last = [...admMenuView.querySelectorAll(".custom-section-panel")].pop();
    if (last) admPickSub(admMenuView, last.dataset.subLabel);
  }, 0);
});

/* ---------- busca e filtros do cardápio ---------- */

function admApplyMenuFilter() {
  const searching = admMenuTerm !== "" || admMenuFilter !== "todos";
  const listIds = Object.values(ITEM_LIST_IDS);
  const itemPanels = admSubTargets(admMenuView).filter((t) => listIds.some((id) => t.querySelector(`#${CSS.escape(id)}`)));
  admMenuView.querySelector(".adm-subtabs").classList.toggle("is-dimmed", searching);
  if (!searching) {
    admSubTargets(admMenuView).forEach((t) => { t.hidden = t.dataset.subLabel !== admSubState.cardapio; });
    itemPanels.forEach((p) => p.querySelectorAll(".item-row").forEach((r) => { r.classList.remove("adm-filter-hide"); }));
    return;
  }
  admSubTargets(admMenuView).forEach((t) => { t.hidden = !itemPanels.includes(t); });
  itemPanels.forEach((panel) => {
    let shown = 0;
    panel.querySelectorAll(".item-row").forEach((row) => {
      const name = normalizeSearch(row.querySelector(".item-name-input")?.value);
      let ok = !admMenuTerm || name.includes(admMenuTerm);
      if (admMenuFilter === "esgotados") ok = ok && row.classList.contains("is-unavailable");
      if (admMenuFilter === "destaques") ok = ok && Boolean(row.querySelector(".item-featured")?.checked);
      row.classList.toggle("adm-filter-hide", !ok);
      if (ok) shown += 1;
    });
    panel.hidden = shown === 0;
  });
}

document.getElementById("menu-search").addEventListener("input", (e) => { admMenuTerm = normalizeSearch(e.target.value); admApplyMenuFilter(); });
document.querySelectorAll("#menu-filter button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("#menu-filter button").forEach((x) => x.classList.toggle("active", x === b));
  admMenuFilter = b.dataset.filter;
  admApplyMenuFilter();
}));

/* ---------- alterações não salvas ---------- */

function admSetDirty(on) {
  admDirty = on;
  document.getElementById("adm-save-bar").hidden = !on;
  document.body.classList.toggle("has-unsaved", on);
}

const ADM_IGNORE = "input[type=search], .qa-name, .qa-price, #courier-password, #store-print-token, .item-featured";
["input", "change"].forEach((type) => document.querySelector(".adm-main").addEventListener(type, (event) => {
  const t = event.target;
  if (!t.closest('.adm-view[data-view="cardapio"], .adm-view[data-view="vitrine"], .adm-view[data-view="ajustes"]')) return;
  if (t.matches(ADM_IGNORE)) return;
  if (t.closest(".item-toolbar, #menu-filter, .access-page-block")) return;
  admSetDirty(true);
}));

const ADM_DIRTY_BUTTONS = ".add-item-btn[data-category], .add-promo-btn, #add-size-btn, #add-borda-btn, #add-section-btn, .qa-add, .add-slot-btn, .delete-slot-btn, .delete-promo-btn, .rename-section-btn, .readjust-image-btn, .item-details .delete-item-btn, .size-admin-card .delete-item-btn, .delete-section-btn";
document.addEventListener("click", (event) => {
  if (event.target.closest(ADM_DIRTY_BUTTONS)) setTimeout(() => admSetDirty(true), 0);
}, true);
document.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && event.target.matches(".qa-name, .qa-price") && event.target.closest(".item-quickadd").querySelector(".qa-name").value.trim()) {
    setTimeout(() => admSetDirty(true), 0);
  }
}, true);

window.onAdminSaved = () => admSetDirty(false);

document.getElementById("discard-btn").addEventListener("click", async () => {
  if (!window.confirm("Descartar as alterações que ainda não foram salvas?")) return;
  newItemIds.clear();
  await loadData();
  admSetDirty(false);
  showToast("Alterações descartadas");
});

window.addEventListener("beforeunload", (event) => {
  if (!admDirty) return;
  event.preventDefault();
  event.returnValue = "";
});

/* ---------- status da loja (cabeçalho e cartão "Loja agora") ---------- */

function admOpenByHours(hours) {
  const toMin = (t) => { const m = /^(\d{1,2}):(\d{2})/.exec(t || ""); return m ? Number(m[1]) * 60 + Number(m[2]) : null; };
  const o = toMin(hours?.open);
  const c = toMin(hours?.close);
  if (o === null || c === null) return null;
  const now = new Date();
  const n = now.getHours() * 60 + now.getMinutes();
  return o <= c ? n >= o && n < c : n >= o || n < c;
}

function admRenderStatus(force) {
  const hours = currentData?.store?.hours || {};
  const open = force === null || force === undefined ? admOpenByHours(hours) : force;
  const range = hours.open && hours.close ? `${hours.open} – ${hours.close}` : "";
  const title = open === null ? "Automático" : open ? "Aberta" : "Fechada";
  const detail = force === null || force === undefined
    ? `Automático pelo horário${range ? ` (${range})` : ""}`
    : force ? "Forçada aberta até você mudar" : "Forçada fechada · clientes não conseguem pedir";
  document.getElementById("adm-status-title").textContent = title;
  document.getElementById("adm-status-detail").textContent = detail;
  document.getElementById("adm-status-short").textContent = title;
  document.body.classList.toggle("store-closed", open === false);
}

const _admSetStatusButton = setStatusButton;
setStatusButton = function (forceStatus) {
  _admSetStatusButton(forceStatus);
  admRenderStatus(forceStatus);
};

/* ---------- Hoje: atenção, destaques e resumo da noite ---------- */

function admRenderMenuInfo() {
  if (!currentData) return;
  const soldOut = currentData.items.filter((i) => i.available === false);
  const badge = document.getElementById("adm-soldout-badge");
  badge.hidden = !soldOut.length;
  badge.textContent = String(soldOut.length);
  const box = document.getElementById("hoje-attention");
  box.innerHTML = soldOut.length
    ? `<button type="button" class="adm-alert" data-goto="cardapio" id="adm-goto-soldout"><strong>${soldOut.length}</strong><span>produto${soldOut.length === 1 ? "" : "s"} esgotado${soldOut.length === 1 ? "" : "s"}: ${escapeHTML(soldOut.slice(0, 3).map((i) => i.name).join(", "))}${soldOut.length > 3 ? "…" : ""}</span><em>Ver →</em></button>`
    : `<p class="field-hint">Tudo certo: nenhum produto esgotado.</p>`;
  document.getElementById("adm-goto-soldout")?.addEventListener("click", () => {
    document.querySelector('#menu-filter button[data-filter="esgotados"]').click();
  });
  const featured = currentData.items.filter((i) => i.featured);
  document.getElementById("featured-chips").innerHTML = featured.length
    ? featured.map((i) => `<span class="adm-chip-static">★ ${escapeHTML(i.name)}</span>`).join("")
    : `<span class="field-hint">Nenhum marcado: aparecem os 4 primeiros do cardápio.</span>`;
  admApplyMenuFilter();
}
window.onMenuChanged = admRenderMenuInfo;

const _admFillForm = fillForm;
fillForm = function (data) {
  _admFillForm(data);
  admRenderMenuInfo();
  admRenderStatus(data.store.force_status);
};

const _admRefreshItemLists = refreshItemLists;
refreshItemLists = function () {
  _admRefreshItemLists();
  admRenderMenuInfo();
};

// Usa o mesmo histórico que o admin.js já busca (sem consulta nova): só quando é a noite atual.
window.onPedidosLoaded = () => {
  if (pedidosPeriod !== "today" || pedidosNight) return;
  const wanted = ["Faturamento", "Pedidos entregues", "Pizzas vendidas", "Entregas do entregador", "Em andamento", "Mesa · Retirada · Entrega"];
  const tiles = pedidosResumoTiles(lastPedidosOrders, lastPedidosCourier).filter(([label]) => wanted.includes(label));
  document.getElementById("hoje-summary").innerHTML = tiles
    .map(([label, value]) => `<div class="adm-tile"><span>${escapeHTML(label)}</span><strong>${escapeHTML(value)}</strong></div>`).join("");
  const title = document.querySelector("#hoje-summary")?.closest(".panel")?.querySelector(".adm-card-title");
  if (title && lastPedidosNight) title.textContent = `Resumo da noite · ${nightName(lastPedidosNight.date)}`;
};

document.querySelector('[data-goto="relatorios"][data-sub="Pedidos"]')?.addEventListener("click", () => showCurrentNight());

/* ---------- sugestão de ingredientes (só preenche o que está vazio; nada é salvo sem "Salvar") ---------- */

const ADM_INGREDIENTS = {
  "marguerita": "Molho de tomate, mussarela, tomate, manjericão e orégano",
  "margherita": "Molho de tomate, mussarela, tomate, manjericão e orégano",
  "calabresa": "Molho de tomate, mussarela, calabresa fatiada, cebola e orégano",
  "mussarela": "Molho de tomate, mussarela, tomate e orégano",
  "atum": "Molho de tomate, mussarela, atum, cebola e orégano",
  "sardinha": "Molho de tomate, mussarela, sardinha, cebola e orégano",
  "banana com canela": "Mussarela, banana, açúcar e canela",
  "chocolate": "Chocolate ao leite e granulado",
  "4 queijos": "Molho de tomate, mussarela, provolone, parmesão, catupiry e orégano",
  "quatro queijos": "Molho de tomate, mussarela, provolone, parmesão, catupiry e orégano",
  "portuguesa": "Molho de tomate, mussarela, presunto, ovo, cebola, ervilha, azeitona e orégano",
  "mista": "Molho de tomate, mussarela, presunto e orégano",
  "doce de leite": "Doce de leite e coco ralado",
  "frango com catupiry": "Molho de tomate, frango desfiado, catupiry e orégano",
  "carne seca": "Molho de tomate, mussarela, carne seca desfiada, cebola e catupiry",
  "bacon com ovos": "Molho de tomate, mussarela, bacon, ovo e orégano",
};

document.getElementById("suggest-ingredients-btn")?.addEventListener("click", () => {
  let filled = 0;
  const missing = [];
  document.querySelectorAll("#pizzas-list .item-row").forEach((row) => {
    const box = row.querySelector(".item-description");
    if (!box || box.value.trim()) return;
    const name = normalizeSearch(row.querySelector(".item-name-input")?.value).replace(/^pizza\s+/, "");
    const suggestion = ADM_INGREDIENTS[name];
    if (!suggestion) { missing.push(row.querySelector(".item-name-input")?.value || ""); return; }
    box.value = suggestion;
    box.dispatchEvent(new Event("input", { bubbles: true }));
    row.classList.add("is-open");
    filled += 1;
  });
  showToast(filled
    ? `${filled} pizza(s) preenchidas. Confira, ajuste e toque em Salvar.${missing.length ? ` Sem sugestão: ${missing.join(", ")}.` : ""}`
    : missing.length ? `Sem sugestão para: ${missing.join(", ")}. Escreva à mão.` : "Todas as pizzas já têm ingredientes.");
});

/* ---------- começo ---------- */

admShowView((() => { try { return localStorage.getItem(ADM_VIEW_KEY) || "hoje"; } catch (_) { return "hoje"; } })());
