/*
 * Carrinho do cliente, guardado no localStorage do navegador.
 * Assim, ao navegar entre a página principal e a página de um produto,
 * o carrinho continua com o que já foi escolhido antes.
 *
 * Cada item do carrinho é um objeto:
 *   { key, type: "item"|"promotion", id, name, qty, unit_price, note }
 * "key" identifica a linha do carrinho (id + type), pra poder somar
 * quantidades quando o mesmo produto é adicionado de novo.
 */

/* Modo funcionário: /funcionarios liga esta marca (só nesta aba) para o
 * funcionário montar pedidos de mesa/retirada com o mesmo cardápio do
 * cliente, num carrinho separado. */
const CART_STAFF_FLAG = "rey_staff_mode";
function cartIsStaffMode() {
  if (location.pathname === "/funcionarios") return true;
  try { return sessionStorage.getItem(CART_STAFF_FLAG) === "1"; } catch (_) { return false; }
}

const CART_STORAGE_KEY = cartIsStaffMode() ? "rey_pizzaria_cart_staff_v1" : "rey_pizzaria_cart_v1";

const CART_MAX_AGE_MS = 60 * 60 * 1000;   // item fica no máximo 1 hora no carrinho
let cartExpiredNames = [];                 // removidos por tempo (aviso na página do carrinho)

function cartLoad() {
  try {
    const raw = localStorage.getItem(CART_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    // Remove o que está há mais de 1 hora (linha antiga sem data ganha a de agora).
    const now = Date.now();
    let dirty = false;
    const fresh = parsed.filter((line) => {
      if (!line || typeof line !== "object") { dirty = true; return false; }
      if (!line.added_at) { line.added_at = now; dirty = true; }
      if (now - line.added_at > CART_MAX_AGE_MS) {
        cartExpiredNames.push(line.name);
        dirty = true;
        return false;
      }
      return true;
    });
    if (dirty) localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(fresh));
    return fresh;
  } catch (error) {
    console.error(error);
    return [];
  }
}

/* Itens repetidos: mesmo produto/promoção com 2+ unidades (na mesma linha ou
 * em linhas diferentes, ex.: outra borda). Devolve [{ name, qty, keys }]. */
function cartFindDuplicates(cart) {
  const groups = new Map();
  cart.forEach((line) => {
    const id = `${line.type}:${line.id}`;
    const g = groups.get(id) || { name: line.name, qty: 0, keys: [] };
    g.qty += line.qty;
    g.keys.push(line.key);
    groups.set(id, g);
  });
  return [...groups.values()].filter((g) => g.qty >= 2);
}

function cartSave(cart) {
  localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(cart));
  cartUpdateBadge();
}

function cartAdd(entry) {
  const cart = cartLoad();
  const existing = cart.find((line) => line.key === entry.key);
  if (existing) {
    existing.qty += entry.qty;
    existing.added_at = Date.now();
    // Refresca com os dados da escolha mais recente (se o admin mudou o preço
    // desde que a linha entrou no carrinho, não ficamos com o valor velho).
    existing.unit_price = entry.unit_price;
    existing.name = entry.name;
    if (entry.sel) existing.sel = entry.sel;
    if (entry.pizza_count !== undefined) existing.pizza_count = entry.pizza_count;
  } else {
    cart.push({ ...entry, added_at: Date.now() });
  }
  cartSave(cart);
  return cart;
}

function cartSetQty(key, qty) {
  let cart = cartLoad();
  if (qty <= 0) {
    cart = cart.filter((line) => line.key !== key);
  } else {
    const line = cart.find((l) => l.key === key);
    if (line) line.qty = qty;
  }
  cartSave(cart);
  return cart;
}

function cartRemove(key) {
  const cart = cartLoad().filter((line) => line.key !== key);
  cartSave(cart);
  return cart;
}

function cartClear() {
  cartSave([]);
}

/* Confere o carrinho com o cardápio atual do servidor. Atualiza os preços que
 * mudaram e remove o que não existe mais. Devolve { changed: [nomes],
 * removed: [nomes] }. Se o servidor não responder, não mexe em nada. */
