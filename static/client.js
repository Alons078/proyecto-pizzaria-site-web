let lastMenuSignature = "";

async function loadData() {
  try {
    const res = await fetch("/api/data", { cache: "no-cache" });
    if (!res.ok) throw new Error("Não foi possível carregar o cardápio.");
    const data = await res.json();
    // Só redesenha se algo mudou (preço, esgotado, aberto/fechado, promoção...).
    const signature = JSON.stringify(data);
    if (signature === lastMenuSignature) return;
    lastMenuSignature = signature;
    render(data);
  } catch (error) {
    console.error(error);
  }
}

function escapeHTML(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function render(data) {
  const { store, today_post, items } = data;

  currentData = data;
  document.body.classList.toggle("store-closed", !store.is_open);
  if (store.logo) {
    const bigLogo = document.getElementById("logo-big");
    bigLogo.src = store.logo;
    bigLogo.style.display = "block";
  }

  const sign = document.getElementById("sign");
  const signText = document.getElementById("sign-text");
  if (store.is_open) {
    sign.className = "sign is-open";
    signText.textContent = `Aberto agora, até as ${store.hours.close}`;
  } else {
    sign.className = "sign is-closed";
    signText.textContent = `Fechado agora. Abrimos às ${store.hours.open}`;
  }

  document.getElementById("post-title").textContent = today_post.title;
  document.getElementById("post-text").textContent = today_post.text;
  const postImage = document.getElementById("post-image");
  if (today_post.image) {
    postImage.innerHTML = `<img src="${escapeHTML(today_post.image)}" alt="${escapeHTML(today_post.title)}">`;
  } else {
    postImage.innerHTML = "";
  }
  postImage.classList.toggle("is-empty", !today_post.image);

  fillInfoBar(store);
  fillPromoBanner(data.promotions || []);
  fillMaisPedidos(items, data.pizza_sizes || []);
  fillPromotions(data.promotions || [], items);
  fillGrid("pizzas-grid", items.filter((i) => i.category === "pizza"), data.pizza_sizes || []);
  const note = document.getElementById("pizzas-note");
  if (note) {
    const sizes = (data.pizza_sizes || []).map((sz) => sz.name).filter(Boolean);
    const bordas = (store.bordas || []).map((b) => b.name).filter(Boolean);
    note.textContent = [
      sizes.length ? `Tamanhos: ${sizes.join(", ")}.` : "",
      "Dá para pedir meio a meio.",
      bordas.length ? `Borda recheada de ${bordas.join(" ou ")}.` : "",
    ].filter(Boolean).join(" ");
  }
  // Salgados e bebidas usam cartões compactos: cabem mais na tela sem rolar tanto.
  fillGrid("salgados-grid", items.filter((i) => i.category === "salgado"));
  fillGrid("bebidas-grid", items.filter((i) => i.category === "bebida"));
  fillCustomSections(data.sections || [], items);

  document.getElementById("foot-hours").textContent =
    `${store.hours.open} – ${store.hours.close}`;
  document.getElementById("foot-address").textContent = store.address;

  setupScrollReveal();
}

/* Seções extras criadas pelo admin: cada uma vira um título + grade de
 * produtos (cartões compactos, como salgados e bebidas) e um link no menu
 * de cima. Seção sem nenhum produto não aparece para o cliente. */
function fillCustomSections(sections, items) {
  const holder = document.getElementById("custom-sections");
  const nav = document.getElementById("cat-nav");
  if (!holder) return;
  if (nav) nav.querySelectorAll(".custom-nav-link").forEach((link) => link.remove());

  const visible = sections.filter((section) => items.some((i) => i.category === section.category));
  holder.innerHTML = visible.map((section) => `
    <div id="${escapeHTML(section.category)}-section" class="custom-section cl-section">
      <h2 class="section-title">${escapeHTML(section.name)}</h2>
      <div class="menu-list" id="${escapeHTML(section.category)}-grid"></div>
    </div>`).join("");

  visible.forEach((section) => {
    fillGrid(`${section.category}-grid`, items.filter((i) => i.category === section.category));
    if (nav) {
      const link = document.createElement("a");
      link.className = "custom-nav-link";
      link.href = `#${section.category}-section`;
      link.textContent = section.name;
      nav.appendChild(link);
    }
  });
}

function fillInfoBar(store) {
  const deliveryEl = document.getElementById("info-delivery");
  const minOrderEl = document.getElementById("info-min-order");
  const addressEl = document.getElementById("info-address");
  if (deliveryEl) {
    deliveryEl.innerHTML = store.delivery_time
      ? `Entrega em <strong>${escapeHTML(store.delivery_time)}</strong>`
      : "";
  }
  if (minOrderEl) {
    minOrderEl.innerHTML = store.min_order
      ? `Pedido mínimo <strong>${formatPrice(store.min_order)}</strong>`
      : "";
  }
  if (addressEl) addressEl.textContent = store.address || "";
}

function fillPromoBanner(promotions) {
  const banner = document.getElementById("promo-banner");
  const textEl = document.getElementById("promo-banner-text");
  if (!banner || !textEl) return;
  const first = promotions[0];
  if (!first) {
    banner.style.display = "none";
    return;
  }
  textEl.textContent = `${first.name} por ${formatPrice(first.price)}.`;
  banner.style.display = "";
}

function fillMaisPedidos(items, pizzaSizes) {
  const section = document.getElementById("mais-pedidos-section");
  const row = document.getElementById("mais-pedidos-row");
  if (!section || !row) return;

  let featured = items.filter((i) => i.featured);
  if (!featured.length) featured = items.slice(0, 4);
  if (!featured.length) {
    section.classList.add("is-empty");
    return;
  }

  section.classList.remove("is-empty");
  row.innerHTML = featured.map((item, index) => `
    <a class="highlight-card reveal${item.available === false ? " is-sold-out" : ""}" href="/produto/${escapeHTML(item.id)}" style="transition-delay:${Math.min(index, 8) * 70}ms">
      ${item.image ? `<div class="thumb"><img src="${escapeHTML(item.image)}" alt="${escapeHTML(item.name)}"></div>` : ""}
      ${item.available === false ? `<span class="sold-out-badge">Esgotado</span>` : ""}
      <div class="name">${escapeHTML(item.name)}</div>
      <div class="price">${itemPriceLabel(item, pizzaSizes)}</div>
    </a>`).join("");

  setupScrollReveal();
}

function cheapestPizzaPrice(pizzaSizes) {
  if (!pizzaSizes || !pizzaSizes.length) return null;
  return Math.min(...pizzaSizes.map((s) => Number(s.price || 0)));
}

function itemPriceLabel(item, pizzaSizes) {
  if (item.category === "pizza") {
    const cheapest = cheapestPizzaPrice(pizzaSizes);
    if (cheapest !== null) {
      // Mesma regra da página do produto: o preço da pizza vale para o
      // primeiro tamanho da tabela; os outros somam a diferença da tabela.
      const own = Number(item.price || 0);
      const from = own ? own + cheapest - Number(pizzaSizes[0].price || 0) : cheapest;
      return `A partir de ${formatPrice(from)}`;
    }
  }
  return formatPrice(item.price);
}

let revealObserver = null;

function setupScrollReveal() {
  const els = document.querySelectorAll(".reveal:not(.is-observed)");
  if (!("IntersectionObserver" in window)) {
    els.forEach((el) => el.classList.add("is-visible", "is-observed"));
    return;
  }
  if (!revealObserver) {
    revealObserver = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) entry.target.classList.add("is-visible");
      });
    }, { threshold: 0.12 });
  }
  els.forEach((el) => {
    el.classList.add("is-observed");
    revealObserver.observe(el);
  });
}

