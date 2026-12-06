// animations.js
// Efeitos leves de interatividade. Pensado para não pesar em celular:
// o brilho do cursor só é criado em telas com mouse (pointer: fine);
// em celular esse bloco nem executa. Respeita prefers-reduced-motion.
(function () {
  "use strict";

  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var isFinePointer = window.matchMedia("(pointer: fine)").matches;

  /* ---------- brilho que segue o cursor (só desktop) ---------- */
  if (isFinePointer && !reduceMotion) {
    var glow = document.createElement("div");
    glow.className = "cursor-glow";
    document.body.appendChild(glow);

    var targetX = window.innerWidth / 2;
    var targetY = window.innerHeight / 2;
    var currentX = targetX;
    var currentY = targetY;
    var raf = null;

    function render() {
      currentX += (targetX - currentX) * 0.18;
      currentY += (targetY - currentY) * 0.18;
      glow.style.transform = "translate3d(" + currentX + "px," + currentY + "px,0)";
      if (Math.abs(targetX - currentX) > 0.5 || Math.abs(targetY - currentY) > 0.5) {
        raf = requestAnimationFrame(render);
      } else {
        raf = null;
      }
    }

    window.addEventListener(
      "mousemove",
      function (e) {
        targetX = e.clientX;
        targetY = e.clientY;
        glow.style.opacity = "1";
        if (!raf) raf = requestAnimationFrame(render);
      },
      { passive: true }
    );

    document.addEventListener("mouseleave", function () {
      glow.style.opacity = "0";
    });
  }

  /* ---------- destaca no menu a seção que está na tela ---------- */
  /* Calcula pela posição na tela: a categoria ativa é a última seção cujo
   * topo já passou de uma linha um pouco abaixo do menu fixo. (Antes usava
   * IntersectionObserver com rootMargin, que alguns navegadores ignoram e
   * acabava acendendo Salgados/Bebidas no lugar de Pizzas.) */
  var catNav = document.querySelector(".cat-nav");
  if (catNav) {
    var clickLock = false;
    var unlockTimer = null;
    var ticking = false;

    function setActive(link) {
      if (!link || link.classList.contains("active")) return;
      catNav.querySelectorAll("a").forEach(function (l) {
        l.classList.remove("active");
      });
      link.classList.add("active");
      // No celular o menu rola de lado: centraliza a categoria ativa.
      if (catNav.scrollWidth > catNav.clientWidth) {
        var left = link.offsetLeft - (catNav.clientWidth - link.offsetWidth) / 2;
        catNav.scrollTo({ left: Math.max(0, left), behavior: reduceMotion ? "auto" : "smooth" });
      }
    }

    function updateActive() {
      ticking = false;
      if (clickLock) return;
      var line = catNav.getBoundingClientRect().bottom + window.innerHeight * 0.25;
      var current = null;
      var lastVisible = null;
      catNav.querySelectorAll('a[href^="#"]').forEach(function (link) {
        var el = document.getElementById(link.getAttribute("href").slice(1));
        if (!el) return;
        var r = el.getBoundingClientRect();
        if (!r.height) return; // seção escondida (sem promoções, etc.)
        lastVisible = link;
        if (r.top <= line) current = link;
      });
      var doc = document.documentElement;
      if (lastVisible && window.innerHeight + window.scrollY >= doc.scrollHeight - 4) current = lastVisible;
      if (current) {
        setActive(current);
      } else {
        catNav.querySelectorAll("a.active").forEach(function (l) { l.classList.remove("active"); });
      }
    }

    // Ao tocar numa categoria, ela fica acesa durante a rolagem até parar.
    function armUnlock() {
      clearTimeout(unlockTimer);
      unlockTimer = setTimeout(function () { clickLock = false; }, 250);
    }

    catNav.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest('a[href^="#"]');
      if (!a) return;
      setActive(a);
      clickLock = true;
      armUnlock();
    });

    window.addEventListener("scroll", function () {
      if (clickLock) { armUnlock(); return; }
      if (!ticking) { ticking = true; requestAnimationFrame(updateActive); }
    }, { passive: true });
    window.addEventListener("resize", updateActive);
    window.addEventListener("load", updateActive);
    setTimeout(updateActive, 800);
    updateActive();
  }
})();
