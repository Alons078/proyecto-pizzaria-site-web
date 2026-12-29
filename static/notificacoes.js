/* Central de avisos dos pedidos deste aparelho (sininho no topo) e avisos
 * com a página fechada (Web Push). Só consulta o servidor enquanto há pedido
 * em andamento e com a aba visível. Usa cart.js e live.js. */
(function () {
  const LIST_KEY = "rey_pizzaria_avisos_v1";
  const OPT_KEY = "rey_pizzaria_avisos_push_v1";
  const TTL_MS = 9 * 60 * 60 * 1000;   // igual aos pedidos guardados
  const MAX_ITEMS = 30;
  const FINAL = ["entregue", "cancelado", "sumiu"];
  const STAFF = cartIsStaffMode();
  const PATH = location.pathname;
  const PAGE_TOKEN = PATH.startsWith("/pedido/") ? decodeURIComponent(PATH.split("/")[2] || "") : "";

  const TEXT = {
    preparando: "Seu pedido está em preparação.",
    em_rota: "Seu pedido saiu para entrega.",
    entregue: "Pedido entregue. Bom apetite!",
    cancelado: "Seu pedido foi cancelado.",
  };
  const textFor = (order) => {
    if (order.stage === "pronto") {
      return order.is_delivery ? "Seu pedido está pronto e já vai sair para entrega." : "Seu pedido está pronto. Pode vir retirar!";
    }
    return TEXT[order.stage] || "";
  };

  /* ---------- lista guardada no aparelho ---------- */

  let memory = { items: [], seen: {} };

  function read() {
    let data = memory;
    try {
      const saved = JSON.parse(localStorage.getItem(LIST_KEY) || "null");
      if (saved && Array.isArray(saved.items) && saved.seen) data = saved;
    } catch (_) { /* sem storage: vale só nesta página */ }
    const limit = Date.now() - TTL_MS;
    data.items = data.items.filter((i) => i.at > limit).slice(0, MAX_ITEMS);
    Object.keys(data.seen).forEach((token) => { if (!(data.seen[token].at > limit)) delete data.seen[token]; });
    return data;
  }

  function write(data) {
    memory = data;
    try { localStorage.setItem(LIST_KEY, JSON.stringify(data)); } catch (_) { /* sem storage */ }
  }

  function add(data, token, order, text, isRead) {
    const key = `${token}|${order.stage}|${text}`;
    if (data.items.some((i) => i.key === key)) return false;
    data.items.unshift({
      key, token, id: order.id, text, at: Date.now(), read: isRead,
      time: String(order.stage_updated_at || "").slice(11, 16),   // hora da loja: não converter
    });
    data.items = data.items.slice(0, MAX_ITEMS);
    return true;
  }

  /* Recebe pedidos (do sininho, de "Meus pedidos" ou do acompanhamento) e
   * registra um aviso a cada mudança de etapa. */
  function ingest(orders) {
    if (STAFF || !Array.isArray(orders)) return;
    const known = new Set(cartOrderTokens().map((o) => o.token));
    const data = read();
    let news = "";
    let changed = false;
    orders.forEach((order) => {
      const token = order && order.token;
      if (!token || !known.has(token)) return;
      const before = data.seen[token];
      if (before && before.stage === order.stage) return;
      changed = true;
      const text = textFor(order);
      if (!before) {
        add(data, token, { ...order, stage: "confirmado", stage_updated_at: order.stage === "confirmado" ? order.stage_updated_at : "" }, "Pedido recebido.", true);
      }
      if (order.stage !== "confirmado" && text) {
        const own = order.stage === "cancelado" && selfCancelled.has(token);
        if (add(data, token, order, text, own) && !own && before) news = `Pedido #${order.id}: ${text}`;
      }
      data.seen[token] = { stage: order.stage, at: Date.now() };
    });
    if (!changed) return;
    write(data);
    paint();
    if (news) toast(news);
    wake();
  }

  const selfCancelled = new Set();

  /* ---------- consulta periódica ---------- */

  let poller = null;
  let loading = false;

  function pollTokens() {
    const seen = read().seen;
    return cartOrderTokens().map((o) => o.token)
      .filter((token) => token !== PAGE_TOKEN && !(seen[token] && FINAL.includes(seen[token].stage)));
  }

  async function refresh() {
    const tokens = pollTokens();
    if (!tokens.length) { stop(); return; }
    if (loading) return;
    loading = true;
    try {
      const res = await fetch("/api/meus-pedidos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tokens }),
        cache: "no-store",
      });
      const body = await res.json();
      if (!res.ok || !body.ok || !Array.isArray(body.orders)) return;
      ingest(body.orders);
      // Pedido que o servidor não conhece mais: para de perguntar por ele.
      const found = new Set(body.orders.map((o) => o.token));
      const data = read();
      tokens.filter((t) => !found.has(t)).forEach((t) => { data.seen[t] = { stage: "sumiu", at: Date.now() }; });
      write(data);
    } finally {
      loading = false;
    }
  }

  function stop() {
    if (poller) { poller.stop(); poller = null; }
  }

  function wake() {
    // Em "Meus pedidos" a própria página consulta e entrega os dados.
    if (STAFF || PATH === "/meus-pedidos" || typeof LiveRefresh === "undefined") return;
    if (!pollTokens().length) { stop(); return; }
    if (poller) return;
    poller = LiveRefresh.every(refresh, 20000);
    poller.tick();
  }

  /* ---------- sininho, painel e aviso rápido ---------- */

  let bell = null;
  let panel = null;
  let toastTimer = null;

  function paint() {
    if (!bell) return;
    const items = read().items;
    const unread = items.filter((i) => !i.read).length;
    const badge = bell.querySelector(".rn-badge");
    badge.textContent = unread > 9 ? "9+" : String(unread);
    badge.hidden = !unread;
    bell.setAttribute("aria-label", unread ? `Avisos dos pedidos (${unread} novos)` : "Avisos dos pedidos");
    if (panel && !panel.hidden) renderPanel();
  }

  function renderPanel() {
    const list = panel.querySelector(".rn-list");
    list.innerHTML = "";
    const items = read().items;
    if (!items.length) {
      const empty = document.createElement("li");
      empty.className = "rn-empty";
      empty.textContent = "Nenhum aviso ainda. Quando você fizer um pedido, cada etapa aparece aqui.";
      list.appendChild(empty);
      return;
    }
    items.forEach((item) => {
      const li = document.createElement("li");
      if (!item.read) li.className = "is-new";
      const link = document.createElement("a");
      link.href = `/pedido/${encodeURIComponent(item.token)}`;
      const title = document.createElement("strong");
      title.textContent = `Pedido #${item.id}${item.time ? ` · ${item.time}` : ""}`;
      const text = document.createElement("span");
      text.textContent = item.text;
      link.append(title, text);
      li.appendChild(link);
      list.appendChild(li);
    });
  }

  function openPanel() {
    const rect = bell.getBoundingClientRect();
    panel.style.top = `${Math.max(8, Math.min(rect.bottom + 8, window.innerHeight * 0.4))}px`;
    panel.hidden = false;
    bell.setAttribute("aria-expanded", "true");
    renderPanel();
    const data = read();
    data.items.forEach((i) => { i.read = true; });
    write(data);
    const badge = bell.querySelector(".rn-badge");
    badge.hidden = true;
    bell.setAttribute("aria-label", "Avisos dos pedidos");
    panel.focus();
  }

  function closePanel(focusBell) {
    if (!panel || panel.hidden) return;
    panel.hidden = true;
    bell.setAttribute("aria-expanded", "false");
    if (focusBell) bell.focus();
  }

  function toast(message) {
    let el = document.querySelector(".rn-toast");
    if (!el) {
      el = document.createElement("div");
      el.className = "rn-toast";
      el.setAttribute("role", "status");
      document.body.appendChild(el);
    }
    el.textContent = `🔔 ${message}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.remove(), 6000);
  }

  function mount() {
    const header = document.querySelector("header.top");
    if (!header) return;
    bell = document.createElement("button");
    bell.type = "button";
    bell.className = "rn-bell";
    bell.setAttribute("aria-expanded", "false");
    bell.setAttribute("aria-controls", "rn-panel");
    bell.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 17V11a6 6 0 0 1 12 0v6l2 2H4l2-2z"></path><path d="M10 21a2.2 2.2 0 0 0 4 0"></path></svg><span class="rn-badge" hidden></span>`;
    header.appendChild(bell);

    panel = document.createElement("div");
    panel.id = "rn-panel";
    panel.className = "rn-panel";
    panel.hidden = true;
    panel.tabIndex = -1;
    panel.setAttribute("role", "region");
    panel.setAttribute("aria-label", "Avisos dos pedidos");
    panel.innerHTML = `<h2>Avisos</h2><ul class="rn-list"></ul>`;
    document.body.appendChild(panel);

    bell.addEventListener("click", () => (panel.hidden ? openPanel() : closePanel(false)));
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closePanel(true); });
    document.addEventListener("click", (e) => {
      if (!panel.contains(e.target) && !bell.contains(e.target)) closePanel(false);
    });
    paint();
  }

  /* ---------- avisos com a página fechada (Web Push) ---------- */

  const IS_IOS = /iphone|ipad|ipod/i.test(navigator.userAgent) || (/macintosh/i.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  const isStandalone = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  const supported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

  let accepted = false;   // aceitou nesta página (vale mesmo sem localStorage)

  /* "ios" | "unsupported" | "denied" | "ask" | "granted" (ativado neste aparelho) */
  function pushState() {
    if (IS_IOS && !isStandalone()) return "ios";
    if (!supported()) return "unsupported";
    if (Notification.permission === "denied") return "denied";
    return Notification.permission === "granted" && (accepted || cartFlag(OPT_KEY)) ? "granted" : "ask";
  }

  function keyBytes(b64) {
    const pad = "=".repeat((4 - (b64.length % 4)) % 4);
    const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  }

  /* O registro do entregador usa o escopo "/": só vale o que termina em /pedido/. */
  async function customerRegistration() {
    const reg = await navigator.serviceWorker.getRegistration("/pedido/");
    return reg && reg.scope.endsWith("/pedido/") ? reg : null;
  }

  function activated(reg) {
    if (reg.active) return Promise.resolve();
    const worker = reg.installing || reg.waiting;
    return new Promise((resolve, reject) => {
      if (!worker) { reject(new Error("sem service worker")); return; }
      const check = () => {
        if (worker.state === "activated") resolve();
        else if (worker.state === "redundant") reject(new Error("service worker recusado"));
      };
      worker.addEventListener("statechange", check);
      check();
    });
  }

  async function post(url, body) {
    return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), keepalive: true });
  }

  /* Inscrição deste aparelho no navegador. Chamadas ao mesmo tempo dividem a mesma. */
  let preparing = null;
  function deviceSubscription() {
    preparing = preparing || createSubscription().finally(() => { preparing = null; });
    return preparing;
  }

  async function createSubscription() {
    const info = await (await fetch("/api/push/key", { cache: "no-store" })).json();
    if (!info.ok || !info.enabled) throw new Error("Os avisos não estão disponíveis agora.");
    const reg = await navigator.serviceWorker.register("/cliente-sw.js", { scope: "/pedido/" });
    await activated(reg);
    const key = keyBytes(info.key);
    let sub = await reg.pushManager.getSubscription();
    if (sub && sub.options && sub.options.applicationServerKey) {
      const current = new Uint8Array(sub.options.applicationServerKey);
      if (current.length !== key.length || current.some((b, i) => b !== key[i])) {
        await sub.unsubscribe();   // a chave do servidor mudou
        sub = null;
      }
    }
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
    return sub;
  }

  async function subscribe(token) {
    const sub = await deviceSubscription();
    const res = await post(`/api/pedido/${encodeURIComponent(token)}/push/subscribe`, sub.toJSON());
    if (!res.ok) throw new Error("O servidor não aceitou a ativação.");
  }

  /* Só chamar direto do toque do cliente: a permissão é pedida antes de tudo. */
  async function enable(token) {
    const permission = Notification.permission === "default"
      ? await Notification.requestPermission()
      : Notification.permission;
    if (permission !== "granted") return pushState();
    await subscribe(token);
    cartFlag(OPT_KEY, true);
    return "granted";
  }

  /* Antes do pedido existir: pede a permissão, guarda a escolha e já prepara o
   * aparelho. O pedido é ligado depois, em autoSubscribe. Chamar direto do toque. */
  async function allow() {
    const permission = Notification.permission === "default"
      ? await Notification.requestPermission()
      : Notification.permission;
    if (permission !== "granted") return pushState();
    accepted = true;
    cartFlag(OPT_KEY, true);
    deviceSubscription().catch((error) => console.warn(error));
    return "granted";
  }

  async function disable(token) {
    accepted = false;
    cartFlag(OPT_KEY, false);
    const reg = await customerRegistration();
    const sub = reg && await reg.pushManager.getSubscription();
    if (!sub) return;
    const tokens = new Set([token, ...pollTokens()]);
    await Promise.all([...tokens].filter(Boolean).map((t) =>
      post(`/api/pedido/${encodeURIComponent(t)}/push/unsubscribe`, { endpoint: sub.endpoint }).catch(() => {})));
    await sub.unsubscribe();
  }

  /* Nunca falha; termina quando o servidor já tem (ou não terá) este aparelho. */
  async function autoSubscribe(token) {
    if (STAFF || pushState() !== "granted") return;
    try { await subscribe(token); } catch (error) { console.warn(error); }
  }

  window.ReiAvisos = {
    ingest, wake, pushState, allow, enable, disable, subscribe, autoSubscribe,
    selfCancel: (token, done = true) => (done ? selfCancelled.add(token) : selfCancelled.delete(token)),
  };

  if (STAFF) return;
  mount();
  window.addEventListener("storage", (e) => {
    if (e.key === LIST_KEY) paint();
    if (e.key === CART_ORDERS_KEY) wake();
  });
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.addEventListener("message", (e) => {
      if (!e.data || e.data.type !== "pedido-status") return;
      window.dispatchEvent(new Event("rei:pedido-status"));
      if (poller) poller.tick(); else wake();
    });
    navigator.serviceWorker.startMessages?.();
  }
  wake();
})();
