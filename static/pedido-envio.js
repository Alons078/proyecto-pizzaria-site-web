/* Envio do pedido (carrinho, produto e promoção).
 * 0) pergunta se o cliente quer ser avisado de cada etapa (se ainda não ativou);
 * 1) registra o pedido no site; 2) só com a confirmação do servidor o botão de
 * pedir vira, em dígitos, a pizza escolhida e depois a caixa com o logo
 * (pedido-pixels.js); 3) abre o WhatsApp com uma cópia, na mesma aba; ao
 * voltar, o cliente cai no acompanhamento do pedido.
 * Se o servidor não confirmar, nunca dizemos que o pedido chegou. */
(function () {
  const PIZZA_MS = 700;         // a pizza pronta na tela
  const BOX_MS = 2500;          // a caixa e o aviso, antes do WhatsApp
  const ALERTS_MS = 3000;       // espera extra, no máximo, para ligar os avisos ao pedido
  const TAP_GUARD_MS = 400;     // ignora o segundo toque de um toque duplo
  const WA_WAIT_MS = 1500;      // se a página continuar na tela, mostra os botões
  let busy = false;

  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function openModal() {
    const overlay = document.createElement("div");
    overlay.className = "pe-overlay";
    overlay.innerHTML = `
      <div class="pe-card" role="dialog" aria-modal="true" aria-labelledby="pe-title" tabindex="-1">
        <div class="pe-stage"><div class="pe-spinner" aria-hidden="true"></div></div>
        <div aria-live="polite">
          <h2 class="pe-title" id="pe-title"></h2>
          <p class="pe-text"></p>
          <p class="pe-sub"></p>
        </div>
        <div class="pe-actions"></div>
      </div>`;
    const others = [...document.body.children].filter((el) => !el.inert);
    others.forEach((el) => { el.inert = true; });
    document.body.appendChild(overlay);
    document.documentElement.classList.add("pe-lock");
    const card = overlay.querySelector(".pe-card");
    card.focus();
    const modal = { onEscape: null, allowing: null };
    const onKey = (event) => { if (event.key === "Escape" && !event.defaultPrevented) modal.onEscape?.(); };
    document.addEventListener("keydown", onKey);

    const set = (selector, text) => { overlay.querySelector(selector).textContent = text || ""; };
    return Object.assign(modal, {
      el: overlay,
      title: (t) => set(".pe-title", t),
      text: (t) => set(".pe-text", t),
      sub: (t) => set(".pe-sub", t),
      art(html) { overlay.querySelector(".pe-stage").innerHTML = html; },
      buttons(list) {
        const box = overlay.querySelector(".pe-actions");
        box.innerHTML = "";
        const shownAt = performance.now();
        // Botões (e não links): o endereço do WhatsApp leva os dados do pedido
        // e não pode aparecer nas estatísticas de cliques.
        list.forEach(({ label, primary, onClick }) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = primary ? "pe-btn is-primary" : "pe-btn";
          btn.textContent = label;
          btn.addEventListener("click", () => {
            if (performance.now() - shownAt >= TAP_GUARD_MS) onClick();
          });
          box.appendChild(btn);
        });
        if (box.firstChild) box.firstChild.focus(); else card.focus();
      },
      close() {
        overlay.remove();
        document.removeEventListener("keydown", onKey);
        others.forEach((el) => { el.inert = false; });
        document.documentElement.classList.remove("pe-lock");
      },
    });
  }

  // Cardápio (sabores e fotos) para desenhar a pizza. Sem ele, desenha uma comum.
  const loadMenu = () => Promise.race([
    fetch("/api/data").then((r) => (r.ok ? r.json() : null)).catch(() => null),
    wait(1500).then(() => null),
  ]);

  const sizeLine = (p) => [p.flavors.map((f) => f.name).join(" / "), p.label]
    .filter(Boolean).join(" · ");

  const waUrl = (phone, message) => `https://wa.me/${phone}?text=${encodeURIComponent(message)}`;

  /* O pedido já está no site: tenta o WhatsApp e, na volta, vai ao acompanhamento. */
  function finish({ modal, result, phone, message }) {
    const trackPath = `/pedido/${result.token}`;
    let left = false;       // já saímos para o WhatsApp ou para o acompanhamento
    let wasHidden = false;
    const goTrack = () => location.replace(trackPath);

    document.addEventListener("visibilitychange", () => {
      if (!left) return;
      if (document.hidden) wasHidden = true;
      else if (wasHidden) goTrack();
    });
    window.addEventListener("pageshow", (event) => {
      if (left && event.persisted) goTrack();
    });

    // Sem o código do pedido no endereço (as estatísticas leem a URL).
    try { history.replaceState(null, "", "/meus-pedidos#ultimo"); } catch (_) { /* segue sem */ }

    left = true;
    if (!phone) { location.href = trackPath; return; }
    const openWhats = () => { left = true; wasHidden = false; location.href = waUrl(phone, message); };
    openWhats();

    setTimeout(() => {
      if (document.hidden) return;
      modal.sub("");
      modal.buttons([
        { label: "Ver meu pedido", primary: true, onClick: () => { location.href = trackPath; } },
        { label: "Enviar pelo WhatsApp", onClick: openWhats },
      ]);
    }, WA_WAIT_MS);
  }

  /* Antes de enviar: o cliente quer ser avisado das etapas? Devolve true para
   * seguir com o pedido e false se ele preferiu voltar. Quem já ativou (ou
   * bloqueou no navegador) não é perguntado de novo. */
  function askAlerts(modal, isDelivery) {
    if (cartIsStaffMode()) return Promise.resolve(true);
    const state = window.ReiAvisos?.pushState();
    if (!state || state === "granted" || state === "denied") return Promise.resolve(true);
    return new Promise((resolve) => {
      const answer = (value) => { modal.onEscape = null; resolve(value); };
      const go = () => answer(true);
      modal.onEscape = () => answer(false);
      // O aparelho não faz aviso com a página fechada: explica o que dá para ter.
      const explain = (title, text) => {
        modal.title(title);
        modal.text(text);
        modal.buttons([{ label: "Continuar o pedido", primary: true, onClick: go }]);
      };
      const yes = () => {
        if (state === "ios") {
          // Só depois do pedido: é a página dele que precisa ir para a Tela de Início.
          explain("No iPhone falta um passo",
            "Depois de pedir, abra a página do pedido, toque em Compartilhar e em “Adicionar à Tela de Início”, abra pelo ícone e ative os avisos. Sem isso, avisamos pelo sininho com o site aberto.");
        } else if (state === "unsupported") {
          explain("Avisos pelo sininho 🔔",
            "Neste navegador, avisamos cada etapa pelo sininho enquanto o site estiver aberto.");
        } else {
          modal.text("Toque em “Permitir” no aviso do navegador.");
          modal.buttons([{ label: "Continuar sem avisos", onClick: go }]);
          modal.allowing = window.ReiAvisos.allow().catch(() => {});
          modal.allowing.then(go);
        }
      };
      modal.art(`<div class="pe-icon" aria-hidden="true">🔔</div>`);
      modal.title("Quer ser avisado quando seu pedido estiver pronto?");
      modal.text(isDelivery
        ? "Avisamos cada etapa: em preparação, pronto, saiu para entrega e entregue."
        : "Avisamos cada etapa: em preparação e pronto para retirar.");
      modal.buttons([
        { label: "Sim, quero ser avisado", primary: true, onClick: yes },
        { label: "Agora não", onClick: go },
        { label: "Voltar", onClick: () => answer(false) },
      ]);
    });
  }

  /* cart: linhas do pedido; checkout: dados do formulário; total com taxa;
   * phone: WhatsApp da pizzaria (pode ser ""); logo: logo da loja (pode ser "");
   * button: botão de confirmar;
   * onRegistered: chamado só quando o servidor confirmou o pedido. */
  async function reiEnviarPedido({ cart, checkout, total, phone, logo, button, onRegistered }) {
    if (busy) return;
    busy = true;
    // Antes de abrir a janela: os dígitos saem de onde está o botão.
    const from = button ? button.getBoundingClientRect() : null;
    let menu = null;
    let pixels = null;
    if (button) button.classList.add("is-loading");
    const modal = openModal();

    const release = () => {
      pixels?.destroy();
      modal.close();
      busy = false;
      if (button) { button.classList.remove("is-loading"); button.focus(); }
    };

    async function attempt() {
      modal.art(`<div class="pe-spinner" aria-hidden="true"></div>`);
      modal.title("Enviando seu pedido…");
      modal.text("");
      modal.sub("");
      modal.buttons([]);
      menu = loadMenu();
      const result = await cartRegisterOrder(cart, checkout);
      if (result.ok) await success(result);
      else if (result.kind === "refused") refused(result);
      else uncertain(result);
    }

    async function success(result) {
      window.reiTrack?.("pedido_enviado");
      // Quem aceitou avisos: liga este pedido ao aparelho sem segurar a animação
      // (também se a permissão só for respondida agora).
      const alerts = Promise.resolve(modal.allowing)
        .then(() => window.ReiAvisos?.autoSubscribe(result.token)).catch(() => {});
      if (onRegistered) onRegistered(result);
      window.ReiAvisos?.wake();

      const number = result.orderId ? ` #${result.orderId}` : "";
      const data = await menu;
      // O pedido já foi feito: um erro no desenho não pode impedir o WhatsApp.
      const drawing = async (step) => {
        try { return await step(); } catch (error) {
          console.error("Animação do pedido:", error);
          pixels?.destroy();
          pixels = null;
          modal.art(`<div class="pe-icon" aria-hidden="true">🍕</div>`);
          return false;
        }
      };
      await drawing(async () => {
        pixels = window.reiPixels?.({
          stage: modal.el.querySelector(".pe-stage"), layer: modal.el, from,
          cart, menu: data, logo: logo ? fotoLeve(logo, 640) : "",
        });
        if (!pixels) { modal.art(`<div class="pe-icon" aria-hidden="true">🍕</div>`); return; }
        if (!pixels.pizzas.length) return;
        const extra = pixels.pizzas.length - 3;
        modal.title(pixels.pizzas.length > 1 ? "Suas pizzas estão saindo 🍕" : "Sua pizza está saindo 🍕");
        modal.text(pixels.pizzas.slice(0, 3).map(sizeLine).join("  +  ") + (extra > 0 ? `  (e mais ${extra})` : ""));
        if (await pixels.show("pizzas")) await wait(PIZZA_MS);
      });
      modal.title(`Pedido${number} enviado para a cozinha!`);
      modal.text("Você pode ver o status do seu pedido aqui mesmo no site, em Meus pedidos. Por lá também dá para cancelar.");
      if (phone) modal.sub("Em instantes abrimos o WhatsApp com uma cópia do pedido…");
      await drawing(async () => pixels?.show("box"));
      await wait(BOX_MS);
      // Sair da página no meio cancelaria a inscrição.
      if (window.ReiAvisos?.pushState() === "granted") await Promise.race([alerts, wait(ALERTS_MS)]);
      pixels?.settle();

      const message = cartOrderMessage(cart, total, checkout, {
        intro: `Olá! Acabei de fazer o pedido${number} pelo site.`,
        footer: `Acompanhar: ${location.origin}/pedido/${result.token}`,
      });
      finish({ modal, result, phone, message });
    }

    const back = () => (location.pathname === "/carrinho" ? "Voltar ao carrinho" : "Voltar");

    function refused(result) {
      modal.art(`<div class="pe-icon" aria-hidden="true">✋</div>`);
      modal.title("O pedido não foi feito");
      modal.text(result.error);
      modal.sub("");
      modal.buttons([{ label: back(), primary: true, onClick: release }]);
    }

    function uncertain(result) {
      modal.art(`<div class="pe-icon" aria-hidden="true">⚠️</div>`);
      modal.title("Não conseguimos confirmar se o pedido chegou à cozinha.");
      modal.text("Seu carrinho continua salvo. Tentar de novo não duplica o pedido.");
      modal.sub(result.error);
      const buttons = [{ label: "Tentar de novo", primary: true, onClick: attempt }];
      if (phone) {
        const message = cartOrderMessage(cart, total, checkout, {
          intro: "Olá! O site não confirmou o meu pedido. Pode conferir se chegou? Este é o pedido:",
        });
        buttons.push({
          label: "Enviar pelo WhatsApp",
          onClick: () => window.open(waUrl(phone, message), "_blank", "noopener"),
        });
      }
      buttons.push({ label: "Voltar", onClick: release });
      modal.buttons(buttons);
    }

    if (await askAlerts(modal, checkout.delivery === "Entrega (delivery)")) await attempt();
    else release();
  }

  window.reiEnviarPedido = reiEnviarPedido;
})();