let currentData = null;

/* Cardápio como carta: uma linha por produto (nome, descrição, preço e foto
 * pequena só se existir). Produto sem opções (bebida, salgado...) ganha um
 * "+" para ir direto ao carrinho. */
function fillGrid(elementId, list, pizzaSizes) {
  const grid = document.getElementById(elementId);
  if (!grid) return;
  grid.innerHTML = list
    .map((item) => {
      const soldOut = item.available === false;
      const quick = item.category !== "pizza" && !soldOut;
      return `
    <div class="menu-row reveal${soldOut ? " is-sold-out" : ""}">
      <a class="menu-row-link" href="/produto/${escapeHTML(item.id)}">
        <span class="menu-row-text">
          <span class="name">${escapeHTML(item.name)}</span>
          ${item.description ? `<span class="description">${escapeHTML(item.description)}</span>` : ""}
          <span class="price">${soldOut ? "Esgotado no momento" : itemPriceLabel(item, pizzaSizes)}</span>
        </span>
        ${item.image ? `<span class="menu-row-img"><img src="${escapeHTML(item.image)}" alt="" loading="lazy"></span>` : ""}
      </a>
      ${quick ? `<button type="button" class="menu-add" data-id="${escapeHTML(item.id)}" aria-label="Adicionar ${escapeHTML(item.name)} ao carrinho">+</button>` : ""}
    </div>`;
    })
    .join("");
  grid.querySelectorAll(".menu-add").forEach((btn) => btn.addEventListener("click", () => quickAdd(Number(btn.dataset.id), btn)));
  setupScrollReveal();
}

