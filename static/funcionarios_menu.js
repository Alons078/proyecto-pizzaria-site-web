/* /funcionarios: cardápio com busca para pedir rápido (mesa/retirada).
 * Usa o carrinho do funcionário (cart.js) e as mesmas regras de preço de
 * produto.js; o servidor recalcula o preço de qualquer forma. */

const SM_CATS = { pizza: "Pizzas", salgado: "Salgados", bebida: "Bebidas" };
const SM_SIZE_KEY = "rey_staff_last_size";
let smData = null;
let smCat = "todos";
let smQuery = "";
let smSheet = null;
let smLoaded = false;

const smNorm = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const smSizes = () => (smData && Array.isArray(smData.pizza_sizes) ? smData.pizza_sizes : []);
const smBordas = () => (smData && smData.store && Array.isArray(smData.store.bordas) ? smData.store.bordas : []);
const smItems = () => (smData && Array.isArray(smData.items) ? smData.items : []);
const smById = (id) => smItems().find((i) => String(i.id) === String(id));
const smEl = (id) => document.getElementById(id);

function smMaxFlavors(size) {
  if (!size) return 1;
  const name = String(size.name || "").toLowerCase();
  if (name.includes("broto") || name.includes("média") || name.includes("media")) return 2;
  if (name.includes("grande") || name.includes("família") || name.includes("familia")) return 3;
  return Number(size.cm) > 32 ? 3 : 2;
}

function smPizzaPrice(pizza, size) {
  if (!size) return Number(pizza?.price || 0);
  const own = Number(pizza?.price || 0);
  if (!own) return Number(size.price || 0);
  const base = smSizes()[0];
  return own + Number(size.price || 0) - Number(base?.price || 0);
}

function smInCart(id) {
  return cartLoad()
    .filter((l) => l.type === "item" && String(l.id) === String(id))
    .reduce((sum, l) => sum + l.qty, 0);
}

/* ---------- carregar cardápio ---------- */

async function smLoad() {
  const list = smEl("sm-list");
  try {
    const res = await fetch("/api/data", { cache: "no-store" });
    if (!res.ok) throw new Error(String(res.status));
    smData = await res.json();
    smLoaded = true;
    smRender();
  } catch (error) {
    console.error(error);
    if (!smData) {
      list.innerHTML = `<div class="empty-items">Não foi possível carregar o cardápio. <button type="button" class="add-item-btn" data-retry="1">Tentar de novo</button></div>`;
    }
  }
}

/* ---------- lista ---------- */

function smCategories() {
  const items = smItems();
  const cats = [{ id: "todos", name: "Todos" }];
  Object.keys(SM_CATS).forEach((id) => {
    if (items.some((i) => i.category === id)) cats.push({ id, name: SM_CATS[id] });
  });
  ((smData && smData.sections) || []).forEach((s) => {
    if (!SM_CATS[s.category] && items.some((i) => i.category === s.category)) cats.push({ id: s.category, name: s.name });
  });
  return cats;
}