async function cartSyncPrices() {
  const cart = cartLoad();
  if (!cart.some((line) => line && line.sel)) return { changed: [], removed: [] };
  try {
    const res = await fetch("/api/carrinho/conferir", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: cart.map((l) => ({ key: l.key, type: l.type, id: l.id, sel: l.sel })) }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok || !Array.isArray(data.lines)) return { changed: [], removed: [] };
    const byKey = new Map(data.lines.map((l) => [l.key, l]));
    const changed = [];
    const removed = [];
    const next = [];
    for (const line of cart) {
      const info = byKey.get(line.key);
      if (info && info.status === "invalid") {
        removed.push(line.name);
        continue;
      }
      let updated = line;
      if (info && info.status === "ok" && Math.abs(Number(info.unit_price) - Number(line.unit_price)) > 0.005) {
        changed.push(line.name);
        updated = { ...line, unit_price: Number(info.unit_price) };
      }
      next.push(updated);
    }
    if (changed.length || removed.length) cartSave(next);
    return { changed, removed };
  } catch (error) {
    console.error(error);
    return { changed: [], removed: [] };
  }
}

function cartTotal(cart) {
  return cart.reduce((sum, line) => sum + line.unit_price * line.qty, 0);
}

function cartCount(cart) {
  return cart.reduce((sum, line) => sum + line.qty, 0);
}

function cartFormatPrice(value) {
  return `R$ ${Number(value || 0).toFixed(2).replace(".", ",")}`;
}

/*
 * Monta a mensagem de WhatsApp de um pedido, dado o conteúdo do carrinho
 * (lista de linhas { name, qty, unit_price }), o total já calculado, e os
 * dados do checkout ({ name, delivery, address, payment, notes,
 * trocoPaidWith, trocoAmount }). Usada tanto pela página do carrinho quanto
 * pelo botão "Pagar agora" na página do produto, pra não duplicar o texto
 * do pedido em dois lugares.
 */
function cartOrderMessage(cart, total, checkout) {
  const lines = cart.map((line) =>
    `• ${line.qty}x ${line.name} — ${cartFormatPrice(line.unit_price * line.qty)}`
  );

  let message = `Olá! Gostaria de fazer o seguinte pedido:\n\n`;
  message += lines.join("\n");
  message += "\n\n";
  // checkout.deliveryFeeText: "R$ 5,00" (calculada) ou "a combinar" (não deu
  // para calcular). Ausente na retirada. `total` já vem COM a taxa somada.
  if (checkout.deliveryFeeText) {
    message += `Taxa de entrega: ${checkout.deliveryFeeText}\n`;
  }
  message += `*Total: ${cartFormatPrice(total)}*`;
  if (checkout.deliveryFeeText === "a combinar") message += " (+ taxa de entrega)";
  message += "\n\n";
  message += `Nome: ${checkout.name}\n`;
  if (checkout.phone) message += `Telefone: ${checkout.phone}\n`;
  message += `Entrega: ${checkout.delivery}\n`;
  if (checkout.delivery === "Entrega (delivery)" && checkout.address) {
    message += `Endereço: ${checkout.address}\n`;
  }
  message += `Pagamento: ${checkout.payment}\n`;
  if (checkout.trocoPaidWith !== null && checkout.trocoPaidWith !== undefined) {
    message += `Troco para: ${cartFormatPrice(checkout.trocoPaidWith)} (troco de ${cartFormatPrice(checkout.trocoAmount)})\n`;
  }
  if (checkout.notes) message += `Observações: ${checkout.notes}\n`;
  return message;
}

/* Manda o pedido para o servidor (para o agente de impressão térmica
 * pegar), mas sem travar o cliente: mesmo que isso falhe (sem internet no
 * momento, servidor fora do ar), o pedido continua indo pelo WhatsApp
 * normalmente — só não vai sair impresso sozinho. */
/* Cópia leve (WebP) de uma foto enviada pelo admin; outros endereços ficam
 * iguais. O servidor gera a cópia (fotos.py) e, se falhar, usa a original. */
