"use strict";
/* ============ Street view helpers (3-shop carousel) ============ */
function dsScrollStreet(dir) {
  const el = document.getElementById("street-view");
  if (!el) return;
  el.scrollBy({ left: (dir < 0 ? -300 : 300), behavior: "smooth" });
}
/* Render a shophouse card background from the 3-shop diorama set by index. */
function dsShopDioramaSrc(index) {
  return "assets/shop-my-" + (((index % 3) + 3) % 3 + 1) + ".png";
}
/* Preserve enter-shop wiring: called from card buttons. */
function dsStreetEnter(shopId) {
  if (typeof dsOpenShop === "function") dsOpenShop(shopId);
}