// natal.js
// Neve caindo devagar sobre as páginas públicas. Só é carregado na época de
// Natal (templates/_natal.html). Pensado para não pesar em celular: poucos
// flocos, ~30 quadros por segundo e parado quando a aba está escondida.
// Nunca recebe toque/clique e respeita prefers-reduced-motion.
(function () {
  "use strict";

  if (document.querySelector(".natal-neve")) return;

  var motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");

  var FRAME_MS = 1000 / 30;
  var MAX_DELTA_MS = 50;
  var AREA_PER_FLAKE = 9500; // px² de tela para cada floco
  var MARGIN = 8; // folga fora da tela, maior que o floco maior

  // Três camadas de profundidade: longe = menor, mais lenta e mais apagada.
  var LAYERS = [
    { share: 0.45, radius: [1.2, 1.9], speed: [12, 18], alpha: [0.4, 0.6], sway: [5, 10] },
    { share: 0.35, radius: [1.9, 3], speed: [18, 27], alpha: [0.55, 0.75], sway: [8, 16] },
    { share: 0.2, radius: [3, 4.4], speed: [27, 38], alpha: [0.7, 0.9], sway: [12, 22] }
  ];

  var canvas = null;
  var ctx = null;
  var sprite = null;
  var flakes = [];
  var width = 0;
  var height = 0;
  var dpr = 0;
  var raf = null;
  var lastTime = 0;

  function between(range) {
    return range[0] + Math.random() * (range[1] - range[0]);
  }

  function pickLayer() {
    var n = Math.random();
    for (var i = 0; i < LAYERS.length - 1; i++) {
      if (n < LAYERS[i].share) return LAYERS[i];
      n -= LAYERS[i].share;
    }
    return LAYERS[LAYERS.length - 1];
  }

  function createFlake(minY, maxY) {
    var layer = pickLayer();
    return {
      x: Math.random() * width,
      y: between([minY, maxY]),
      radius: between(layer.radius),
      speed: between(layer.speed),
      alpha: between(layer.alpha),
      sway: between(layer.sway),
      phase: Math.random() * Math.PI * 2,
      phaseSpeed: (Math.PI * 2) / between([7, 13]), // uma oscilação a cada 7-13 s
      visible: 0 // vai de 0 a 1: o floco novo aparece aos poucos
    };
  }

  function flakeTarget() {
    var max = width < 760 ? 32 : 80;
    return Math.min(max, Math.round((width * height) / AREA_PER_FLAKE));
  }

  // Floco macio desenhado uma única vez; depois é só drawImage.
  function createSprite() {
    var size = 32;
    var half = size / 2;
    var el = document.createElement("canvas");
    el.width = size;
    el.height = size;
    var c = el.getContext("2d");
    var gradient = c.createRadialGradient(half, half, 0, half, half, half);
    gradient.addColorStop(0, "rgba(255,255,255,1)");
    gradient.addColorStop(0.45, "rgba(255,255,255,0.9)");
    gradient.addColorStop(1, "rgba(255,255,255,0)");
    c.fillStyle = gradient;
    c.fillRect(0, 0, size, size);
    return el;
  }

  function draw() {
    ctx.clearRect(0, 0, width, height);
    for (var i = 0; i < flakes.length; i++) {
      var f = flakes[i];
      var size = f.radius * 2.6; // a borda some no degradê, então desenha um pouco maior
      ctx.globalAlpha = f.alpha * f.visible;
      ctx.drawImage(sprite, f.x + Math.sin(f.phase) * f.sway - size / 2, f.y - size / 2, size, size);
    }
    ctx.globalAlpha = 1;
  }

  /* ---------- tamanho da tela ---------- */
  /* No celular a barra de endereço some e volta durante a rolagem e muda a
   * altura toda hora. Com a mesma largura, a altura só cresce (fica a maior já
   * vista), então rolar a página não redimensiona nem apaga o canvas. */
  function measure() {
    var newWidth = document.documentElement.clientWidth || window.innerWidth;
    var newHeight = window.innerHeight;
    var newDpr = Math.min(window.devicePixelRatio || 1, 2);
    if (!newWidth || !newHeight) return;

    var widthChanged = newWidth !== width;
    if (!widthChanged) newHeight = Math.max(newHeight, height);
    if (!widthChanged && newHeight === height && newDpr === dpr) return;

    var oldHeight = height;
    if (widthChanged && width) {
      flakes.forEach(function (f) {
        f.x *= newWidth / width;
        f.y *= newHeight / oldHeight;
      });
    }

    width = newWidth;
    height = newHeight;
    dpr = newDpr;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.height = height + "px"; // fixo em px: a imagem não estica com a barra
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.imageSmoothingQuality = "medium";

    var target = flakeTarget();
    if (flakes.length > target) flakes.length = target;
    // Se só a altura cresceu, os flocos novos entram na faixa que apareceu.
    var minY = widthChanged ? 0 : Math.min(oldHeight, height);
    while (flakes.length < target) flakes.push(createFlake(minY, height));

    // Mudar o tamanho apaga o canvas: redesenha já, sem piscar.
    draw();
  }

  /* ---------- animação ---------- */
  function frame(now) {
    raf = requestAnimationFrame(frame);
    if (!lastTime) lastTime = now;
    var elapsed = now - lastTime;
    // A folga de 4 ms evita pular um quadro a mais em telas de 60 Hz.
    if (elapsed < FRAME_MS - 4) return;
    lastTime = now;

    var dt = Math.min(elapsed, MAX_DELTA_MS) / 1000;
    for (var i = 0; i < flakes.length; i++) {
      var f = flakes[i];
      f.y += f.speed * dt;
      f.phase += f.phaseSpeed * dt;
      if (f.visible < 1) f.visible = Math.min(1, f.visible + dt);
      if (f.y > height + MARGIN) {
        f.y = -MARGIN;
        f.x = Math.random() * width;
      }
    }
    draw();
  }

  function createCanvas() {
    var el = document.createElement("canvas");
    var context = el.getContext && el.getContext("2d");
    if (!context) return false;
    el.className = "natal-neve";
    el.setAttribute("aria-hidden", "true");
    // z-index 90: abaixo do menu fixo (100) e dos modais (200+).
    el.style.cssText =
      "position:fixed;top:0;right:0;bottom:0;left:0;width:100%;height:100%;" +
      "pointer-events:none;z-index:90;opacity:0;transition:opacity 1.5s ease;";
    document.body.appendChild(el);
    canvas = el;
    ctx = context;
    sprite = createSprite();
    return true;
  }

  function start() {
    if (raf || document.hidden || motionQuery.matches) return;
    if (!canvas && !createCanvas()) return;
    measure();
    lastTime = 0; // recomeça a contar daqui: volta de onde parou, sem salto
    void canvas.offsetWidth; // aplica o opacity 0 antes, para a transição rodar
    canvas.style.opacity = "1";
    raf = requestAnimationFrame(frame);
  }

  function stop() {
    if (raf) cancelAnimationFrame(raf);
    raf = null;
  }

  function onMotionChange() {
    if (!motionQuery.matches) {
      start();
      return;
    }
    stop();
    if (canvas) {
      ctx.clearRect(0, 0, width, height);
      canvas.style.opacity = "0";
    }
  }

  if (motionQuery.addEventListener) motionQuery.addEventListener("change", onMotionChange);
  else if (motionQuery.addListener) motionQuery.addListener(onMotionChange); // Safari antigo

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) stop();
    else start();
  });
  // Voltar/avançar do navegador (bfcache): para ao sair e retoma ao voltar.
  window.addEventListener("pagehide", stop);
  window.addEventListener("pageshow", start);
  window.addEventListener("resize", function () {
    if (canvas && !motionQuery.matches) measure();
  });

  start();
})();