function fotoLeve(url, width) {
  const match = /^\/static\/uploads\/([^/?#]+\.(?:png|jpe?g|webp))$/i.exec(url || "");
  return match ? `/foto/${width}/${match[1]}.webp` : url;
}

/* Confere os dados de contato antes de enviar. Mesmas regras do servidor
 * (_contact_error em app.py). Devolve null ou { field, message }. */
function cartContactError({ name, phone, delivery, address }) {
  const letters = (name.match(/\p{L}/gu) || []).length;
  if (letters < 2 || /https?:|www\./i.test(name)) {
    return { field: "name", message: "Digite seu nome para confirmar o pedido." };
  }
  let digits = phone.replace(/\D/g, "");
  if (digits.length > 11 && digits.startsWith("55")) digits = digits.slice(2);
  if (digits.length < 8 || digits.length > 11 || /^(\d)\1+$/.test(digits)) {
    return { field: "phone", message: "Confira seu telefone: digite o DDD e o número, por exemplo (21) 99999-9999." };
  }
  if (delivery === "Entrega (delivery)" && address.length < 5) {
    return { field: "address", message: "Escolha o bairro e digite a rua e o número da entrega." };
  }
  return null;
}

function cartRegisterOrder(cart, checkout) {
  cartFlag(DRINKS_OFF_KEY, false);   // pedido novo: a sugestão de bebidas volta a aparecer
  const payload = {
    // type/id/sel: a escolha detalhada (tamanho, sabores, borda...). O servidor
    // usa isso para RECALCULAR o preço pelo cardápio dele; o unit_price que o
    // navegador manda é só informativo e nunca é confiável.
    items: cart.map((line) => ({ name: line.name, qty: line.qty, unit_price: line.unit_price, pizza_count: line.pizza_count || 0, type: line.type, id: line.id, sel: line.sel })),
    customer_name: checkout.name,
    customer_phone: checkout.phone,
    delivery_type: checkout.delivery,
    address: checkout.address,
    payment_method: checkout.payment,
    notes: checkout.notes,
    troco_paid_with: checkout.trocoPaidWith,
    website: checkout.website || "",   // campo escondido contra robôs
  };
  // Devolve uma Promise com o código de acompanhamento (ou null se falhar;
  // nesse caso o motivo fica em cartRegisterError, para cartGoToTracking avisar).
  cartRegisterError = "";
  return fetch("/api/pedidos", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
    .then((res) => res.json().catch(() => null).then((result) => ({ res, result })))
    .then(({ res, result }) => {
      if (result && result.ok && result.track_token) {
        cartRememberOrder(result.track_token);
        return result.track_token;
      }
      cartRegisterError = (result && result.error) || `O servidor não respondeu direito (erro ${res.status}).`;
      return null;
    })
    .catch((error) => {
      console.error("Não foi possível registrar o pedido para impressão:", error);
      cartRegisterError = "Sem conexão com o servidor.";
      return null;
    });
}

/* Motivo da última falha ao registrar o pedido ("" se deu certo). */
let cartRegisterError = "";

/* O pedido já foi pelo WhatsApp, mas não ficou registrado (sem acompanhamento
 * nem impressão automática): avisa o cliente, sem bloquear nada. */
function cartShowRegisterAlert(reason) {
  document.querySelectorAll(".order-success-overlay").forEach((el) => el.remove());
  if (document.getElementById("order-register-alert")) return;
  const box = document.createElement("div");
  box.id = "order-register-alert";
  box.className = "order-register-alert";
  box.setAttribute("role", "alert");
  const text = document.createElement("p");
  text.textContent = "Seu pedido foi enviado pelo WhatsApp, mas não ficou registrado no acompanhamento online. "
    + (reason ? reason + " " : "")
    + "Confirme o pedido com a pizzaria pelo WhatsApp.";
  const close = document.createElement("button");
  close.type = "button";
  close.className = "item-toggle-all";
  close.textContent = "Entendi";
  close.addEventListener("click", () => box.remove());
  box.append(text, close);
  document.body.appendChild(box);
}

/* ---------- acompanhamento do pedido (confirmado → pronto → em rota) ----------
 * O servidor devolve um código secreto do pedido. Guardamos ele no navegador
 * por algumas horas para mostrar o botão "Acompanhar meu pedido" nas páginas
 * do site, e levamos o cliente para /pedido/<código> logo depois de pedir. */
const CART_ORDERS_KEY = "rey_pizzaria_orders_v2";
const CART_ORDERS_TTL_MS = 9 * 60 * 60 * 1000;    // "Meus pedidos" lembra 9 horas
const CART_PILL_TTL_MS = 6 * 60 * 60 * 1000;      // o botão flutuante aparece por 6h

// Códigos dos pedidos feitos neste aparelho (mais novo primeiro).
function cartOrderTokens() {
  try {
    const saved = JSON.parse(localStorage.getItem(CART_ORDERS_KEY) || "[]");
    if (!Array.isArray(saved)) return [];
    return saved.filter((o) => o && o.token && Date.now() - o.at <= CART_ORDERS_TTL_MS);
  } catch (_) {
    return [];
  }
}

function cartRememberOrder(token) {
  try {
    const list = [{ token, at: Date.now() }, ...cartOrderTokens().filter((o) => o.token !== token)].slice(0, 15);
    localStorage.setItem(CART_ORDERS_KEY, JSON.stringify(list));
  } catch (_) { /* sem localStorage: só não mostra o atalho */ }
}

function cartLastOrder() {
  const last = cartOrderTokens()[0];
  return last && Date.now() - last.at <= CART_PILL_TTL_MS ? last : null;
}

function cartGoToTracking(orderPromise) {
  /* Espera pelo menos esse tempo antes de trocar a página. Se navegarmos
   * cedo demais (ex.: quando o servidor responde rápido), a troca de página
   * pode interromper no meio do caminho a transição do navegador para o
   * WhatsApp — e o app abre vazio, sem a mensagem do pedido. Esperando um
   * pouco garante que a troca para o WhatsApp já terminou antes de mexer
   * nesta aba. */
  const MIN_DELAY_MS = 1200;
  const minDelay = new Promise((resolve) => setTimeout(resolve, MIN_DELAY_MS));

  Promise.all([Promise.resolve(orderPromise), minDelay]).then(([token]) => {
    if (token) window.location.href = `/pedido/${token}`;
    else cartShowRegisterAlert(cartRegisterError);
  });
}

function cartShowTrackingPill() {
  if (cartIsStaffMode()) return;
  const order = cartLastOrder();
  if (!order || !document.body || document.getElementById("track-pill")) return;
  const link = document.createElement("a");
  link.id = "track-pill";
  link.className = "track-pill";
  link.href = "/meus-pedidos";
  link.textContent = "📦 Meus pedidos";
  document.body.appendChild(link);
}
cartShowTrackingPill();

/*
 * ---------- taxa de entrega por distância ----------
 * Usado pelas três telas de checkout (carrinho, produto, promoção).
 * Pergunta ao servidor (POST /api/calcular-tarifa) a taxa do endereço.
 * Resposta na hora: é só conferir se o texto cita uma zona conhecida.
 */
const CART_DELIVERY_VALUE = "Entrega (delivery)";

async function cartFetchDeliveryQuote(address) {
  try {
    const res = await fetch("/api/calcular-tarifa", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ address }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok) {
      // distance_km vem null quando a taxa é fixa por bairro (sem geocodificação).
      const hasDistance = data.distance_km !== null && data.distance_km !== undefined;
      return { status: "ok", address, fee: Number(data.fee), distance_km: hasDistance ? Number(data.distance_km) : null };
    }
    return {
      status: "manual",
      address,
      message: data.error || "Não foi possível calcular a taxa agora.",
    };
  } catch (error) {
    console.error(error);
    return {
      status: "manual",
      address,
      message: "Não foi possível calcular a taxa agora.",
    };
  }
}

/*
 * Liga o cálculo de taxa a um checkout.
 *   deliverySelect / addressInput: os campos já existentes da tela
 *   mount:    elemento vazio onde o botão e o resultado serão desenhados
 *   onChange: chamado quando a taxa muda (para a tela refazer o total)
 * Devolve { calculate, isResolved, feeAmount, feeText }.
 *
 * "manual" (endereço não achado, fora da área, sem internet...) NÃO bloqueia
 * o pedido: a taxa vai como "a combinar" e a pizzaria confirma pelo WhatsApp.
 */
function cartAttachDeliveryFee({ deliverySelect, addressInput, mount, onChange }) {
  let quote = null;
  let busy = false;

  mount.innerHTML = `
    <button type="button" class="fee-btn">📍 Calcular taxa de entrega</button>
    <p class="fee-result" aria-live="polite"></p>
  `;
  const button = mount.querySelector(".fee-btn");
  const resultEl = mount.querySelector(".fee-result");

  const isDelivery = () => deliverySelect.value === CART_DELIVERY_VALUE;
  const currentAddress = () => addressInput.value.trim();

  function render() {
    mount.style.display = isDelivery() ? "block" : "none";
    resultEl.classList.remove("fee-warning");
    if (busy) {
      resultEl.textContent = "Calculando a taxa… pode levar alguns segundos.";
    } else if (!quote) {
      resultEl.textContent = "";
    } else if (quote.status === "ok") {
      const distanceText = quote.distance_km === null ? "" : ` (≈ ${quote.distance_km.toFixed(1).replace(".", ",")} km)`;
      resultEl.textContent = `Taxa de entrega: ${cartFormatPrice(quote.fee)}${distanceText}`;
    } else {
      resultEl.textContent = `${quote.message} A taxa será combinada pelo WhatsApp.`;
      resultEl.classList.add("fee-warning");
    }
    button.disabled = busy;
  }

  async function calculate() {
    const address = currentAddress();
    if (!isDelivery() || !address || busy) return quote;
    busy = true;
    quote = null;
    render();
    const result = await cartFetchDeliveryQuote(address);
    busy = false;
    // Se o cliente mudou o endereço enquanto esperava, descarta a resposta velha.
    if (currentAddress() === address) quote = result;
    render();
    onChange();
    return quote;
  }

  button.addEventListener("click", calculate);
  addressInput.addEventListener("input", () => {
    if (quote) {
      quote = null;
      render();
      onChange();
    }
  });
  deliverySelect.addEventListener("change", () => {
    render();
    onChange();
  });
  render();

  return {
    calculate,
    /* Retirada, ou entrega com taxa já calculada para o endereço atual. */
    isResolved: () => !isDelivery() || (!!quote && quote.address === currentAddress()),
    isBusy: () => busy,
    feeAmount: () => (isDelivery() && quote && quote.status === "ok" ? quote.fee : 0),
    /* "R$ 5,00", "a combinar", ou null na retirada. */
    feeText: () => {
      if (!isDelivery() || !quote) return null;
      return quote.status === "ok" ? cartFormatPrice(quote.fee) : "a combinar";
    },
  };
}

/*
 * ---------- zona de entrega (Piscinão de Ramos / Ramos) ----------
 * Em vez de um texto livre para o endereço, o cliente escolhe primeiro a
 * zona (botões) e só depois aparece o campo de rua/número. O endereço
 * final gravado no input hidden é "<rua>, <zona>", para que delivery_fee.py
 * continue casando por substring ("ramos" / "piscinão de ramos").
 */
function cartAttachDeliveryZone(root) {
  if (!root) return;
  const buttons = root.querySelectorAll(".zone-option");
  const wrap = root.querySelector(".zone-address-wrap");
  const streetInput = root.querySelector(".zone-street-input");
  const hiddenInput = root.querySelector(".zone-hidden-address");
  let zone = "";
  function sync() {
    const street = streetInput ? streetInput.value.trim() : "";
    hiddenInput.value = zone && street ? `${street}, ${zone}` : "";
    hiddenInput.dispatchEvent(new Event("input", { bubbles: true }));
  }
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      zone = btn.dataset.zone;
      buttons.forEach((b) => b.classList.toggle("selected", b === btn));
      if (wrap) wrap.style.display = "block";
      sync();
    });
  });
  if (streetInput) streetInput.addEventListener("input", sync);
}

