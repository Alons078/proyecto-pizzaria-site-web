// Tema de Ano Novo 2027: enfeites, aviso de boas-vindas, fogos.
(function () {
  "use strict";
  var parado = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  function el(tag, cls, html) {
    var e = document.createElement(tag);
    e.className = cls;
    if (html) e.innerHTML = html;
    return e;
  }

  function fogos(pai, intervalo) {
    var papel = [];
    if (parado) return function () {};
    var c = el("canvas", "an-ceu"), x = c.getContext("2d"), p = [], ultimo = 0, vivo = true;
    var antes = 0;
    var cores = ["#ffd34d", "#fff6c9", "#ff5a7a", "#5ad1ff", "#b88cff"];
    c.setAttribute("aria-hidden", "true");
    pai.appendChild(c);
    function quadro(t) {
      if (!vivo) return;
      requestAnimationFrame(quadro);
      if (antes && t - antes < 29) return;
      var k = antes ? Math.min((t - antes) / 16.7, 3) : 1;
      antes = t;
      if (c.width !== innerWidth || c.height !== innerHeight) { c.width = innerWidth; c.height = innerHeight; }
      x.clearRect(0, 0, c.width, c.height);
      if (t - ultimo > intervalo) {
        ultimo = t;
        var cx = Math.random() * c.width, cy = c.height * (0.08 + Math.random() * 0.45), cor = cores[Math.random() * cores.length | 0];
        for (var i = 0; i < 36; i++) {
          var a = i / 36 * 6.283, v = 1 + Math.random() * 2.2;
          p.push({ x: cx, y: cy, vx: Math.cos(a) * v, vy: Math.sin(a) * v, vida: 1, cor: cor });
        }
      }
      p = p.filter(function (q) { return q.vida > 0; });
      while (papel.length < (innerWidth < 760 ? 24 : 60)) papel.push({ x: Math.random() * c.width, y: Math.random() * c.height, v: 0.5 + Math.random(), g: Math.random() * 6.283, cor: cores[Math.random() * cores.length | 0] });
      papel.forEach(function (f) {
        f.y += f.v * k; f.g += 0.04 * k;
        if (f.y > c.height) { f.y = -8; f.x = Math.random() * c.width; }
        x.save(); x.translate(f.x + Math.sin(f.g) * 12, f.y); x.rotate(f.g);
        x.globalAlpha = 0.85; x.fillStyle = f.cor; x.fillRect(-4, -2, 8, 4); x.restore();
      });
      p.forEach(function (q) {
        q.x += q.vx * k; q.y += q.vy * k; q.vy += 0.025 * k; q.vx *= Math.pow(0.985, k); q.vida -= 0.014 * k;
        x.globalAlpha = Math.max(q.vida, 0); x.fillStyle = q.cor;
        x.beginPath(); x.arc(q.x, q.y, 2.2, 0, 6.283); x.fill();
      });
    }
    requestAnimationFrame(quadro);
    return function () { vivo = false; c.remove(); };
  }

  document.body.classList.add("anonovo");
  ["logo-big", "brand-logo"].forEach(function (id) {
    var img = document.getElementById(id);
    if (!img) return;
    var w = img.parentNode;
    if (!w.classList.contains("logo-wrap")) {
      w = el("span", "logo-wrap");
      img.parentNode.insertBefore(w, img);
      w.appendChild(img);
    }
    w.classList.add("an-chapeu");
  });
    var logo = document.getElementById("logo-big");
  if (!logo) { fogos(document.body, 4500); return; }
  try { if (sessionStorage.getItem("an2027")) { fogos(document.body, 4500); return; } } catch (e) {}
  var fundo = el("div", "an-fundo",
    '<div class="an-caixa" role="dialog" aria-modal="true" aria-label="Feliz 2027"><img alt="Rei Pizzaria">' +
    "<h2>Feliz Ano Novo</h2><b>2027</b><p>A Rei Pizzaria deseja a todos os seus clientes um ano cheio de alegria, saúde e muita pizza! 🍕🥂</p>" +
    '<button class="an-ok">Ver cardápio 🎆</button></div>');
  fundo.querySelector("img").src = logo.src;
  document.body.appendChild(fundo);
  var fora = [].filter.call(document.body.children, function (n) { return n !== fundo && !n.inert; });
  fora.forEach(function (n) { n.inert = true; });
  document.documentElement.style.overflow = "hidden";
  var fim = fogos(fundo, 700);
  function fechar() {
    fim(); fundo.remove();
    fora.forEach(function (n) { n.inert = false; });
    document.documentElement.style.overflow = "";
    document.removeEventListener("keydown", tecla);
    fogos(document.body, 4500);
    try { sessionStorage.setItem("an2027", "1"); } catch (e) {}
  }
  function tecla(e) { if (e.key === "Escape") fechar(); }
  document.addEventListener("keydown", tecla);
  fundo.querySelector(".an-ok").focus();
  fundo.querySelector(".an-ok").onclick = fechar;
})();
