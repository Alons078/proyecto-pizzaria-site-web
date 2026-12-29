/* Página de acompanhamento do pedido (cliente): barra com as etapas
 * Pedido confirmado -> Pedido pronto -> Pedido em rota. Atualiza sozinha. */

const TOKEN = decodeURIComponent(window.location.pathname.split("/").filter(Boolean).pop() || "");
let poller = null;
let lastSignature = "";
let lastStage = null;

function escapeHTML(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#039;");
}

function formatPrice(value) {
  return `R$ ${Number(value || 0).toFixed(2).replace(".", ",")}`;
}

function stepsFor(order) {
  return order.is_delivery
    ? [
        { key: "confirmado", label: "Pedido confirmado" },
        { key: "preparando", label: "Em preparação" },
        { key: "pronto", label: "Pedido pronto" },
        { key: "em_rota", label: "Pedido em rota" },
      ]
    : [
        { key: "confirmado", label: "Pedido confirmado" },
        { key: "preparando", label: "Em preparação" },
        { key: "pronto", label: "Pronto para retirada" },
      ];
}

function headline(order) {
  if (order.stage === "confirmado") return "Pedido confirmado! Aguardando a cozinha começar.";
  if (order.stage === "preparando") return "Em preparação! Estamos fazendo o seu pedido.";
  if (order.stage === "pronto") return order.is_delivery ? "Pedido pronto! Já já sai para entrega." : "Pedido pronto! Pode vir retirar.";
  if (order.stage === "em_rota") return "Pedido em rota! Está a caminho.";
  if (order.stage === "cancelado") return "Este pedido foi cancelado. Qualquer dúvida, fale com a pizzaria.";
  return "Pedido entregue. Bom apetite! 🍕";
}

function render(order) {
  const steps = stepsFor(order);
  const cancelled = order.stage === "cancelado";
  const delivered = order.stage === "entregue" || cancelled;
  const current = delivered ? steps.length : steps.findIndex((s) => s.key === order.stage);
  document.getElementById("t-title").textContent = `Pedido #${order.id}`;

  const bar = `<ol class="stage-bar stage-bar-big">${steps.map((step, i) => `
    <li class="stage-step${i < current ? " is-done" : ""}${i === current ? " is-current" : ""}">
      <span class="stage-dot">${i < current ? "✓" : i + 1}</span>
      <span class="stage-label">${escapeHTML(step.label)}</span>
    </li>`).join("")}</ol>`;

  const items = (order.items || []).map((it) =>
    `<li>${escapeHTML(it.qty)}x ${escapeHTML(it.name)}</li>`).join("");

  document.getElementById("t-content").innerHTML = `
    <div class="track-headline">${escapeHTML(headline(order))}</div>
    ${cancelled ? "" : bar}`;
  // Embaixo do cartão de avisos, que fica logo depois da etapa.
  document.getElementById("t-details").innerHTML = `
    <div class="track-summary">
      <h3>Resumo</h3>
      <ul>${items}</ul>
      <p><strong>Total: ${formatPrice(order.total)}</strong></p>
      <p class="field-hint">Esta página atualiza sozinha. Não precisa recarregar.</p>
    </div>
    ${order.can_cancel
      ? `<div class="cancel-box"><button type="button" class="delete-item-btn" id="cancel-order-btn">Cancelar pedido</button><p class="field-hint">Você pode cancelar enquanto a cozinha não começou a preparar.</p></div>`
      : (!delivered ? `<p class="field-hint">A cozinha já começou o preparo, então não dá mais para cancelar por aqui. Se precisar, fale com a pizzaria.</p>` : "")}
    <p class="product-warning" id="cancel-msg" style="display:none;"></p>`;

  const cancelBtn = document.getElementById("cancel-order-btn");
  if (cancelBtn) cancelBtn.addEventListener("click", cancelOrder);

  // Título da aba com a etapa atual + vibração leve quando muda de etapa.
  document.title = `${headline(order).replace(/[!.]$/, "")} · Rei Pizzaria`;
  const advanced = lastStage !== null && lastStage !== order.stage;
  if (advanced && navigator.vibrate) navigator.vibrate([200, 100, 200]);
  // Dá um "pulinho" na bolinha da etapa nova, pra chamar atenção de que o
  // pedido avançou (só quando já tínhamos uma etapa anterior pra comparar).
  if (advanced && !cancelled) {
    const currentDot = document.querySelector(".stage-step.is-current .stage-dot");
    if (currentDot) currentDot.classList.add("is-popping");
  }
  lastStage = order.stage;

  window.ReiAvisos?.ingest([{ ...order, token: TOKEN }]);
  renderExtras(order, delivered);

  if (delivered) {
    if (poller) { poller.stop(); poller = null; }
  }
}

