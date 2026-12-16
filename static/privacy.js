/*
 * Aviso de cookies e medição de visitas.
 *
 * O carrinho e os códigos dos pedidos são necessários para o site funcionar e
 * não dependem desta escolha. O Google Analytics só existe se o servidor
 * informar um código (GA_MEASUREMENT_ID) e só carrega depois do "Aceitar".
 * A página /pedido/<código> não usa este arquivo: o código é secreto.
 */
(() => {
  const GA_ID = document.currentScript?.dataset.ga || "";
  // Com medição, a pergunta é outra: quem só viu o aviso antigo decide de novo.
  const CHOICE_KEY = GA_ID ? "rei_pizzaria_cookies_ga_v1" : "rey_pizzaria_privacy_choice_v1";
  const banner = document.getElementById("privacy-banner");

  // Com o aviso aberto, os atalhos flutuantes somem no celular para não tapar o botão principal.
  function showBanner(visible) {
    if (!banner) return;
    banner.style.display = visible ? "flex" : "none";
    document.documentElement.classList.toggle("aviso-aberto", visible);
  }

  function readChoice() {
    try { return localStorage.getItem(CHOICE_KEY); } catch (_) { return "rejected"; }
  }

  function saveChoice(choice) {
    try { localStorage.setItem(CHOICE_KEY, choice); } catch (_) { /* só não lembra a escolha */ }
    showBanner(false);
    if (choice === "accepted") startAnalytics();
  }

  function startAnalytics() {
    if (!GA_ID || window.gtag) return;
    window.dataLayer = window.dataLayer || [];
    window.gtag = function gtag() { window.dataLayer.push(arguments); };
    window.gtag("js", new Date());
    // Quem volta do acompanhamento traz o código do pedido no referrer: não enviar.
    const referrer = document.referrer.includes("/pedido/") ? `${location.origin}/` : document.referrer;
    window.gtag("config", GA_ID, { page_referrer: referrer, allow_google_signals: false });
    const script = document.createElement("script");
    script.async = true;
    script.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(GA_ID)}`;
    document.head.appendChild(script);
  }

  // Evento simples (ex.: "pedido_enviado"), sem dados pessoais.
  window.reiTrack = (name, params) => { if (window.gtag) window.gtag("event", name, params || {}); };

  document.getElementById("privacy-accept-btn")?.addEventListener("click", () => saveChoice("accepted"));
  document.getElementById("privacy-reject-btn")?.addEventListener("click", () => saveChoice("rejected"));
  document.getElementById("privacy-reset-btn")?.addEventListener("click", () => {
    try { localStorage.removeItem(CHOICE_KEY); } catch (_) { /* ok */ }
    // Apaga os cookies de medição já gravados; a página recarrega sem eles.
    document.cookie.split(";").map((c) => c.split("=")[0].trim()).filter((n) => n.startsWith("_ga")).forEach((n) => {
      document.cookie = `${n}=; Max-Age=0; path=/`;
      document.cookie = `${n}=; Max-Age=0; path=/; domain=.${location.hostname}`;
    });
    location.reload();
  });

  const choice = readChoice();
  if (choice === "accepted") startAnalytics();
  else if (!choice) showBanner(true);
})();