function smRender() {
  if (!smData) return;
  const cats = smCategories();
  if (!cats.some((c) => c.id === smCat)) smCat = "todos";
  smEl("sm-chips").innerHTML = cats
    .map((c) => `<button type="button" class="sm-chip${c.id === smCat ? " is-on" : ""}" data-cat="${escapeHTML(c.id)}">${escapeHTML(c.name)}</button>`)
    .join("");

  const q = smNorm(smQuery.trim());
  const rows = smItems().filter((i) => (smCat === "todos" || i.category === smCat) && smNorm(i.name).includes(q));
  smEl("sm-clear").hidden = !smQuery;
  if (!rows.length) {
    smEl("sm-list").innerHTML = `<div class="empty-items">${q ? `Nenhum item com "${escapeHTML(smQuery.trim())}"` : "Nenhum item neste cardápio."}</div>`;
    return;
  }
  const sizes = smSizes();
  smEl("sm-list").innerHTML = rows.map((item) => {
    const off = item.available === false;
    const isPizza = item.category === "pizza";
    const n = smInCart(item.id);
    let price;
    if (isPizza && sizes.length) {
      const min = Math.min(...sizes.map((s) => smPizzaPrice(item, s)));
      price = sizes.length > 1 ? `a partir de ${formatPrice(min)}` : formatPrice(min);
    } else {
      price = formatPrice(item.price);
    }
    let control;
    if (off) {
      control = `<span class="sm-off">Esgotado</span>`;
    } else if (isPizza) {
      control = `<button type="button" class="sm-add" data-open="${escapeHTML(item.id)}" aria-label="Opções de ${escapeHTML(item.name)}">+${n ? `<i>${n}</i>` : ""}</button>`;
    } else if (n) {
      const key = `item-${item.id}`;
      control = `<div class="sm-step"><button type="button" data-step="${escapeHTML(key)}" data-d="-1" aria-label="Menos">−</button><span>${n}</span><button type="button" class="is-plus" data-step="${escapeHTML(key)}" data-d="1" aria-label="Mais">+</button></div>`;
    } else {
      control = `<button type="button" class="sm-add" data-add="${escapeHTML(item.id)}" aria-label="Adicionar ${escapeHTML(item.name)}">+</button>`;
    }
    return `<div class="sm-item${off ? " is-off" : ""}">
      <div class="sm-info"><b>${escapeHTML(item.name)}</b><span>${price} · <em class="${off ? "bad" : "good"}">${off ? "Indisponível" : "Disponível"}</em></span></div>
      ${control}
    </div>`;
  }).join("");
}

function smAddSimple(id) {
  const item = smById(id);
  if (!item || item.available === false) return;
  cartAdd({
    key: `item-${item.id}`, type: "item", id: item.id, name: item.name, qty: 1,
    unit_price: Number(item.price || 0),
    sel: { size_id: null, split_ids: null, borda_id: null }, pizza_count: 0,
  });
  renderCart();
  showToast(`Adicionado: ${item.name}`);
}

/* ---------- janela da pizza (tamanho, meio a meio, borda) ---------- */

function smFlavors(item) {
  return smItems().filter((i) => i.category === "pizza" && (i.available !== false || String(i.id) === String(item.id)));
}

function smSheetSize() {
  return smSizes().find((s) => String(s.id) === String(smSheet.sizeId)) || null;
}

function smSheetBorda() {
  if (smSheet.bordaId == null) return null;
  return smBordas().find((b) => String(b.id) === String(smSheet.bordaId)) || null;
}

function smSheetCanSplit() {
  const size = smSheetSize();
  return smFlavors(smSheet.item).length >= 2 && !!size && Math.min(smMaxFlavors(size), smFlavors(smSheet.item).length) >= 2;
}

function smSheetMaxParts() {
  return Math.min(smMaxFlavors(smSheetSize()), smFlavors(smSheet.item).length);
}

function smEnsureIds() {
  const s = smSheet;
  const maxParts = smSheetMaxParts();
  if (s.count > maxParts) s.count = Math.max(2, maxParts);
  if (s.count < 2) s.count = 2;
  const valid = smFlavors(s.item).map((f) => Number(f.id));
  const next = [];
  for (let i = 0; i < s.count; i++) {
    let id = s.ids[i] != null ? Number(s.ids[i]) : null;
    if (id == null || !valid.includes(id)) {
      if (i === 0) id = Number(s.item.id);
      else {
        const other = valid.find((v) => !next.includes(v));
        id = other != null ? other : valid[0];
      }
    }
    next.push(id);
  }
  s.ids = next;
}

function smSheetPrice() {
  const s = smSheet;
  const size = smSheetSize();
  let price;
  if (smSizes().length && s.mode === "split" && smSheetCanSplit()) {
    price = Math.max(...s.ids.map((id) => smPizzaPrice(smById(id) || s.item, size)));
  } else {
    price = smPizzaPrice(s.item, size);
  }
  const borda = smSheetBorda();
  return price + (borda ? Number(borda.price || 0) : 0);
}