/* Bolinha com a quantidade de itens no carrinho, mostrada perto da marca.
 * Quando a quantidade sobe, a bolinha dá um "pulinho" (feedback visual de
 * que algo entrou no carrinho). */
let cartLastBadgeCount = null;
function cartUpdateBadge() {
  const badge = document.getElementById("cart-badge");
  if (!badge) return;
  const count = cartCount(cartLoad());
  const wentUp = cartLastBadgeCount !== null && count > cartLastBadgeCount;
  if (count > 0) {
    badge.textContent = count;
    badge.style.display = "inline-flex";
  } else {
    badge.style.display = "none";
  }
  if (wentUp) {
    badge.classList.remove("is-bumping");
    // força reflow pra poder tocar a animação de novo mesmo se já rodou
    void badge.offsetWidth;
    badge.classList.add("is-bumping");
    const link = badge.closest(".cart-link");
    if (link) {
      link.classList.remove("is-bumping");
      void link.offsetWidth;
      link.classList.add("is-bumping");
    }
  }
  cartLastBadgeCount = count;
  cartStaffBannerUpdate(count);
}

/* Barra fixa do modo funcionário, com atalho de volta ao pedido. */
function cartStaffBannerUpdate(count) {
  const bar = document.getElementById("staff-mode-bar");
  if (bar) bar.querySelector("strong").textContent = `${count} ${count === 1 ? "item" : "itens"}`;
}

