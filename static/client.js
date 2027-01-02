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
  const { store, today_post } = data;
  let { items } = data;

  if (store.logo) {
    const headerLogo = document.getElementById("brand-logo");
    headerLogo.src = fotoLeve(store.logo, 640);
    headerLogo.style.display = "block";
    document.getElementById("brand-name").style.display = "none";

    const bigLogo = document.getElementById("logo-big");
    bigLogo.src = fotoLeve(store.logo, 640);
    bigLogo.style.display = "block";
  }

  const sign = document.getElementById("sign");
  const signText = document.getElementById("sign-text");
  if (store.is_open) {
    sign.className = "sign is-open";
    signText.textContent = `ABERTO · fecha às ${store.hours.close}`;
  } else {
    sign.className = "sign is-closed";
    signText.textContent = `FECHADO · abre às ${store.hours.open}`;
  }

  document.getElementById("post-title").textContent = today_post.title;
  document.getElementById("post-text").textContent = today_post.text;
  const postImage = document.getElementById("post-image");
  if (today_post.image) {
    postImage.innerHTML = `<img src="${escapeHTML(fotoLeve(today_post.image, 1200))}" alt="${escapeHTML(today_post.title)}">`;
  } else {
    postImage.innerHTML = `<span>espaço para foto do dia</span>`;
  }

  const options = store.order_options || { off: [] };
  items = items.filter((i) => !options.off.includes(i.category));
  const promotions = (data.promotions || []).filter(
    (p) => !(p.slots || []).some((s) => options.off.includes(s.category)));
  ["pizza", "salgado", "bebida"].forEach((category) => {
    const hidden = options.off.includes(category);
    const section = document.getElementById(`${category}s-section`);
    const link = document.querySelector(`#cat-nav a[href="#${category}s-section"]`);
    if (section) section.style.display = hidden ? "none" : "";
    if (link) link.style.display = hidden ? "none" : "";
  });

  const heroCta = document.getElementById("hero-cta");
  if (heroCta && options.off.includes("pizza")) heroCta.href = "#cat-nav";

  fillInfoBar(store);
  fillPromoBanner(promotions);
  fillMaisPedidos(items, data.pizza_sizes || []);
  fillPromotions(promotions, items);
  fillGrid("pizzas-grid", items.filter((i) => i.category === "pizza"), data.pizza_sizes || []);
  // Salgados e bebidas usam cartões compactos: cabem mais na tela sem rolar tanto.
  fillGrid("salgados-grid", items.filter((i) => i.category === "salgado"), undefined, true);
  fillGrid("bebidas-grid", items.filter((i) => i.category === "bebida"), undefined, true);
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
    <div id="${escapeHTML(section.category)}-section" class="custom-section">
      <h2 class="section-title reveal">${escapeHTML(section.name)}</h2>
      <div class="grid" id="${escapeHTML(section.category)}-grid"></div>
    </div>`).join("");

  visible.forEach((section) => {
    fillGrid(`${section.category}-grid`, items.filter((i) => i.category === section.category), undefined, true);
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
    deliveryEl.innerHTML = store.delivery_time && store.order_options?.delivery !== false
      ? `Entrega <strong>${escapeHTML(store.delivery_time)}</strong>`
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
  textEl.textContent = `${first.name} — ${formatPrice(first.price)}`;
  document.getElementById("promo-banner-link").href = `/promocao/${first.id}`;
  banner.style.display = "block";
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
      <div class="thumb">
        ${item.image ? `<img src="${escapeHTML(fotoLeve(item.image, 640))}" alt="${escapeHTML(item.name)}" loading="lazy" decoding="async">` : placeholderIcon(item.category)}
        ${item.available === false ? `<span class="sold-out-badge">Esgotado</span>` : ""}
      </div>
      <div class="name">${escapeHTML(item.name)}</div>
      <div class="price">${itemPriceLabel(item, pizzaSizes)}</div>
    </a>`).join("");

  setupScrollReveal();
}

/* Produto sem foto: um desenho simples da categoria no lugar do "foto". */
function placeholderIcon(category) {
  const kind = ["pizza", "bebida", "salgado"].includes(category) ? category : "outro";
  return `<span class="ph-icon ph-${kind}" aria-hidden="true"></span>`;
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
    els.forEach((el) => el.classList.add("is-visible", "is-observed", "is-revealed"));
    return;
  }
  if (!revealObserver) {
    revealObserver = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const el = entry.target;
        el.classList.add("is-visible");
        revealObserver.unobserve(el);
        // Terminada a entrada, o hover do cartão responde sem atraso.
        setTimeout(() => el.classList.add("is-revealed"), 1400);
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -6% 0px" });
  }
  els.forEach((el) => {
    el.classList.add("is-observed");
    revealObserver.observe(el);
  });
}

function fillGrid(elementId, list, pizzaSizes, compact = false) {
  const grid = document.getElementById(elementId);
  grid.classList.toggle("grid-compact", compact);

  grid.innerHTML = list
    .map((item, index) => {
      const soldOut = item.available === false;
      return `
    <a class="card reveal${compact ? " card-compact" : ""}${soldOut ? " is-sold-out" : ""}" href="/produto/${escapeHTML(item.id)}" style="transition-delay:${Math.min(index, 8) * 70}ms">
      <div class="image-slot small">
        ${
          item.image
            ? `<img src="${escapeHTML(fotoLeve(item.image, 640))}" alt="${escapeHTML(item.name)}" loading="lazy" decoding="async">`
            : placeholderIcon(item.category)
        }
        ${soldOut ? `<span class="sold-out-badge">Esgotado</span>` : ""}
      </div>
      <div class="name">${escapeHTML(item.name)}</div>
      ${
        item.description
          ? `<div class="description">${escapeHTML(item.description)}</div>`
          : ""
      }
      <div class="price">${itemPriceLabel(item, pizzaSizes)}</div>
      <span class="card-cta">${soldOut ? "Esgotado no momento" : "Ver e pedir →"}</span>
    </a>`;
    })
    .join("");

  setupScrollReveal();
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
      <div class="image-slot small">${promo.image ? `<img src="${escapeHTML(fotoLeve(promo.image, 640))}" alt="${escapeHTML(promo.name)}" loading="lazy" decoding="async">` : placeholderIcon("pizza")}</div>
      <div class="name">${escapeHTML(promo.name)}</div>
      ${promo.description ? `<div class="description">${escapeHTML(promo.description)}</div>` : ""}
      ${promoSizesLabel(promo) ? `<div class="promo-sizes">${escapeHTML(promoSizesLabel(promo))}</div>` : ""}
      <div class="promo-base-price">Preço base: ${formatPrice(promo.price)}</div>
      <span class="card-cta">Escolher e pedir →</span>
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
