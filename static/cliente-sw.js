/* Service worker do CLIENTE: mostra o status do pedido (em preparação, pronto,
 * saiu para entrega...) mesmo com o site fechado. Registrado no escopo
 * /pedido/, separado do entregador. Sem cache e sem interceptar nada. */

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

const CUSTOMER_PATHS = /^\/($|pedido\/|meus-pedidos|carrinho|produto\/|promocao\/)/;

self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (_) { /* aviso sem dados */ }

  event.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const visible = wins.some((w) =>
      w.visibilityState === "visible" && CUSTOMER_PATHS.test(new URL(w.url).pathname));
    wins.forEach((w) => w.postMessage({ type: "pedido-status", order_id: data.order_id, stage: data.stage }));

    // Sempre mostra algo: o iOS pode cancelar a inscrição de um push "mudo".
    await self.registration.showNotification(data.title || "Rei Pizzaria", {
      body: data.body || "O status do seu pedido mudou.",
      tag: `pedido-status-${data.order_id || "x"}`,
      renotify: true,
      silent: visible,
      icon: "/static/favicon-96.png",
      badge: "/static/favicon-96.png",
      data: { url: data.url },
    });
  })());
});

/* Só abre páginas de pedido deste mesmo site. */
function orderUrl(value) {
  try {
    const url = new URL(value, self.location.origin);
    if (url.origin === self.location.origin && url.pathname.startsWith("/pedido/")) return url;
  } catch (_) { /* endereço inválido */ }
  return null;
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = orderUrl(event.notification.data && event.notification.data.url);
  if (!url) return;
  event.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const existing = wins.find((w) => new URL(w.url).pathname === url.pathname);
    if (existing) { await existing.focus(); return; }
    await self.clients.openWindow(url.href);
  })());
});