function cartInitStaffMode() {
  if (!cartIsStaffMode() || location.pathname === "/funcionarios") return;
  if (location.pathname === "/carrinho") { location.replace("/funcionarios"); return; }
  document.querySelectorAll('a[href="/carrinho"]').forEach((a) => { a.href = "/funcionarios"; });
  const bar = document.createElement("a");
  bar.id = "staff-mode-bar";
  bar.className = "staff-mode-bar";
  bar.href = "/funcionarios";
  bar.innerHTML = `<span>🧑‍🍳 Modo funcionário · <strong></strong></span><span>Ver pedido →</span>`;
  document.body.appendChild(bar);
  document.body.classList.add("is-staff-mode");
  cartStaffBannerUpdate(cartCount(cartLoad()));
}

/*
 * Anima um item "voando" do botão que foi clicado até o ícone do carrinho
 * (efeito comum em apps de delivery pra confirmar visualmente que o produto
 * entrou no carrinho). Se não achar o carrinho na tela (ex.: página do
 * carrinho, que não tem o ícone no cabeçalho), a função simplesmente não
 * faz nada — sem erro.
 */
function cartFlyToBadge(originEl, emoji) {
  const target = document.querySelector(".cart-link");
  if (!originEl || !target || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  const from = originEl.getBoundingClientRect();
  const to = target.getBoundingClientRect();

  const flyer = document.createElement("span");
  flyer.className = "cart-fly-item";
  flyer.textContent = emoji || "🍕";
  flyer.style.left = `${from.left + from.width / 2 - 11}px`;
  flyer.style.top = `${from.top + from.height / 2 - 11}px`;
  flyer.style.setProperty("--fly-dx", `${to.left + to.width / 2 - (from.left + from.width / 2)}px`);
  flyer.style.setProperty("--fly-dy", `${to.top + to.height / 2 - (from.top + from.height / 2)}px`);
  document.body.appendChild(flyer);

  flyer.addEventListener("animationend", () => {
    flyer.remove();
    cartUpdateBadge();
  }, { once: true });
  // segurança: remove mesmo se o animationend não disparar por algum motivo
  setTimeout(() => flyer.remove(), 900);
}

document.addEventListener("DOMContentLoaded", cartUpdateBadge);

/* ---------- sugestão de bebidas + janela "adicionado ao carrinho" ---------- */

const DRINKS_OFF_KEY = "rey_drinks_off";           // "Não, obrigado": some até o próximo pedido
const ADDED_POPUP_OFF_KEY = "rey_added_popup_off"; // "Não mostrar mais" na janela

function cartFlag(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key) === "1";
    if (value) localStorage.setItem(key, "1"); else localStorage.removeItem(key);
  } catch (_) { /* sem storage */ }
  return false;
}

