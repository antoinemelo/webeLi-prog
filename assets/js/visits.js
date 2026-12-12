// Classroom and standalone installations use only bundled workshop resources.
const tecOnline = location.protocol === "https:" &&
  ["webe.li", "www.webe.li", "informatic.li", "www.informatic.li"].includes(location.hostname);

document.addEventListener("DOMContentLoaded", () => {
  if (!tecOnline) {
    document.querySelectorAll("[data-online-only]").forEach(element => { element.hidden = true; });
    return;
  }
  const product = document.body.dataset.app;
  if (!product) return;
  const site = location.hostname;
  const path = location.pathname;
  const key = `trk:${site}:${product}:${path}`;
  if (Date.now() - Number(sessionStorage.getItem(key)) < 90 * 60 * 1000) return;
  sessionStorage.setItem(key, Date.now());
  fetch("https://parapente.world/lab/api/track.php", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    keepalive: true,
    body: JSON.stringify({site, product, path})
  }).catch(() => {});
});
