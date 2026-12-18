/* /funcionarios: cardápio com busca para pedir rápido (mesa/retirada).
 * Usa o carrinho do funcionário (cart.js) e as mesmas regras de preço de
 * produto.js; o servidor recalcula o preço de qualquer forma. */

const SM_CATS = { pizza: "Pizzas", salgado: "Salgados", bebida: "Bebidas" };
const SM_SIZE_KEY = "rey_staff_last_size";
let smData = null;
let smCat = "todos";
let smQuery = "";
let smSheet = null;
const smDrafts = {};   // escolhas não confirmadas: voltam ao reabrir a janela
const smDraftKey = (sh) => (sh.kind === "promo" ? `promo-${sh.promo.id}` : `item-${sh.item.id}`);
let smLoaded = false;

const smNorm = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const smSizes = () => (smData && Array.isArray(smData.pizza_sizes) ? smData.pizza_sizes : []);
const smBordas = () => (smData && smData.store && Array.isArray(smData.store.bordas) ? smData.store.bordas : []);
const smItems = () => (smData && Array.isArray(smData.items) ? smData.items : []);
const smById = (id) => smItems().find((i) => String(i.id) === String(id));
const smPromos = () => (smData && Array.isArray(smData.promotions) ? smData.promotions : []);
const smPromoById = (id) => smPromos().find((p) => String(p.id) === String(id));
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

const SM_QUICK_OBS = ["sem cebola", "sem azeitona", "sem tomate", "pouco queijo", "bem assada"];

function smObsHash(text) {
  let h = 0;
  for (const c of String(text)) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return h.toString(36);
}

/* Observação de uma pizza. target: "all" ou índice da metade/terço (só meio a meio). */
function smObsText(text, target, names) {
  const t = String(text || "").trim();
  if (!t) return "";
  if (target !== "all" && names && names[target] && new Set(names).size > 1) return `${t} (só ${names[target]})`;
  return t;
}

function smObsHTML(obs, target, names, attr) {
  let html = `<div class="sm-lbl">Observação</div>
    <input type="text" class="sm-obs" maxlength="80" placeholder="Ex.: sem cebola" value="${escapeHTML(obs)}" data-sx="obs" ${attr}>
    <div class="sm-opts sm-quick">${SM_QUICK_OBS.map((q) => `<button type="button" class="sm-op sm-q" data-sx="quick" data-v="${escapeHTML(q)}" ${attr}>${escapeHTML(q)}</button>`).join("")}</div>`;
  if (names && new Set(names).size > 1) {
    html += `<div class="sm-lbl">Vale para</div><div class="sm-opts">
      <button type="button" class="sm-op${target === "all" ? " is-on" : ""}" data-sx="otarget" data-v="all" ${attr}>Pizza toda</button>${names.map((n, i) =>
      `<button type="button" class="sm-op${String(target) === String(i) ? " is-on" : ""}" data-sx="otarget" data-v="${i}" ${attr}>${i + 1}ª: ${escapeHTML(n)}</button>`).join("")}</div>`;
  }
  return html;
}

