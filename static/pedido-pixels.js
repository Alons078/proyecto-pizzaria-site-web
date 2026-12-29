/* Animação do envio do pedido, feita de dígitos como o logo da página inicial:
 * o botão de pedir se desfaz e vira a(s) pizza(s) escolhida(s), no tamanho
 * escolhido, e depois vira a caixa com o logo da pizzaria.
 * Quem comanda os momentos e as mensagens é o pedido-envio.js. */
(function () {
  "use strict";

  const DIGITS = "1732456908";
  const FONT = 'ui-monospace, Menlo, Consolas, "Courier New", monospace';
  const W = 300, H = 210;          // desenho de referência (px da tela)
  const MAX_CM = 45;               // a maior pizza ocupa o espaço todo
  const BUTTON_COLOR = [255, 122, 60];
  const MORPH_MS = 1200;

  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function loadImage(src) {
    if (!src) return Promise.resolve(null);
    return Promise.race([
      new Promise((resolve) => {
        const img = new Image();
        // Foto de outro site sem permissão não pode ser lida: conta como sem foto.
        img.crossOrigin = "anonymous";
        img.onload = () => resolve(img.naturalWidth ? img : null);
        img.onerror = () => resolve(null);
        img.src = src;
      }),
      wait(700).then(() => null),
    ]);
  }

  /* ---------- quais pizzas estão no pedido ---------- */

  const plain = (text) => String(text || "").toLowerCase();

  // Sabores escritos no nome da linha: "Meia A / Meia B", "1/3 A + 1/3 B + 1/3 C" ou "A".
  function flavorsInText(text) {
    const clean = text.split(" + Borda de ")[0].replace(/\s*\([^()]*\d+\s*cm\)/i, "").trim();
    const parts = /^Meia /.test(clean) ? clean.split(" / ") : /^1\/3 /.test(clean) ? clean.split(" + ") : [clean];
    return parts.map((part) => ({ name: part.replace(/^(Meia|1\/3) /, "") }));
  }

  // Só para desenhar, quando o cardápio não disse quantos centímetros são.
  const guessCm = (size) => (/broto|pequen/i.test(size) ? 25 : /m[ée]dia/i.test(size) ? 30
    : /grande/i.test(size) ? 40 : /fam[ií]lia|gigante/i.test(size) ? 45 : 35);

  // Devolve uma entrada por pizza: { cm, label, flavors: [{ name, image }] }.
  function pizzasFrom(cart, menu) {
    const items = (menu && menu.items) || [];
    const sizes = (menu && menu.pizza_sizes) || [];
    const byId = (list, id) => (id == null ? undefined : list.find((o) => String(o.id) === String(id)));
    const make = (sizeId, sizeName, writtenCm, ids, text) => {
      const size = byId(sizes, sizeId);
      const name = size?.name || sizeName || "";
      const cm = Number(size?.cm || writtenCm) || 0;
      let flavors = (ids || []).map((id) => byId(items, id));
      if (!flavors.length || flavors.includes(undefined)) flavors = flavorsInText(text);
      return {
        cm: cm || guessCm(name),
        label: name && cm ? `${name} ${cm}cm` : name,
        flavors: flavors.map((f) => ({ name: f.name, image: f.image || "" })),
      };
    };

    const list = [];
    cart.forEach((line) => {
      const inside = Number(line.pizza_count ?? 1);
      if (!(inside > 0)) return;
      const name = String(line.name || "");
      let unit;                                      // as pizzas de uma unidade da linha
      if (line.type === "promotion") {
        // Nome: "Promoção (Pizza 1 (Grande): Calabresa | Pizza 2: Meia A / Meia B)".
        const texts = name.slice(name.indexOf(" (") + 2).replace(/\)$/, "").split(" | ");
        const slots = byId((menu && menu.promotions) || [], line.id)?.slots || [];
        unit = texts.map((text, n) => {
          const slot = slots[n];
          if (slot && slot.category !== "pizza") return null;
          const written = text.match(/^(.*?)(?: \(([^()]*)\))?: (.*)$/);
          return make(slot?.size_id, slot?.size_name || written?.[2], 0, line.sel?.slots?.[n]?.ids, written?.[3] || text);
        }).filter(Boolean).slice(0, inside);
      } else {
        const written = name.match(/\(([^()]*?)\s*(\d+)\s*cm\)/i);
        const ids = line.sel?.split_ids?.length ? line.sel.split_ids : [line.id];
        unit = [make(line.sel?.size_id, written?.[1], written?.[2], ids, name)];
      }
      for (let n = 0; n < (Number(line.qty) || 1); n++) list.push(...unit);
    });
    return list;
  }

  /* ---------- desenhos que viram dígitos ---------- */

  function disc(x, cx, cy, r, color) {
    x.fillStyle = color;
    x.beginPath();
    x.arc(cx, cy, r, 0, 6.2832);
    x.fill();
  }

  // Posições fixas das coberturas (frações do raio).
  const SPOTS = [[0, 0], [-0.45, -0.3], [0.4, -0.42], [0.5, 0.2], [-0.5, 0.28], [-0.05, 0.55], [0, -0.6], [0.22, 0.36], [-0.25, -0.02]];

  function toppings(x, name, cx, cy, r) {
    const n = plain(name);
    const put = (color, size, shift = 0) => SPOTS.forEach(([dx, dy], i) =>
      disc(x, cx + dx * r + (i % 2 ? shift : -shift) * r, cy + dy * r + shift * r, r * size, color));
    if (/chocolate|brigadeiro|prest[ií]gio/.test(n)) { disc(x, cx, cy, r * 0.82, "#6b3a22"); put("#f3e3c3", 0.06); return; }
    if (/marguer|mu[sç]+arela|queijo/.test(n)) { put("#fff4d6", 0.17); put("#3f9b3a", 0.08, 0.14); return; }
    if (/doce de leite/.test(n)) { disc(x, cx, cy, r * 0.95, "#c98a3c"); put("#f3e3c3", 0.06); return; }
    if (/banana/.test(n)) { put("#fff0a8", 0.16); put("#8a4f22", 0.05, 0.16); return; }
    if (/atum|sardinha/.test(n)) { put("#c9a08e", 0.15); put("#f1e6f2", 0.06, 0.16); return; }
    if (/bacon|carne/.test(n)) { put("#7d2f22", 0.13); put("#fff4d6", 0.07, 0.16); return; }
    if (/calabresa/.test(n)) { put("#a3261d", 0.15); put("#f7ead0", 0.05, 0.16); return; }
    if (/frango/.test(n)) { put("#f0cf94", 0.14); put("#fff4d6", 0.07, 0.16); return; }
    if (/portuguesa/.test(n)) { put("#fff4d6", 0.14); put("#ffb000", 0.07); put("#2f5d2a", 0.06, 0.18); return; }
    put("#c9352f", 0.14);
    put("#3f9b3a", 0.05, 0.17);
  }

  function drawPizza(x, cx, cy, r, pizza, photos) {
    disc(x, cx, cy, r, "#d98b3f");
    const part = 6.2832 / pizza.flavors.length;
    pizza.flavors.forEach((flavor, i) => {
      x.save();
      if (pizza.flavors.length > 1) {
        x.beginPath();
        x.moveTo(cx, cy);
        x.arc(cx, cy, r, i * part + 1.5708, (i + 1) * part + 1.5708);
        x.clip();
      }
      x.beginPath();
      x.arc(cx, cy, r * 0.86, 0, 6.2832);
      x.clip();
      const photo = photos.get(flavor.image);
      if (photo) {
        const s = Math.max(2 * r / photo.naturalWidth, 2 * r / photo.naturalHeight);
        x.drawImage(photo, cx - photo.naturalWidth * s / 2, cy - photo.naturalHeight * s / 2, photo.naturalWidth * s, photo.naturalHeight * s);
      } else {
        disc(x, cx, cy, r, "#c9461f");
        disc(x, cx, cy, r * 0.8, "#ffc93c");
        toppings(x, flavor.name, cx, cy, r * 0.82);
      }
      x.restore();
    });
  }

  // Até 3 pizzas lado a lado, mantendo a proporção entre os tamanhos.
  function drawPizzas(x, pizzas, photos) {
    const shown = pizzas.slice(0, 3);
    const gap = 8;
    let diameters = shown.map((p) => (H - 12) * Math.min(MAX_CM, Math.max(20, p.cm)) / MAX_CM);
    const fit = Math.min(1, (W - 8 - gap * (shown.length - 1)) / diameters.reduce((a, b) => a + b, 0));
    diameters = diameters.map((d) => d * fit);
    let left = (W - diameters.reduce((a, b) => a + b, 0) - gap * (shown.length - 1)) / 2;
    shown.forEach((pizza, i) => {
      drawPizza(x, left + diameters[i] / 2, H / 2, diameters[i] / 2, pizza, photos);
      left += diameters[i] + gap;
    });
  }

  function drawBox(x, logo) {
    const bx = 50, by = 6, side = 200;
    x.fillStyle = "#9a6a3d";                     // lateral da caixa
    x.fillRect(bx - 8, by + side - 12, side + 16, 20);
    x.fillStyle = "#d9a96f";                     // tampa
    x.fillRect(bx, by, side, side - 10);
    x.strokeStyle = "#8a5f38";
    x.lineWidth = 6;
    x.strokeRect(bx + 3, by + 3, side - 6, side - 16);
    if (logo) {
      const s = Math.min((side - 30) / logo.naturalWidth, (side - 40) / logo.naturalHeight);
      x.drawImage(logo, W / 2 - logo.naturalWidth * s / 2, by + (side - 10) / 2 - logo.naturalHeight * s / 2,
        logo.naturalWidth * s, logo.naturalHeight * s);
    } else {
      x.fillStyle = "#8d1f14";
      x.textAlign = "center";
      x.font = "700 34px Georgia, serif";
      x.fillText("REI", W / 2, 90);
      x.fillText("PIZZARIA", W / 2, 130);
    }
  }

  /* ---------- amostragem e desenho ---------- */

  function scene(draw) {
    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H;
    const x = canvas.getContext("2d");
    draw(x);
    const data = x.getImageData(0, 0, W, H).data;
    const points = [];
    for (let j = 1; j < H; j += 4) {
      for (let i = 1; i < W; i += 4) {
        const k = (j * W + i) * 4;
        if (data[k + 3] < 128) continue;
        const r = data[k], g = data[k + 1], b = data[k + 2];
        const light = 0.2126 * r + 0.7152 * g + 0.0722 * b;
        points.push({
          x: i, y: j,
          color: [Math.min(255, r * 1.2), Math.min(255, g * 1.2), Math.min(255, b * 1.2)],
          digit: Math.max(0, Math.min(9, Math.floor(light / 256 * 10))),
        });
      }
    }
    // Embaralhado: na troca de desenho os dígitos se cruzam.
    for (let i = points.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [points[i], points[j]] = [points[j], points[i]];
    }
    return { canvas, points };
  }

  function makeGlyphs(px, stride) {
    const side = Math.ceil(px * 1.2) + 2, mid = side >> 1;
    const canvas = document.createElement("canvas");
    canvas.width = side * 10;
    canvas.height = side;
    const x = canvas.getContext("2d");
    x.textAlign = "center";
    x.textBaseline = "middle";
    x.font = `700 ${px}px ${FONT}`;
    for (let n = 0; n < 10; n++) x.fillText(DIGITS[n], n * side + mid, mid);
    const data = x.getImageData(0, 0, canvas.width, side).data;
    const glyphs = [];
    for (let n = 0; n < 10; n++) {
      const pos = [], cover = [];
      for (let j = 0; j < side; j++) {
        for (let i = 0; i < side; i++) {
          const a = data[(j * side * 10 + n * side + i) * 4 + 3];
          if (a > 20) { pos.push((j - mid) * stride + i - mid); cover.push(a); }
        }
      }
      glyphs.push({ pos, cover, margin: mid + 1 });
    }
    return glyphs;
  }

  /* stage: onde a figura aparece; layer: camada que cobre a tela toda, para os
   * dígitos saírem de `from` (o retângulo do botão de pedir). */
  function create({ stage, layer, from, cart, menu, logo }) {
    const probe = document.createElement("canvas");
    if (!probe.getContext || !probe.getContext("2d")) return null;

    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const pizzas = pizzasFrom(cart, menu);
    let canvas = null, ctx, image, pixels, glyphs, scale, parts = [], under = null;
    let frame = 0, dead = false, flying = false;
    let origin = null;                               // posição da figura no último quadro
    let rowFrom = 0, rowTo = 0;                      // linhas do canvas com dígitos

    const wrap = document.createElement("div");
    wrap.className = "pe-pixels";
    stage.textContent = "";
    stage.appendChild(wrap);

    const ready = (async () => {
      const urls = [...new Set(pizzas.slice(0, 3).flatMap((p) => p.flavors.map((f) => f.image)).filter(Boolean))];
      const [logoImage, ...loaded] = await Promise.all(
        [logo, ...urls.map((u) => fotoLeve(u, 320))].map(loadImage));
      const photos = new Map(urls.map((u, i) => [u, loaded[i]]));
      return {
        pizzas: pizzas.length ? scene((x) => drawPizzas(x, pizzas, photos)) : null,
        box: scene((x) => drawBox(x, logoImage)),
      };
    })();

    // Cria a camada de voo ou, se a tela mudou (rotação), ajusta ao novo tamanho.
    function setup() {
      if (!canvas) {
        canvas = document.createElement("canvas");
        canvas.className = "pe-flight";
        canvas.setAttribute("aria-hidden", "true");
        layer.appendChild(canvas);
        ctx = canvas.getContext("2d");
      }
      // Em telas enormes, menos resolução: cada quadro mexe em todos os pixels.
      scale = Math.min(window.devicePixelRatio || 1, 1.5, Math.sqrt(2.1e6 / (window.innerWidth * window.innerHeight)));
      canvas.width = Math.round(window.innerWidth * scale);
      canvas.height = Math.round(window.innerHeight * scale);
      canvas.style.width = `${window.innerWidth}px`;
      canvas.style.height = `${window.innerHeight}px`;
      image = ctx.createImageData(canvas.width, canvas.height);
      pixels = new Uint32Array(image.data.buffer);
      rowFrom = rowTo = 0;
      glyphs = makeGlyphs(6.6 * wrap.getBoundingClientRect().width / W * scale, canvas.width);
    }

    // Girou a tela ou rolou a janela: os dígitos já formados acompanham a figura.
    function onResize() {
      if (!canvas) return;
      setup();
      if (!flying) paint(1);
    }
    function onScroll() {
      if (canvas && !flying) paint(1);
    }
    window.addEventListener("resize", onResize);
    layer.addEventListener("scroll", onScroll, { passive: true });

    function stamp(glyph, x, y, color) {
      const w = canvas.width, m = glyph.margin;
      x = Math.round(x * scale);
      y = Math.round(y * scale);
      if (x < m || y < m || x >= w - m || y >= canvas.height - m) return;
      if (y - m < rowFrom) rowFrom = y - m;
      if (y + m > rowTo) rowTo = y + m;
      const base = y * w + x;
      for (let k = 0; k < glyph.pos.length; k++) {
        const q = base + glyph.pos[k], a = glyph.cover[k];
        if (a > pixels[q] >>> 24) pixels[q] = a << 24 | color;
      }
    }

    // t: 0..1 da passagem atual; cada dígito sai com um pequeno atraso.
    function paint(t) {
      // Limpa e redesenha só as linhas usadas no quadro anterior e neste.
      const oldFrom = rowFrom, oldTo = rowTo;
      pixels.fill(0, oldFrom * canvas.width, oldTo * canvas.width);
      rowFrom = canvas.height;
      rowTo = 0;
      const box = wrap.getBoundingClientRect();
      origin = box;
      const zoom = box.width / W;
      parts.forEach((p) => {
        let u = Math.max(0, Math.min(1, (t - p.delay) / (1 - p.delay)));
        u = u < 0.5 ? 4 * u * u * u : 1 - Math.pow(2 - 2 * u, 3) / 2;
        const tx = box.left + p.to.x * zoom, ty = box.top + p.to.y * zoom;
        const arc = Math.sin(u * Math.PI);
        const x = p.x0 + (tx - p.x0) * u + p.swing * arc;
        const y = p.y0 + (ty - p.y0) * u - p.lift * arc;
        const r = p.c0[0] + (p.to.color[0] - p.c0[0]) * u;
        const g = p.c0[1] + (p.to.color[1] - p.c0[1]) * u;
        const b = p.c0[2] + (p.to.color[2] - p.c0[2]) * u;
        p.x = x; p.y = y;
        p.c[0] = r; p.c[1] = g; p.c[2] = b;
        const digit = u > 0.95 ? p.to.digit : (p.to.digit + Math.floor(t * 12) + p.n) % 10;
        stamp(glyphs[digit], x, y, (b << 16 | g << 8 | r | 0) >>> 0);
      });
      const top = oldTo ? Math.min(oldFrom, rowFrom) : rowFrom, bottom = Math.max(oldTo, rowTo);
      if (bottom > top) ctx.putImageData(image, 0, 0, 0, top, canvas.width, bottom - top);
      if (!rowTo) rowFrom = 0;
    }

    function animate(ms) {
      return new Promise((resolve) => {
        let start = 0;
        // Se o navegador parar os quadros (aba em segundo plano), segue mesmo assim.
        const done = () => {
          clearTimeout(guard);
          cancelAnimationFrame(frame);
          flying = false;
          resolve();
          if (!dead) paint(1);
        };
        flying = true;
        const guard = setTimeout(done, ms + 600);
        const step = (now) => {
          if (dead) return done();
          start = start || now;
          const t = Math.min(1, (now - start) / ms);
          if (t >= 1) return done();
          paint(t);
          frame = requestAnimationFrame(step);
        };
        frame = requestAnimationFrame(step);
      });
    }

    // Mostra o desenho de verdade, bem leve, por baixo dos dígitos formados.
    function underlay(shape, opacity) {
      const old = under;
      under = shape.canvas;
      under.className = "pe-under";
      wrap.appendChild(under);
      requestAnimationFrame(() => requestAnimationFrame(() => { shape.canvas.style.opacity = opacity; }));
      if (old) old.remove();
    }

    async function show(name) {
      const scenes = await ready;
      const shape = scenes[name];
      if (!shape || dead) return false;
      if (still) {                                   // sem voo: só aparece
        underlay(shape, "1");
        await wait(500);
        return true;
      }
      if (!canvas) setup();
      if (under) under.style.opacity = "0";
      // O botão pode estar fora da tela (teclado aberto, rolagem): traz para a borda.
      const rect = from || wrap.getBoundingClientRect();
      const start = {
        left: rect.left, width: rect.width, height: rect.height,
        top: Math.max(8, Math.min(window.innerHeight - rect.height - 8, rect.top)),
      };
      // O texto do cartão mudou de altura: a figura formada vai junto com ele.
      const now = wrap.getBoundingClientRect();
      if (origin) parts.forEach((p) => { p.x += now.left - origin.left; p.y += now.top - origin.top; });
      const count = Math.max(shape.points.length, parts.length);
      const next = [];
      for (let n = 0; n < count; n++) {
        const prev = parts[n] || (parts.length ? parts[n % parts.length] : null);
        next.push({
          n,
          x0: prev ? prev.x : start.left + Math.random() * start.width,
          y0: prev ? prev.y : start.top + Math.random() * start.height,
          c0: prev ? prev.c.slice() : BUTTON_COLOR,
          c: [0, 0, 0],
          to: shape.points[n % shape.points.length],
          delay: Math.random() * 0.35,
          swing: (Math.random() - 0.5) * 90,
          lift: 20 + Math.random() * 70,
        });
      }
      parts = next;
      await animate(MORPH_MS);
      if (!dead) underlay(shape, "0.6");
      return true;
    }

    function destroy() {
      dead = true;
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", onResize);
      layer.removeEventListener("scroll", onScroll);
      if (canvas) canvas.remove();
      canvas = null;
    }

    // Tira a camada de voo e deixa a figura nítida no lugar (ao sair da página).
    function settle() {
      if (under) under.style.opacity = "1";
      destroy();
    }

    return { pizzas, show, settle, destroy };
  }

  window.reiPixels = create;
})();