function cartEsc(value) {
  return String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#039;");
}

let cartMenuPromise = null;
function cartLoadMenu() {
  if (!cartMenuPromise) {
    cartMenuPromise = fetch("/api/data").then((r) => r.json()).catch(() => ({ items: [] }));
  }
  return cartMenuPromise;
}

/* Faixa rolável de bebidas com "+ Adicionar" e "Não, obrigado". */
async function cartMountDrinks(container, onAdded) {
  if (!container) return;
  container.innerHTML = "";
  if (cartFlag(DRINKS_OFF_KEY)) return;
  const data = await cartLoadMenu();
  const drinks = (data.items || []).filter((i) => i.category === "bebida" && i.available !== false);
  if (!drinks.length || cartFlag(DRINKS_OFF_KEY)) return;
  container.innerHTML = `
    <div class="drinks-strip">
      <div class="drinks-head">
        <strong>🥤 Quer uma bebida?</strong>
        <button type="button" class="drinks-off">Não, obrigado</button>
      </div>
      <div class="drinks-row">${drinks.map((d) => `
        <div class="drink-card">
          ${d.image ? `<img src="${cartEsc(fotoLeve(d.image, 320))}" alt="" loading="lazy">` : `<span class="drink-emoji" aria-hidden="true">🥤</span>`}
          <span class="drink-name">${cartEsc(d.name)}</span>
          <span class="drink-price">${cartFormatPrice(d.price)}</span>
          <button type="button" class="drink-add" data-id="${cartEsc(d.id)}">+ Adicionar</button>
        </div>`).join("")}
      </div>
    </div>`;
  container.onclick = (event) => {
    if (event.target.closest(".drinks-off")) {
      cartFlag(DRINKS_OFF_KEY, true);
      document.querySelectorAll(".drinks-slot").forEach((el) => { el.innerHTML = ""; });
      return;
    }
    const btn = event.target.closest(".drink-add");
    if (!btn) return;
    const d = drinks.find((x) => String(x.id) === btn.dataset.id);
    if (!d) return;
    cartAdd({
      key: `item-${d.id}`, type: "item", id: d.id, name: d.name, qty: 1,
      unit_price: Number(d.price), sel: { size_id: null, split_ids: null, borda_id: null }, pizza_count: 0,
    });
    cartFlyToBadge(btn, "🥤");
    btn.textContent = "Adicionado ✓";
    btn.classList.add("is-added");
    setTimeout(() => { btn.textContent = "+ Adicionar"; btn.classList.remove("is-added"); }, 1200);
    if (onAdded) onAdded(d);
  };
}