function smSheetName() {
  const s = smSheet;
  const size = smSheetSize();
  const sizePart = size ? ` (${size.name} ${size.cm}cm)` : "";
  const borda = smSheetBorda();
  const bordaPart = borda ? ` + Borda de ${borda.name}` : "";
  if (s.mode === "split" && smSheetCanSplit()) {
    const names = s.ids.map((id) => (smById(id) || s.item).name);
    const unique = [...new Set(names)];
    if (unique.length === 1) return `${unique[0]}${sizePart}${bordaPart}`;
    if (names.length === 2) return `Meia ${names[0]} / Meia ${names[1]}${sizePart}${bordaPart}`;
    return `${names.map((n) => `1/3 ${n}`).join(" + ")}${sizePart}${bordaPart}`;
  }
  return `${s.item.name}${sizePart}${bordaPart}`;
}

function smOpenSheet(id) {
  const item = smById(id);
  if (!item || item.available === false) return;
  const sizes = smSizes();
  let sizeId = null;
  if (sizes.length) {
    let last = null;
    try { last = sessionStorage.getItem(SM_SIZE_KEY); } catch (_) { /* ok */ }
    const found = sizes.find((s) => String(s.id) === String(last));
    sizeId = (found || sizes[0]).id;
  }
  smSheet = { item, sizeId, mode: "one", count: 2, ids: [], bordaId: null, qty: 1 };
  smDrawSheet();
  smEl("sm-scrim").hidden = false;
  document.body.classList.add("sm-lock");
}

function smCloseSheet() {
  smSheet = null;
  smEl("sm-scrim").hidden = true;
  document.body.classList.remove("sm-lock");
}

function smDrawSheet() {
  const s = smSheet;
  if (!s) return;
  const box = smEl("sm-sheet");
  const top = box.scrollTop;
  const sizes = smSizes();
  const bordas = smBordas();
  const canSplit = smSheetCanSplit();
  if (!canSplit) s.mode = "one";
  if (s.mode === "split") smEnsureIds();

  let html = `<div class="sm-sheet-head"><h4>${escapeHTML(s.item.name)}</h4><button type="button" class="sm-x" data-sx="close" aria-label="Fechar">×</button></div>`;

  if (sizes.length) {
    html += `<div class="sm-lbl">Tamanho</div><div class="sm-opts">${sizes.map((z) =>
      `<button type="button" class="sm-op${String(z.id) === String(s.sizeId) ? " is-on" : ""}" data-sx="size" data-v="${escapeHTML(z.id)}">${escapeHTML(z.name)} <small>${escapeHTML(String(z.cm))}cm · ${formatPrice(smPizzaPrice(s.item, z))}</small></button>`).join("")}</div>`;
  }

  if (canSplit) {
    const maxParts = smSheetMaxParts();
    html += `<div class="sm-lbl">Sabores</div>
      <button type="button" class="sm-sw${s.mode === "split" ? " is-on" : ""}" data-sx="mode"><span>Meio a meio</span><i></i></button>`;
    if (s.mode === "split") {
      if (maxParts >= 3) {
        html += `<div class="sm-opts sm-count">${[2, 3].map((n) =>
          `<button type="button" class="sm-op${s.count === n ? " is-on" : ""}" data-sx="count" data-v="${n}">${n} sabores</button>`).join("")}</div>`;
      }
      const labels = s.count === 3 ? ["1º terço", "2º terço", "3º terço"] : ["1ª metade", "2ª metade"];
      const flavors = smFlavors(s.item);
      html += s.ids.map((id, i) => `<label class="sm-part"><span>${labels[i]}</span>
        <select data-sx="flavor" data-i="${i}">${flavors.map((f) =>
          `<option value="${escapeHTML(f.id)}"${Number(f.id) === Number(id) ? " selected" : ""}>${escapeHTML(f.name)}</option>`).join("")}</select></label>`).join("");
    }
  }

  if (bordas.length) {
    html += `<div class="sm-lbl">Borda</div><div class="sm-opts">
      <button type="button" class="sm-op${s.bordaId == null ? " is-on" : ""}" data-sx="borda" data-v="">Sem borda</button>${bordas.map((b) =>
      `<button type="button" class="sm-op${String(s.bordaId) === String(b.id) ? " is-on" : ""}" data-sx="borda" data-v="${escapeHTML(b.id)}">${escapeHTML(b.name)} <small>+${formatPrice(b.price)}</small></button>`).join("")}</div>`;
  }

  html += `<div class="sm-foot">
    <div class="sm-step"><button type="button" data-sx="qty" data-d="-1" aria-label="Menos">−</button><span>${s.qty}</span><button type="button" class="is-plus" data-sx="qty" data-d="1" aria-label="Mais">+</button></div>
    <button type="button" class="save-btn sm-confirm" data-sx="confirm">Adicionar · ${formatPrice(smSheetPrice() * s.qty)}</button>
  </div>`;
  box.innerHTML = html;
  box.scrollTop = top;
}