function quickAdd(id, btn) {
  const item = (currentData?.items || []).find((i) => Number(i.id) === id);
  if (!item || item.available === false || !currentData.store.is_open) return;
  cartAdd({
    key: `item-${item.id}`,
    type: "item",
    id: item.id,
    name: item.name,
    qty: 1,
    unit_price: Number(item.price || 0),
    sel: { size_id: null, split_ids: null, borda_id: null },
    pizza_count: 0,
  });
  btn.classList.add("is-added");
  btn.textContent = "✓";
  setTimeout(() => { btn.classList.remove("is-added"); btn.textContent = "+"; }, 1200);
}

loadData();
// Atualiza o cardápio sozinho a cada 30s (e na hora ao voltar para a aba).
LiveRefresh.every(loadData, 30000);


function formatPrice(value) {
  return `R$ ${Number(value || 0).toFixed(2).replace(".", ",")}`;
}

function fillPromotions(promotions, items) {
  const grid = document.getElementById("promos-grid");
  const section = document.getElementById("promos-section");
  if (!grid || !section) return;
  if (!promotions.length) {
    section.style.display = "none";
    return;
  }
  section.style.display = "block";
  grid.innerHTML = promotions.map((promo, promoIndex) => `
    <a class="promo-card reveal" style="transition-delay:${Math.min(promoIndex, 8) * 70}ms" href="/promocao/${escapeHTML(promo.id)}">
      ${promo.image ? `<span class="promo-card-img"><img src="${escapeHTML(promo.image)}" alt=""></span>` : ""}
      <span class="promo-card-text">
        <span class="name">${escapeHTML(promo.name)}</span>
        ${promoSizesLabel(promo) ? `<span class="promo-sizes">${escapeHTML(promoSizesLabel(promo))}</span>` : ""}
        ${promo.description ? `<span class="description">${escapeHTML(promo.description)}</span>` : ""}
        <span class="promo-base-price">${formatPrice(promo.price)}</span>
        <span class="card-cta">Escolher os sabores</span>
      </span>
    </a>`).join("");

  setupScrollReveal();
}

/* Ex.: "Grande + Broto" (tamanhos das pizzas da promoção, se o admin definiu). */
function promoSizesLabel(promo) {
  const sizes = (promo.slots || []).filter((s) => s.category === "pizza" && s.size_name).map((s) => s.size_name);
  return sizes.length ? sizes.join(" + ") : "";
}

function categoryLabel(category) {
  return { pizza: "Pizza", salgado: "Salgado", bebida: "Bebida" }[category] || category;
}