/* Janela depois de "Adicionar": continuar comprando / ir pagar / não mostrar
 * mais. Devolve false se o cliente desligou a janela (aí só anima o botão). */
function cartShowAddedPopup({ name, showDrinks } = {}) {
  if (cartFlag(ADDED_POPUP_OFF_KEY)) return false;
  const opener = document.activeElement;
  const overlay = document.createElement("div");
  overlay.className = "cart-added-overlay";
  overlay.innerHTML = `
    <div class="cart-added-card" role="dialog" aria-modal="true" aria-labelledby="cart-added-title">
      <svg class="cart-added-check" width="64" height="64" viewBox="0 0 90 90" fill="none" aria-hidden="true">
        <circle cx="45" cy="45" r="38"></circle><path d="M28 46 L40 58 L64 32"></path>
      </svg>
      <h2 id="cart-added-title">Adicionado ao carrinho!</h2>
      ${name ? `<p class="cart-added-name">${cartEsc(name)}</p>` : ""}
      ${showDrinks ? `<div class="drinks-slot"></div>` : ""}
      <div class="cart-added-actions">
        <a href="/" class="cart-added-continue">Continuar comprando</a>
        <a href="${cartIsStaffMode() ? "/funcionarios" : "/carrinho"}" class="cart-added-pay">${cartIsStaffMode() ? "Ver pedido →" : "Ir pagar →"}</a>
      </div>
      <button type="button" class="cart-added-off">Não mostrar mais</button>
    </div>`;
  const close = () => {
    overlay.remove();
    document.removeEventListener("keydown", onKey);
    if (opener && opener.focus) opener.focus();
  };
  const onKey = (event) => { if (event.key === "Escape") close(); };
  overlay.addEventListener("click", (event) => {
    if (event.target === overlay) close();
    else if (event.target.closest(".cart-added-off")) { cartFlag(ADDED_POPUP_OFF_KEY, true); close(); }
  });
  document.addEventListener("keydown", onKey);
  document.body.appendChild(overlay);
  if (showDrinks) cartMountDrinks(overlay.querySelector(".drinks-slot"));
  overlay.querySelector(".cart-added-pay").focus();
  return true;
}

cartInitStaffMode();