/* Borda "meio escondida": uma linha discreta que abre a lista com os preços. */
function smBordaHTML(bordas, selId, open, attrs, selAct) {
  const sel = bordas.find((b) => String(b.id) === String(selId));
  const label = sel ? `Borda: ${escapeHTML(sel.name)} (+${formatPrice(sel.price)})` : "+ Borda (opcional)";
  let html = `<button type="button" class="sm-borda-toggle${sel ? " has-sel" : ""}" data-sx="${attrs.toggle}" ${attrs.extra}>${label}<span>${open ? "▴" : "▾"}</span></button>`;
  if (open) {
    html += `<div class="sm-opts sm-borda-list">
      <button type="button" class="sm-op${selId == null ? " is-on" : ""}" data-sx="${selAct}" data-v="" ${attrs.extra}>Sem borda</button>${bordas.map((b) =>
      `<button type="button" class="sm-op${String(selId) === String(b.id) ? " is-on" : ""}" data-sx="${selAct}" data-v="${escapeHTML(b.id)}" ${attrs.extra}>${escapeHTML(b.name)} <small>+${formatPrice(b.price)}</small></button>`).join("")}</div>`;
  }
  return html;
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
  if (smPromos().length) cats.push({ id: "promocoes", name: "Promoções" });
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
  const promos = (smCat === "todos" || smCat === "promocoes")
    ? smPromos().filter((p) => smNorm(p.name).includes(q)) : [];
  const rows = smCat === "promocoes" ? []
    : smItems().filter((i) => (smCat === "todos" || i.category === smCat) && smNorm(i.name).includes(q));
  smEl("sm-clear").hidden = !smQuery;
  if (!rows.length && !promos.length) {
    smEl("sm-list").innerHTML = `<div class="empty-items">${q ? `Nenhum item com "${escapeHTML(smQuery.trim())}"` : "Nenhum item neste cardápio."}</div>`;
    return;
  }
  const sizes = smSizes();
  const promoHTML = promos.map((p) => {
    const n = smPromoInCart(p.id);
    const sizesTxt = (p.slots || []).filter((sl) => sl.category === "pizza" && sl.size_name).map((sl) => sl.size_name).join(" + ");
    return `<div class="sm-item is-promo">
      <div class="sm-info"><b>${escapeHTML(p.name)}</b><span>${formatPrice(p.price)}${sizesTxt ? ` · ${escapeHTML(sizesTxt)}` : ""} · <em class="good">Promoção</em></span></div>
      <button type="button" class="sm-add" data-promo="${escapeHTML(p.id)}" aria-label="Escolher ${escapeHTML(p.name)}">+${n ? `<i>${n}</i>` : ""}</button>
    </div>`;
  }).join("");
  smEl("sm-list").innerHTML = promoHTML + rows.map((item) => {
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

function smPromoInCart(id) {
  return cartLoad()
    .filter((l) => l.type === "promotion" && String(l.id) === String(id))
    .reduce((sum, l) => sum + l.qty, 0);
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
  smSheet = smDrafts[`item-${item.id}`] || { item, sizeId, mode: "one", count: 2, ids: [], bordaId: null, qty: 1, obs: "", obsTarget: "all" };
  smSheet.item = item;
  smDrawSheet();
  smEl("sm-scrim").hidden = false;
  document.body.classList.add("sm-lock");
}

function smCloseSheet(discard) {
  if (smSheet && !discard) smDrafts[smDraftKey(smSheet)] = smSheet;
  smSheet = null;
  smEl("sm-scrim").hidden = true;
  document.body.classList.remove("sm-lock");
}

function smDrawSheet() {
  const s = smSheet;
  if (!s) return;
  if (s.kind === "promo") { smDrawPromo(); return; }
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
      html += `<div class="sm-parts">` + s.ids.map((id, i) => `<label class="sm-part"><span>${labels[i]}</span>
        <select data-sx="flavor" data-i="${i}">${flavors.map((f) =>
          `<option value="${escapeHTML(f.id)}"${Number(f.id) === Number(id) ? " selected" : ""}>${escapeHTML(f.name)}</option>`).join("")}</select></label>`).join("") + `</div>`;
    }
  }

  if (bordas.length) html += smBordaHTML(bordas, s.bordaId, s.bordaOpen, { toggle: "btoggle", extra: "" }, "borda");

  const splitNames = s.mode === "split" ? s.ids.map((id) => (smById(id) || s.item).name) : null;
  if (!splitNames && s.obsTarget !== "all") s.obsTarget = "all";
  html += smObsHTML(s.obs, s.obsTarget, splitNames, "");

  html += `<div class="sm-foot">
    <div class="sm-step"><button type="button" data-sx="qty" data-d="-1" aria-label="Menos">−</button><span>${s.qty}</span><button type="button" class="is-plus" data-sx="qty" data-d="1" aria-label="Mais">+</button></div>
    <button type="button" class="save-btn sm-confirm" data-sx="confirm">Adicionar · ${formatPrice(smSheetPrice() * s.qty)}</button>
  </div>`;
  box.classList.remove("is-promo");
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
  const obs = smObsText(s.obs, s.obsTarget, split ? s.ids.map((id) => (smById(id) || s.item).name) : null);
  if (obs) key += `-obs-${smObsHash(obs)}`;
  cartAdd({
    key, type: "item", id: s.item.id, name, qty: s.qty, obs,
    unit_price: smSheetPrice(),
    sel: { size_id: size ? size.id : null, split_ids: split ? s.ids.map(Number) : null, borda_id: s.bordaId == null ? null : s.bordaId },
    pizza_count: 1,
  });
  if (size) { try { sessionStorage.setItem(SM_SIZE_KEY, String(size.id)); } catch (_) { /* ok */ } }
  delete smDrafts[smDraftKey(s)];
  smCloseSheet(true);
  renderCart();
  showToast(`Adicionado: ${name}`);
}

/* ---------- janela da promoção (sabor, meio a meio e borda por pizza) ---------- */

function smPromoOptions(slot) {
  return smItems().filter((i) => i.category === slot.category && i.available !== false);
}

function smOpenPromo(id) {
  const promo = smPromoById(id);
  if (!promo) return;
  smSheet = smDrafts[`promo-${promo.id}`] || {
    kind: "promo", promo, qty: 1, tried: false,
    slots: (promo.slots || []).map(() => ({ mode: "one", ids: [null, null], bordaId: null, obs: "", obsTarget: "all" })),
  };
  smDrawSheet();
  smEl("sm-scrim").hidden = false;
  document.body.classList.add("sm-lock");
}

function smSlotSel(i) {
  const st = smSheet.slots[i];
  if (st.mode === "split") {
    return st.ids[0] != null && st.ids[1] != null ? { mode: "split", ids: [st.ids[0], st.ids[1]] } : null;
  }
  return st.ids[0] != null ? { mode: "one", ids: [st.ids[0]] } : null;
}

function smSlotBorda(i) {
  const id = smSheet.slots[i].bordaId;
  return id == null ? null : smBordas().find((b) => String(b.id) === String(id)) || null;
}

function smPromoPrice() {
  const s = smSheet;
  let total = Number(s.promo.price || 0);
  s.slots.forEach((st, i) => {
    const sel = smSlotSel(i);
    if (sel) sel.ids.forEach((id) => { total += Number(smById(id)?.promo_extra || 0); });
    const b = smSlotBorda(i);
    if (b) total += Number(b.price || 0);
  });
  return total;
}

function smPromoComplete() {
  return smSheet.slots.every((_, i) => smSlotSel(i) !== null);
}

function smPromoName() {
  const s = smSheet;
  const parts = (s.promo.slots || []).map((slot, i) => {
    const sel = smSlotSel(i);
    if (!sel) return "";
    const names = sel.ids.map((id) => smById(id)?.name || "").filter(Boolean);
    let chosen = names[0] || "";
    if (sel.mode === "split" && names.length === 2) chosen = names[0] === names[1] ? names[0] : `Meia ${names[0]} / Meia ${names[1]}`;
    if (!chosen) return "";
    const b = smSlotBorda(i);
    if (b) chosen += ` + Borda de ${b.name}`;
    const base = slot.label || `Escolha ${i + 1}`;
    return `${base}${slot.size_name ? ` (${slot.size_name})` : ""}: ${chosen}`;
  }).filter(Boolean);
  return `${s.promo.name} (${parts.join(" | ")})`;
}

function smDrawPromo() {
  const s = smSheet;
  const box = smEl("sm-sheet");
  const top = box.scrollTop;
  const bordas = smBordas();
  const extra = (it) => (Number(it.promo_extra || 0) > 0 ? ` (+${formatPrice(it.promo_extra)})` : "");
  const opts = (list, sel, placeholder) => `${placeholder ? `<option value="">${placeholder}</option>` : ""}${list.map((it) =>
    `<option value="${escapeHTML(it.id)}"${String(sel) === String(it.id) ? " selected" : ""}>${escapeHTML(it.name)}${extra(it)}</option>`).join("")}`;

  let html = `<div class="sm-sheet-head"><h4>${escapeHTML(s.promo.name)}</h4><button type="button" class="sm-x" data-sx="close" aria-label="Fechar">×</button></div>
    <p class="field-hint">Preço base ${formatPrice(s.promo.price)}. Sabores com adicional somam ao preço.</p>`;

  html += `<div class="sm-slots">`;
  (s.promo.slots || []).forEach((slot, i) => {
    const st = s.slots[i];
    const list = smPromoOptions(slot);
    const isPizza = slot.category === "pizza";
    const canSplit = isPizza && list.length >= 2;
    if (!canSplit) st.mode = "one";
    const missing = s.tried && !smSlotSel(i);
    html += `<div class="sm-slot${missing ? " is-missing" : ""}">
      <div class="sm-slot-title">${escapeHTML(slot.label || `Escolha ${i + 1}`)}${slot.size_name ? ` · ${escapeHTML(slot.size_name)}` : ""}</div>`;
    if (canSplit) {
      html += `<button type="button" class="sm-sw${st.mode === "split" ? " is-on" : ""}" data-sx="pmode" data-slot="${i}"><span>Meio a meio</span><i></i></button>`;
    }
    if (st.mode === "split") {
      html += [0, 1].map((k) => `<label class="sm-part"><span>${k === 0 ? "1ª metade" : "2ª metade"}</span>
        <select data-sx="pflavor" data-slot="${i}" data-k="${k}">${opts(list, st.ids[k], "Escolha o sabor")}</select></label>`).join("");
    } else {
      html += `<label class="sm-part"><span>Sabor</span>
        <select data-sx="pflavor" data-slot="${i}" data-k="0">${opts(list, st.ids[0], "Escolha o sabor")}</select></label>`;
    }
    if (isPizza && bordas.length) html += smBordaHTML(bordas, st.bordaId, st.bordaOpen, { toggle: "pbtoggle", extra: `data-slot="${i}"` }, "pborda");
    if (isPizza) {
      const pn = st.mode === "split" ? st.ids.map((id) => smById(id)?.name || "") : null;
      if (!pn || !pn.every(Boolean)) st.obsTarget = "all";
      html += smObsHTML(st.obs, st.obsTarget, pn && pn.every(Boolean) ? pn : null, `data-slot="${i}"`);
    }
    if (missing) html += `<p class="sm-err">Escolha o sabor desta pizza.</p>`;
    html += `</div>`;
  });
  html += `</div>`;

  html += `<div class="sm-foot">
    <div class="sm-step"><button type="button" data-sx="qty" data-d="-1" aria-label="Menos">−</button><span>${s.qty}</span><button type="button" class="is-plus" data-sx="qty" data-d="1" aria-label="Mais">+</button></div>
    <button type="button" class="save-btn sm-confirm" data-sx="confirm">Adicionar · ${formatPrice(smPromoPrice() * s.qty)}</button>
  </div>`;
  box.classList.add("is-promo");
  box.innerHTML = html;
  box.scrollTop = top;
}

function smConfirmPromo() {
  const s = smSheet;
  if (!smPromoComplete()) {
    s.tried = true;
    smDrawPromo();
    const first = smEl("sm-sheet").querySelector(".sm-slot.is-missing");
    if (first) first.scrollIntoView({ block: "center", behavior: "smooth" });
    return;
  }
  const choiceKey = s.slots.map((st, i) => {
    const sel = smSlotSel(i);
    return sel.ids.join("-") + (st.bordaId != null ? `b${st.bordaId}` : "");
  }).join("_");
  const name = smPromoName();
  const obsParts = s.slots.map((st, i) => {
    const sel = smSlotSel(i);
    const t = smObsText(st.obs, st.obsTarget, sel && sel.mode === "split" ? sel.ids.map((id) => smById(id)?.name || "") : null);
    return t ? `${(s.promo.slots[i].label || `Pizza ${i + 1}`)}: ${t}` : "";
  }).filter(Boolean);
  const obs = obsParts.join(" | ");
  cartAdd({
    key: `promo-${s.promo.id}-${choiceKey}${obs ? `-obs-${smObsHash(obs)}` : ""}`,
    type: "promotion",
    id: s.promo.id,
    name,
    obs,
    qty: s.qty,
    unit_price: smPromoPrice(),
    sel: { slots: s.slots.map((st, i) => ({ ids: smSlotSel(i).ids.map(Number), borda_id: st.bordaId == null ? null : st.bordaId })) },
    pizza_count: (s.promo.slots || []).filter((sl) => sl.category === "pizza").length,
  });
  delete smDrafts[smDraftKey(s)];
  smCloseSheet(true);
  renderCart();
  showToast(`Adicionado: ${s.promo.name}`);
}

function smSheetClick(event) {
  const el = event.target.closest("[data-sx]");
  if (!el || !smSheet) return;
  const s = smSheet;
  const act = el.dataset.sx;
  if (act === "close") { smCloseSheet(); return; }
  if (act === "confirm") { if (s.kind === "promo") smConfirmPromo(); else smConfirm(); return; }
  if (act === "quick" || act === "otarget") {
    const o = s.kind === "promo" ? s.slots[Number(el.dataset.slot)] : s;
    if (act === "quick") o.obs = o.obs ? `${o.obs}, ${el.dataset.v}` : el.dataset.v;
    else o.obsTarget = el.dataset.v === "all" ? "all" : Number(el.dataset.v);
    smDrawSheet();
    return;
  }
  if (act === "btoggle") { s.bordaOpen = !s.bordaOpen; smDrawSheet(); return; }
  if (act === "pbtoggle") { const st = s.slots[Number(el.dataset.slot)]; st.bordaOpen = !st.bordaOpen; smDrawSheet(); return; }
  if (act === "pmode") { const st = s.slots[Number(el.dataset.slot)]; st.mode = st.mode === "split" ? "one" : "split"; smDrawSheet(); return; }
  if (act === "pborda") { const st = s.slots[Number(el.dataset.slot)]; st.bordaId = el.dataset.v === "" ? null : el.dataset.v; st.bordaOpen = false; smDrawSheet(); return; }
  if (act === "size") { s.sizeId = el.dataset.v; s.ids = []; }
  else if (act === "mode") { s.mode = s.mode === "split" ? "one" : "split"; }
  else if (act === "count") { s.count = Number(el.dataset.v); }
  else if (act === "borda") { s.bordaId = el.dataset.v === "" ? null : el.dataset.v; s.bordaOpen = false; }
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
    const promo = e.target.closest("[data-promo]");
    if (promo) { smOpenPromo(promo.dataset.promo); return; }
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
  smEl("sm-sheet").addEventListener("input", (e) => {
    const t = e.target.closest('input[data-sx="obs"]');
    if (!t || !smSheet) return;
    const o = smSheet.kind === "promo" ? smSheet.slots[Number(t.dataset.slot)] : smSheet;
    o.obs = t.value;
  });
  smEl("sm-sheet").addEventListener("change", (e) => {
    const ps = e.target.closest('select[data-sx="pflavor"]');
    if (ps && smSheet && smSheet.kind === "promo") {
      smSheet.slots[Number(ps.dataset.slot)].ids[Number(ps.dataset.k)] = ps.value === "" ? null : Number(ps.value);
      smDrawSheet();
      return;
    }
    const sel = e.target.closest('select[data-sx="flavor"]');
    if (!sel || !smSheet) return;
    smSheet.ids[Number(sel.dataset.i)] = Number(sel.value);
    smDrawSheet();
  });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && smSheet) smCloseSheet(); });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && smLoaded && smEl("staff-panel").style.display !== "none") smLoad();
  });
}

window.staffMenuInit = function staffMenuInit() { smLoad(); };
window.staffMenuRefresh = function staffMenuRefresh() { if (smData) smRender(); };

smBind();