function smConfirm() {
  const s = smSheet;
  if (!s) return;
  const size = smSheetSize();
  const split = s.mode === "split" && smSheetCanSplit();
  let key = size ? `item-${s.item.id}-tam-${size.id}` : `item-${s.item.id}`;
  if (split) key += `-div-${[...s.ids].map(Number).sort((a, b) => a - b).join("-")}`;
  if (s.bordaId != null) key += `-borda-${s.bordaId}`;
  const name = smSheetName();
  cartAdd({
    key, type: "item", id: s.item.id, name, qty: s.qty,
    unit_price: smSheetPrice(),
    sel: { size_id: size ? size.id : null, split_ids: split ? s.ids.map(Number) : null, borda_id: s.bordaId == null ? null : s.bordaId },
    pizza_count: 1,
  });
  if (size) { try { sessionStorage.setItem(SM_SIZE_KEY, String(size.id)); } catch (_) { /* ok */ } }
  smCloseSheet();
  renderCart();
  showToast(`Adicionado: ${name}`);
}

function smSheetClick(event) {
  const el = event.target.closest("[data-sx]");
  if (!el || !smSheet) return;
  const s = smSheet;
  const act = el.dataset.sx;
  if (act === "close") { smCloseSheet(); return; }
  if (act === "confirm") { smConfirm(); return; }
  if (act === "size") { s.sizeId = el.dataset.v; s.ids = []; }
  else if (act === "mode") { s.mode = s.mode === "split" ? "one" : "split"; }
  else if (act === "count") { s.count = Number(el.dataset.v); }
  else if (act === "borda") { s.bordaId = el.dataset.v === "" ? null : el.dataset.v; }
  else if (act === "qty") { s.qty = Math.max(1, s.qty + Number(el.dataset.d)); }
  else return;
  smDrawSheet();
}

/* ---------- eventos ---------- */

function smBind() {
  smEl("sm-q").addEventListener("input", (e) => { smQuery = e.target.value; smRender(); });
  smEl("sm-clear").addEventListener("click", () => { smQuery = ""; smEl("sm-q").value = ""; smRender(); smEl("sm-q").focus(); });
  smEl("sm-chips").addEventListener("click", (e) => {
    const b = e.target.closest("[data-cat]");
    if (b) { smCat = b.dataset.cat; smRender(); }
  });
  smEl("sm-list").addEventListener("click", (e) => {
    const retry = e.target.closest("[data-retry]");
    if (retry) { smLoad(); return; }
    const open = e.target.closest("[data-open]");
    if (open) { smOpenSheet(open.dataset.open); return; }
    const add = e.target.closest("[data-add]");
    if (add) { smAddSimple(add.dataset.add); return; }
    const step = e.target.closest("[data-step]");
    if (step) {
      const line = cartLoad().find((l) => l.key === step.dataset.step);
      if (line) cartSetQty(line.key, line.qty + Number(step.dataset.d));
      renderCart();
    }
  });
  smEl("sm-sheet").addEventListener("click", smSheetClick);
  smEl("sm-sheet").addEventListener("change", (e) => {
    const sel = e.target.closest('select[data-sx="flavor"]');
    if (!sel || !smSheet) return;
    smSheet.ids[Number(sel.dataset.i)] = Number(sel.value);
    smDrawSheet();
  });
  smEl("sm-scrim").addEventListener("click", (e) => { if (e.target === smEl("sm-scrim")) smCloseSheet(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && smSheet) smCloseSheet(); });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && smLoaded && smEl("staff-panel").style.display !== "none") smLoad();
  });
}

window.staffMenuInit = function staffMenuInit() { smLoad(); };
window.staffMenuRefresh = function staffMenuRefresh() { if (smData) smRender(); };

smBind();
