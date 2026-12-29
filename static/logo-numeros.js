// logo-numeros.js
// O logo grande da página inicial se forma a partir de dígitos coloridos.
// O <img id="logo-big"> continua sendo o logo de verdade: se algo falhar, ele
// aparece normal. Com "reduzir movimento" os dígitos já aparecem formados e
// parados; só o botão de repetir anima. Os visuais ficam no style.css, pelas
// classes ln-ativo e ln-formado no .ln-wrap.
(function () {
  "use strict";

  var wrap = document.querySelector(".ln-wrap");
  var img = document.getElementById("logo-big");
  if (!wrap || !img || !window.matchMedia || !window.requestAnimationFrame) return;

  var DIGITOS = "1732456908";          // do mais leve ao mais denso
  var FONTE = 'ui-monospace, Menlo, Consolas, "Courier New", monospace';
  var MARGEM = 0.18;                   // o canvas passa 18% de cada lado do logo
  var TAMANHOS = [0.95, 1.05];
  var VOO = [2.75, 2.45, 2.15, 1.9, 1.65, 1.45, 1.25, 1.1];   // em voo, até pousar
  var OCIOSO = 10000;                  // ms sem interação até parar a respiração

  var canvas = document.createElement("canvas");
  canvas.className = "ln-canvas";
  canvas.setAttribute("aria-hidden", "true");

  var botao = document.createElement("button");
  botao.type = "button";
  botao.className = "ln-repetir";
  botao.setAttribute("aria-label", "Repetir animação");
  botao.title = "Repetir animação";
  botao.hidden = true;
  botao.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M4 12a8 8 0 1 0 2.4-5.7"></path><path d="M4 4v4.5h4.5"></path></svg>';

  var ctx = canvas.getContext && canvas.getContext("2d");
  if (!ctx) return;
  wrap.appendChild(canvas);
  wrap.appendChild(botao);

  var movimento = window.matchMedia("(prefers-reduced-motion: reduce)");
  var t0 = performance.now();
  var liberadoEm = 0;                  // quando o "inert" do aviso saiu
  var visivel = false;                 // pelo menos 35% na tela
  var naTela = true;                   // algum pedaço na tela
  var ligado = false;
  var formado = false;
  var espera = 0;
  var quadroId = 0;
  var srcUsado = "";
  var srcComFalha = "";

  var particulas = [];
  var pousados = [], voando = [];      // moldes dos dígitos em cada tamanho
  var tela = null, pontos = null;      // pixels do canvas; pontos vê os mesmos dados como Uint32
  var largura = 0, altura = 0, dpr = 1;
  var relogio = 0, fim = 0, ultimo = 0, interagiuEm = 0, amplitude = 0;
  var ponteiro = null;
  var custos = [];
  var fraco = false;

  function preso() { return !!(img.closest && img.closest("[inert]")); }

  function carregado() {
    return img.complete && img.naturalWidth > 0 && img.clientWidth > 0 && img.clientHeight > 0;
  }

  function podeComecar() {
    return !document.hidden && visivel && !preso() && carregado() &&
      img.currentSrc !== srcComFalha;
  }

  // Espera a entrada suave (LCP) e um instante depois que o aviso fecha.
  function conferir() {
    if (ligado || espera || !podeComecar()) return;
    var agora = performance.now();
    var atraso = Math.max(700 - (agora - t0), liberadoEm ? liberadoEm + 250 - agora : 0, 0);
    espera = setTimeout(function () {
      espera = 0;
      if (!ligado && podeComecar()) comecar();
    }, atraso);
  }

  function desligar() {
    clearTimeout(espera);
    espera = 0;
    pausar();
    ligado = false;
    formado = false;
    particulas = [];
    pousados = voando = [];
    tela = pontos = null;
    ponteiro = null;
    wrap.classList.remove("ln-ativo", "ln-formado");
    botao.hidden = true;
  }

  function falhar() {
    srcComFalha = img.currentSrc;
    desligar();
  }

  /* ---------- amostragem ---------- */

  // Reduz pela metade várias vezes para não serrilhar.
  function reduzir(gw, gh) {
    var origem = img, w = img.naturalWidth, h = img.naturalHeight, c, x;
    do {
      w = Math.max(gw, Math.ceil(w / 2));
      h = Math.max(gh, Math.ceil(h / 2));
      c = document.createElement("canvas");
      c.width = w;
      c.height = h;
      x = c.getContext("2d");
      x.imageSmoothingQuality = "high";
      x.drawImage(origem, 0, 0, w, h);
      origem = c;
    } while (w > gw || h > gh);
    return x.getImageData(0, 0, gw, gh).data;
  }

  function amostrar(passo) {
    var gw = Math.max(1, Math.round(largura / passo));
    var gh = Math.max(1, Math.round(altura / passo));
    var d = reduzir(gw, gh), lista = [], i, j, k, r, g, b, lum;
    var cw = largura / gw, ch = altura / gh;
    for (j = 0; j < gh; j++) {
      for (i = 0; i < gw; i++) {
        k = (j * gw + i) * 4;
        if (d[k + 3] < 128) continue;
        r = d[k]; g = d[k + 1]; b = d[k + 2];
        lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
        if (lum < 34) continue;
        // Clareia um pouco: o dígito cobre só parte do seu quadradinho.
        r = Math.min(255, r * 1.2); g = Math.min(255, g * 1.2); b = Math.min(255, b * 1.2);
        lista.push({
          tx: largura * MARGEM + (i + 0.5) * cw,
          ty: altura * MARGEM + (j + 0.5) * ch,
          cor: Math.round(b) << 16 | Math.round(g) << 8 | Math.round(r),
          digito: Math.min(9, Math.floor((lum - 34) / 221 * 10)),
          tam: lum < 128 ? 0 : 1,
          alfa: 0.85 + 0.15 * lum / 255,
          ox: 0, oy: 0,
          fase: Math.random() * 6.283
        });
      }
    }
    return lista;
  }

  // Moldes dos 10 dígitos em um tamanho: só os pixels com tinta, em pares
  // (posição relativa ao centro, cobertura de 0 a 1). Desenhar vira copiar
  // números para um único bloco de pixels, bem mais leve que um drawImage por dígito.
  function criarMoldes(px, w) {
    var lado = Math.ceil(px * 1.2) + 2, meio = lado >> 1, moldes = [], n, k;
    var c = document.createElement("canvas");
    c.width = lado * 10;
    c.height = lado;
    var x = c.getContext("2d");
    x.textAlign = "center";
    x.textBaseline = "middle";
    x.font = "700 " + px + "px " + FONTE;
    for (n = 0; n < 10; n++) x.fillText(DIGITOS.charAt(n), n * lado + meio, meio);
    var d = x.getImageData(0, 0, c.width, lado).data;
    for (n = 0; n < 10; n++) {
      var pos = [], cob = [];
      for (k = 0; k < lado * lado; k++) {
        var i = k % lado, j = (k - i) / lado, a = d[(j * lado * 10 + n * lado + i) * 4 + 3];
        if (a > 20) { pos.push((j - meio) * w + i - meio); cob.push(a / 255); }
      }
      moldes.push({ pos: new Int32Array(pos), cob: new Float32Array(cob), meio: meio + 1 });
    }
    return moldes;
  }

  function carimbar(molde, x, y, cor, alfa) {
    var w = canvas.width, m = molde.meio;
    x = Math.round(x); y = Math.round(y);
    if (x < m || y < m || x >= w - m || y >= canvas.height - m) return;
    var base = y * w + x, pos = molde.pos, cob = molde.cob, forca = alfa * 255;
    for (var k = 0; k < pos.length; k++) {
      var a = cob[k] * forca | 0, q = base + pos[k];
      // Onde dois dígitos se cruzam, fica o mais opaco.
      if (a > pontos[q] >>> 24) pontos[q] = a << 24 | cor;
    }
  }

  // Lê o logo e monta partículas e moldes para o tamanho atual na tela.
  function preparar() {
    largura = img.clientWidth;
    altura = img.clientHeight;
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    srcUsado = img.currentSrc;

    var passo = Math.max(largura / 125, 2, 2.8 / dpr);
    var teto = window.innerWidth <= 560 ? 8000 : 12000;
    var lista = amostrar(passo);
    while (lista.length > teto) {
      passo *= Math.sqrt(lista.length / teto) * 1.02;
      lista = amostrar(passo);
    }
    if (!lista.length) throw new Error("logo sem pontos");

    var fonte = 1.65 * passo * dpr;
    canvas.width = Math.round(largura * (1 + 2 * MARGEM) * dpr);
    canvas.height = Math.round(altura * (1 + 2 * MARGEM) * dpr);
    tela = ctx.createImageData(canvas.width, canvas.height);
    pontos = new Uint32Array(tela.data.buffer);
    pousados = TAMANHOS.map(function (f) { return criarMoldes(fonte * f, canvas.width); });
    voando = VOO.map(function (f) { return criarMoldes(fonte * f, canvas.width); });
    particulas = lista;
  }

  // Redemoinho: cada dígito sai de um raio maior e gira até o seu lugar.
  function espalhar() {
    var cx = largura * (0.5 + MARGEM), cy = altura * (0.5 + MARGEM);
    var alcance = largura * (1 + 2 * MARGEM);
    fim = 0;
    particulas.forEach(function (p) {
      var dx = p.tx - cx, dy = p.ty - cy;
      p.raio = Math.sqrt(dx * dx + dy * dy);
      p.ang = Math.atan2(dy, dx);
      p.raio0 = alcance * (0.28 + Math.random() * 0.34);
      p.giro = 2.2 + Math.random() * 2.6;
      p.atraso = Math.random() * 600;
      p.dur = 1700 + Math.random() * 800;
      p.ox = p.oy = 0;
      fim = Math.max(fim, p.atraso + p.dur);
    });
    relogio = 0;
    formado = false;
    amplitude = 0.35;
  }

  function comecar() {
    try {
      preparar();
      ligado = true;
      custos = [];
      fraco = false;
      if (movimento.matches) { mostrarFormado(); return; }
      espalhar();
      wrap.classList.remove("ln-formado");
      wrap.classList.add("ln-ativo");
      desenhar(0);
      retomar();
    } catch (e) {
      falhar();
    }
  }

  // Dígitos já no lugar, sem repetir a animação.
  function mostrarFormado() {
    formado = true;
    ponteiro = null;
    amplitude = 0;
    particulas.forEach(function (p) { p.ox = p.oy = 0; });
    interagiuEm = performance.now();
    wrap.classList.add("ln-ativo", "ln-formado");
    botao.hidden = false;
    desenhar(0);
    if (!movimento.matches) retomar();
  }

  /* ---------- desenho ---------- */

  function desenhar(k) {
    var inicio = performance.now();
    var cx = largura * (0.5 + MARGEM), cy = altura * (0.5 + MARGEM);
    var w = largura * (1 + 2 * MARGEM), h = altura * (1 + 2 * MARGEM);
    var borda = w * 0.08;
    var raioMouse = Math.max(40, Math.min(64, largura * 0.16));
    var volta = 1 - Math.pow(0.86, k);
    var surgir = Math.min(1, relogio / 300);
    var passoDigito = Math.floor(relogio / 90);
    var mexendo = 0;

    pontos.fill(0);

    for (var i = 0; i < particulas.length; i++) {
      var p = particulas[i];
      var t = formado ? 1 : Math.max(0, Math.min(1, (relogio - p.atraso) / p.dur));
      var x = p.tx, y = p.ty, resto = 0;

      if (t < 1) {
        resto = (1 - t) * (1 - t) * (1 - t);
        var r = p.raio + (p.raio0 - p.raio) * resto;
        var a = p.ang + p.giro * resto;
        x = cx + Math.cos(a) * r;
        y = cy + Math.sin(a) * r;
      } else if (amplitude) {
        x += Math.sin(relogio * 0.002 + p.fase) * amplitude;
        y += Math.cos(relogio * 0.0017 + p.fase) * amplitude;
      }

      // Mouse ou dedo afastam os dígitos próximos; depois eles voltam.
      var ax = 0, ay = 0;
      if (ponteiro) {
        var dx = x - ponteiro.x, dy = y - ponteiro.y, d2 = dx * dx + dy * dy;
        if (d2 < raioMouse * raioMouse && d2 > 0.01) {
          var d = Math.sqrt(d2), f = (raioMouse - d) / d;
          ax = dx * f;
          ay = dy * f;
        }
      }
      var mx = (ax - p.ox) * volta, my = (ay - p.oy) * volta;
      p.ox += mx;
      p.oy += my;
      mexendo = Math.max(mexendo, Math.abs(mx), Math.abs(my));
      x += p.ox;
      y += p.oy;

      var alfa = p.alfa;
      if (t < 1) {
        alfa *= surgir * Math.max(0, Math.min(1, Math.min(x, y, w - x, h - y) / borda));
        if (alfa <= 0.02) continue;
      }

      if (t < 0.97) {
        var n = (p.digito + passoDigito + i) % 10;
        var v = voando[Math.min(VOO.length - 1, Math.floor((1 - resto) * VOO.length))];
        carimbar(v[n], x * dpr, y * dpr, p.cor, alfa);
      } else {
        carimbar(pousados[p.tam][p.digito], x * dpr, y * dpr, p.cor, alfa);
      }
    }
    ctx.putImageData(tela, 0, 0);

    // Mede só os quadros já formados: em voo os dígitos são maiores e custam mais.
    if (k && formado && custos.length < 30) {
      custos.push(performance.now() - inicio);
      if (custos.length === 30) {
        fraco = custos.slice().sort(function (a, b) { return a - b; })[15] > 12;
      }
    }
    return mexendo;
  }

  function quadro(agora) {
    quadroId = requestAnimationFrame(quadro);
    var passado = ultimo ? agora - ultimo : 16.7;
    // Já formado e sem ninguém mexendo: ~30 quadros por segundo bastam.
    if (formado && ultimo && agora - interagiuEm > 600 && passado < 29) return;
    ultimo = agora;
    var dt = Math.max(0, Math.min(passado, 100));
    relogio += dt;

    try {
      if (!formado && relogio >= fim) {
        formado = true;
        interagiuEm = agora;
        wrap.classList.add("ln-formado");
        botao.hidden = false;
      }
      if (formado) {
        var alvo = fraco || movimento.matches || agora - interagiuEm > OCIOSO ? 0 : 0.35;
        amplitude += (alvo - amplitude) * (1 - Math.pow(0.9, dt / 16.7));
        if (!alvo && amplitude < 0.02) amplitude = 0;
      }
      var mexendo = desenhar(dt / 16.7);
      // Tudo parado: desliga o loop até alguém interagir.
      if (formado && !amplitude && mexendo < 0.02) pausar();
    } catch (e) {
      falhar();
    }
  }

  function pausar() {
    if (quadroId) cancelAnimationFrame(quadroId);
    quadroId = 0;
    ultimo = 0;
  }

  function retomar() {
    if (!ligado || quadroId || document.hidden || !naTela || preso()) return;
    quadroId = requestAnimationFrame(quadro);
  }

  /* ---------- interação ---------- */

  function apontar(clientX, clientY) {
    if (!ligado || movimento.matches) return;
    var caixa = wrap.getBoundingClientRect();
    ponteiro = {
      x: clientX - caixa.left + largura * MARGEM,
      y: clientY - caixa.top + altura * MARGEM
    };
    interagiuEm = performance.now();
    retomar();
  }

  function soltar() {
    if (!ligado || !ponteiro) return;
    ponteiro = null;
    interagiuEm = performance.now();
    retomar();
  }

  wrap.addEventListener("pointermove", function (e) {
    if (e.pointerType !== "touch") apontar(e.clientX, e.clientY);
  });
  wrap.addEventListener("pointerleave", function (e) {
    if (e.pointerType !== "touch") soltar();
  });
  // Passivos e sem touch-action: arrastar o dedo sobre o logo continua rolando a página.
  function dedo(e) {
    if (e.touches.length) apontar(e.touches[0].clientX, e.touches[0].clientY);
  }
  wrap.addEventListener("touchstart", dedo, { passive: true });
  wrap.addEventListener("touchmove", dedo, { passive: true });
  wrap.addEventListener("touchend", soltar, { passive: true });
  wrap.addEventListener("touchcancel", soltar, { passive: true });

  botao.addEventListener("click", function () {
    if (!ligado) return;
    ponteiro = null;
    espalhar();
    wrap.classList.remove("ln-formado");
    interagiuEm = performance.now();
    retomar();
  });

  /* ---------- mudanças com a página aberta ---------- */

  // client.js troca o src do logo; o admin pode mudar a imagem.
  img.addEventListener("load", function () {
    if (!ligado) { conferir(); return; }
    if (img.currentSrc !== srcUsado) {
      pausar();
      if (img.clientWidth > 0) comecar();
      else desligar();
    }
  });
  img.addEventListener("error", desligar);

  function redimensionar() {
    if (!ligado) { conferir(); return; }
    var w = img.clientWidth, h = img.clientHeight;
    if (!w || !h || img.currentSrc !== srcUsado) return;
    var mesmoDpr = Math.min(window.devicePixelRatio || 1, 2) === dpr;
    if (mesmoDpr && Math.abs(w - largura) < 1 && Math.abs(h - altura) < 1) return;
    // No meio do voo (ex.: a faixa de promoção acabou de abrir): recomeça.
    if (!formado) { pausar(); comecar(); return; }
    try {
      preparar();
      mostrarFormado();
    } catch (e) {
      falhar();
    }
  }
  if (window.ResizeObserver) new ResizeObserver(redimensionar).observe(img);
  else window.addEventListener("resize", redimensionar);

  if (window.IntersectionObserver) {
    new IntersectionObserver(function (entradas) {
      var e = entradas[entradas.length - 1];
      naTela = e.isIntersecting;
      visivel = e.intersectionRatio >= 0.34;
      if (!naTela) pausar();
      else if (ligado) retomar();
      else conferir();
    }, { threshold: [0, 0.35] }).observe(wrap);
  } else {
    visivel = true;
  }

  // O aviso de Ano Novo deixa a página "inert": só anima depois que ele fecha.
  if (window.MutationObserver) {
    new MutationObserver(function () {
      if (preso()) {
        clearTimeout(espera);
        espera = 0;
        pausar();
      } else {
        liberadoEm = performance.now();
        if (ligado) retomar();
        else conferir();
      }
    }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ["inert"] });
  }

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) pausar();
    else if (ligado) retomar();
    else conferir();
  });

  function mudouMovimento() {
    if (!ligado) { conferir(); return; }
    pausar();
    mostrarFormado();
  }
  if (movimento.addEventListener) movimento.addEventListener("change", mudouMovimento);
  else if (movimento.addListener) movimento.addListener(mudouMovimento);

  conferir();
})();