async function cancelOrder() {
  if (!window.confirm("Cancelar este pedido? Não dá para desfazer.")) return;
  const btn = document.getElementById("cancel-order-btn");
  if (btn) btn.disabled = true;
  window.ReiAvisos?.selfCancel(TOKEN);
  try {
    const res = await fetch(`/api/pedido/${encodeURIComponent(TOKEN)}/cancelar`, { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
      window.ReiAvisos?.selfCancel(TOKEN, false);
      const msg = document.getElementById("cancel-msg");
      if (msg) { msg.textContent = data.error || "Não foi possível cancelar."; msg.style.display = "block"; }
    }
  } catch (error) {
    console.error(error);
  }
  lastSignature = "";
  load();
}

async function load() {
  try {
    const res = await fetch(`/api/pedido/${encodeURIComponent(TOKEN)}`, { cache: "no-store" });
    if (res.status === 404) {
      if (poller) { poller.stop(); poller = null; }
      document.getElementById("t-content").innerHTML = `<p class="product-warning">Pedido não encontrado. Confira o link.</p>`;
      document.getElementById("t-details").innerHTML = "";
      document.getElementById("t-extra").hidden = true;
      document.getElementById("t-note").hidden = true;
      return;
    }
    const data = await res.json();
    if (!data.ok) return;
    const signature = JSON.stringify(data.order);
    if (signature === lastSignature) return;
    lastSignature = signature;
    render(data.order);
  } catch (error) {
    console.error(error);
  }
}

/* ---------- cópia pelo WhatsApp e avisos (ficam fora de #t-content) ---------- */

const WHATSAPP = document.getElementById("t-wa").dataset.whatsapp || "";
let currentOrder = null;
let pushStarted = false;

function renderExtras(order, finished) {
  currentOrder = order;
  document.getElementById("t-wa").hidden = finished || !WHATSAPP;
  document.getElementById("t-push").hidden = finished;
  const note = document.getElementById("t-note");
  note.hidden = finished;
  note.textContent = `Seu pedido foi feito aqui no site. ${order.can_cancel ? "Acompanhe e cancele" : "Acompanhe"} por esta página.`;
  // Aberto pelo ícone na tela de início (iPhone): guarda o pedido neste "app".
  const standalone = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  if (standalone && !cartOrderTokens().some((o) => o.token === TOKEN)) cartRememberOrder(TOKEN);
  if (!finished && !pushStarted) startPush();
}

// Mensagem curta: sem nome, telefone nem endereço.
document.getElementById("t-wa").addEventListener("click", () => {
  if (!currentOrder) return;
  const items = (currentOrder.items || []).map((it) => `• ${it.qty}x ${it.name}`).join("\n");
  const message = `Olá! Fiz o pedido #${currentOrder.id} pelo site.\n\n${items}\n\n`
    + `*Total: ${formatPrice(currentOrder.total)}*\n\nAcompanhar: ${location.origin}/pedido/${TOKEN}`;
  window.open(`https://wa.me/${WHATSAPP}?text=${encodeURIComponent(message)}`, "_blank", "noopener");
});

function setPush(state, detail) {
  const texts = {
    ask: "Receba um aviso no celular quando o pedido mudar de etapa, mesmo com o site fechado.",
    on: "🔔 Avisos ativados neste aparelho.",
    denied: "🔕 As notificações estão bloqueadas. Libere nas configurações do navegador, em Notificações deste site, e recarregue a página.",
    unsupported: "Este navegador não permite avisos com o site fechado. Deixe esta página aberta para acompanhar.",
    ios: "No iPhone/iPad (iOS 16.4 ou mais novo): toque em Compartilhar → Adicionar à Tela de Início, abra pelo ícone e ative os avisos.",
    wait: "Ativando…",
    error: `⚠️ Não foi possível ativar os avisos. ${detail || ""}`,
  };
  document.getElementById("t-push-text").textContent = texts[state] || "";
  const btn = document.getElementById("t-push-btn");
  const labels = { ask: "Ativar avisos", on: "Desativar", error: "Tentar de novo" };
  btn.hidden = !labels[state];
  btn.textContent = labels[state] || "";
  btn.classList.toggle("is-primary", state !== "on");
  btn.dataset.state = state;
}

async function startPush() {
  if (!window.ReiAvisos) return;
  pushStarted = true;
  const state = ReiAvisos.pushState();
  if (state !== "granted") { setPush(state); return; }
  setPush("wait");
  try {
    await ReiAvisos.subscribe(TOKEN);
    setPush("on");
  } catch (error) {
    console.warn(error);
    setPush("error", error && error.message);
  }
}

document.getElementById("t-push-btn").addEventListener("click", async (event) => {
  const turnOff = event.currentTarget.dataset.state === "on";
  event.currentTarget.disabled = true;
  const btn = event.currentTarget;
  try {
    if (turnOff) {
      await ReiAvisos.disable(TOKEN);
      setPush("ask");
    } else {
      // enable() pede a permissão antes de qualquer espera (exigência do iOS).
      const state = await ReiAvisos.enable(TOKEN);
      setPush(state === "granted" ? "on" : state);
    }
  } catch (error) {
    console.warn(error);
    setPush("error", error && error.message);
  } finally {
    btn.disabled = false;
  }
});

window.addEventListener("rei:pedido-status", () => { load(); });

load();
poller = LiveRefresh.every(load, 10000);
