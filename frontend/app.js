(() => {
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const inr = n => new Intl.NumberFormat('en-IN', {style:'currency', currency:'INR', maximumFractionDigits:0}).format(n);
const store = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };
const S = {user: store('cc_user', null), token: localStorage.getItem('cc_token') || '', cart: {items:[], count:0, subtotal:0, discount:0, total:0, coupon:null},
  products: null, stock: {}, wish: store('cc_wish', []), shop: {cat:'', q:'', sort:'featured', max:''}, idem: null};
const STATES = ['Andhra Pradesh','Assam','Bihar','Chandigarh','Chhattisgarh','Delhi','Goa','Gujarat','Haryana','Himachal Pradesh','Jammu and Kashmir','Jharkhand','Karnataka','Kerala','Madhya Pradesh','Maharashtra','Odisha','Punjab','Rajasthan','Tamil Nadu','Telangana','Uttar Pradesh','Uttarakhand','West Bengal','Other'];
const FLOW = [['CONFIRMED','Placed'],['PACKED','Packed'],['SHIPPED','Shipped'],['OUT_FOR_DELIVERY','Out for delivery'],['DELIVERED','Delivered']];

/* ---------- plumbing ---------- */
async function api(svc, path, {method = 'GET', body, headers = {}} = {}) {
  const h = {'Content-Type': 'application/json', ...headers};
  if (S.token) h.Authorization = 'Bearer ' + S.token;
  let r;
  try { r = await fetch(`/api/${svc}${path}`, {method, headers: h, body: body ? JSON.stringify(body) : undefined}); }
  catch { throw new Error('Cannot reach the server. Check your connection and try again.'); }
  const t = await r.text(); let d = null;
  try { d = t ? JSON.parse(t) : null; } catch { d = t; }
  if (!r.ok) {
    if (r.status === 401 && S.token) logout(true);
    const det = d && d.detail;
    throw new Error(typeof det === 'string' ? det : det && det.message ? det.message : Array.isArray(det) ? 'Please check the details you entered' : 'Something went wrong, please retry');
  }
  return d;
}
let toastT;
function toast(msg) { const t = $('#toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove('show'), 2800); }
const go = h => { location.hash = h; };
const isAdmin = () => S.user && S.user.role === 'admin';
function setSession(token, user) { S.token = token; S.user = user; localStorage.setItem('cc_token', token); localStorage.setItem('cc_user', JSON.stringify(user)); }
function logout(expired) {
  S.token = ''; S.user = null; S.cart = {items:[], count:0, subtotal:0, discount:0, total:0, coupon:null};
  localStorage.removeItem('cc_token'); localStorage.removeItem('cc_user'); head();
  if (expired) { toast('Session ended, please log in again'); go('#/login'); } else { toast('Logged out. Come back soon!'); go('#/'); }
}
async function loadCart() { if (!S.token) return; try { S.cart = await api('cart', '/cart'); } catch {} head(); }
async function loadProducts(force) { if (!S.products || force) S.products = await api('products', '/products'); return S.products; }
async function loadStock() { try { S.stock = await api('inventory', '/stock'); } catch { S.stock = {}; } }
const byId = id => (S.products || []).find(p => p.id === +id);
const wished = id => S.wish.includes(+id);
const off = p => Math.max(0, Math.round(100 - p.price * 100 / p.mrp));
const stars = r => '★★★★★'.slice(0, Math.round(r)) + '☆☆☆☆☆'.slice(0, 5 - Math.round(r));
const when = iso => new Date(iso).toLocaleString('en-IN', {day:'numeric', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit'});

/* ---------- product drawings (no image files needed) ---------- */
function art(p, color) {
  const c = color || (p.colors && p.colors[0] && p.colors[0].h) || '#999';
  const k = '#c7c7cc';
  if (p.category === 'Mobiles') {
    const cam = p.brand === 'Apple'
      ? `<rect x="12" y="12" width="36" height="36" rx="10" fill="rgba(0,0,0,.2)" stroke="${k}" stroke-width="1"/><circle cx="23" cy="23" r="6" fill="#111"/><circle cx="38" cy="23" r="6" fill="#111"/><circle cx="30" cy="38" r="6" fill="#111"/>`
      : p.brand === 'Samsung'
      ? [20, 36, 52].map(y => `<circle cx="21" cy="${y}" r="6" fill="#111" stroke="#fff6" stroke-width="1.5"/>`).join('')
      : `<circle cx="38" cy="34" r="19" fill="rgba(0,0,0,.25)" stroke="${k}" stroke-width="1"/><circle cx="38" cy="34" r="13" fill="#111"/><circle cx="38" cy="34" r="5" fill="#2f3b66"/><circle cx="60" cy="16" r="3.5" fill="#fffa"/>`;
    return `<svg class="art" viewBox="0 0 76 150" role="img" aria-label="${esc(p.name)}"><rect x="3" y="3" width="70" height="144" rx="14" fill="${c}" stroke="${k}" stroke-width="1.5"/>${cam}<rect x="29" y="138" width="18" height="3" rx="1.5" fill="#0005"/></svg>`;
  }
  if (p.category === 'Shoes') return `<svg class="art wide" viewBox="0 0 150 90" role="img" aria-label="${esc(p.name)}"><path d="M8 62C8 40 22 34 36 32L52 16c8 9 20 14 32 14l24 7c16 5 26 14 26 28v9c0 5-4 8-8 8H16c-5 0-8-3-8-8z" fill="${c}" stroke="${k}" stroke-width="1.5" stroke-linejoin="round"/><path d="M8 68h134" stroke="${k}" stroke-width="1.5"/><path d="M60 26l8 8M72 30l8 8M84 33l8 8" stroke="#fff" stroke-width="1.5" stroke-linecap="round"/><path d="M10 74h130v4H10z" fill="#fff" stroke="${k}" stroke-width="1"/></svg>`;
  if (p.category === 'Furniture') return `<svg class="art wide" viewBox="0 0 150 100" role="img" aria-label="${esc(p.name)}"><rect x="22" y="14" width="106" height="46" rx="16" fill="${c}" stroke="${k}" stroke-width="1.5"/><rect x="6" y="40" width="138" height="38" rx="14" fill="${c}" stroke="${k}" stroke-width="1.5"/><path d="M40 20v34M75 20v34M110 20v34" stroke="#fff6" stroke-width="1.5"/><rect x="18" y="78" width="9" height="16" rx="3" fill="${k}"/><rect x="123" y="78" width="9" height="16" rx="3" fill="${k}"/></svg>`;
  return `<svg class="art wide" viewBox="0 0 130 120" role="img" aria-label="${esc(p.name)}"><path d="M26 40h78l7 68c0 4-3 6-7 6H26c-4 0-7-2-7-6z" fill="${c}" stroke="${k}" stroke-width="1.5" stroke-linejoin="round"/><path d="M46 40v-8a19 19 0 0138 0v8" fill="none" stroke="${k}" stroke-width="1.5"/><circle cx="65" cy="78" r="20" fill="#fffef8" stroke="${k}" stroke-width="1.5"/><path d="M65 64l4 9 10 1-7 7 2 10-9-5-9 5 2-10-7-7 10-1z" fill="#f5b800" stroke="${k}" stroke-width="1"/></svg>`;
}
const slug = n => String(n).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
// Photos live in /images/<slug>.png. If one is missing, the drawing above takes its place (see the error handler below).
const pic = (p, id = p.id) => `<img class="pimg" data-pid="${id}" src="/images/${slug(p.name)}.png" alt="${esc(p.name)}" loading="lazy">`;
const artBox = (p, color) => `<a class="art-box" href="#/p/${p.id}" aria-label="${esc(p.name)}">${color ? art(p, color) : pic(p)}${stockSticker(p)}</a>`;
document.addEventListener('error', e => {
  const img = e.target; if (!img.classList || !img.classList.contains('pimg')) return;
  const id = +img.dataset.pid, p = [...(S.products || []), S.cur, ...S.cart.items.map(i => ({...i, id: i.product_id}))].find(x => x && x.id === id);
  if (p) img.outerHTML = art(p);
}, true);
function stockSticker(p) { const q = S.stock[p.id]; return q === undefined ? '' : q === 0 ? '<span class="sticker low">Sold out</span>' : q <= 5 ? `<span class="sticker low">Only ${q} left</span>` : ''; }

function card(p) {
  const q = S.stock[p.id];
  return `<article class="card">${artBox(p)}
  <button class="heart ${wished(p.id) ? 'on' : ''}" data-act="heart" data-id="${p.id}" aria-label="Save ${esc(p.name)} to wishlist">♥</button>
  <div class="info"><div class="brand">${esc(p.brand)}</div><h3><a href="#/p/${p.id}">${esc(p.name)}</a></h3>
  <div class="rate">${stars(p.rating)} <span>${p.rating.toFixed(1)} (${p.reviews.toLocaleString('en-IN')})</span></div>
  <div class="row"><div class="price">${inr(p.price)} <s>${inr(p.mrp)}</s><br><span class="off">${off(p)}% off</span></div>
  <button class="addbtn" data-act="add" data-id="${p.id}" ${q === 0 ? 'disabled' : ''} aria-label="Add ${esc(p.name)} to cart">+</button></div></div></article>`;
}

/* ---------- shell ---------- */
const logo = `<svg viewBox="0 0 36 36" aria-hidden="true"><rect x="1.5" y="1.5" width="33" height="33" rx="9" fill="#d6246e" stroke="#1c1b4d" stroke-width="2.5"/><path d="M7 10h3.5l3.5 12h11l2.5-9H12" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/><circle cx="15" cy="27" r="2.2" fill="#f5b800"/><circle cx="24" cy="27" r="2.2" fill="#f5b800"/></svg>`;
function head() {
  const h = location.hash.split('?')[0], on = x => h.startsWith(x) ? 'on' : '';
  $('#head').innerHTML = `<div class="wrap"><a class="logo" href="#/">${logo}CloudCart</a>
  <nav class="nav" aria-label="Main"><a class="${on('#/shop')}" href="#/shop">Shop</a><a href="#/shop?cat=Mobiles">Mobiles</a><a class="${on('#/wishlist')}" href="#/wishlist">Wishlist${S.wish.length ? ' (' + S.wish.length + ')' : ''}</a><a class="${on('#/orders')}" href="#/orders">Orders</a>${isAdmin() ? `<a class="${on('#/admin')}" href="#/admin">Admin</a>` : ''}</nav>
  <form class="search" data-form="search" role="search"><input name="q" type="search" placeholder="Search phones, atta, sofas..." aria-label="Search products"></form>
  ${S.user ? `<a class="who" href="#/account">Namaste, ${esc(S.user.name.split(' ')[0])}</a><button class="link" data-act="logout">Log out</button>` : '<a class="who" href="#/login">Log in</a>'}
  <a class="cartbtn" href="#/cart">Cart <b>${S.cart.count || 0}</b></a></div>`;
}
function shell() {
  $('#app').innerHTML = `<header class="top" id="head"></header><main id="main" class="wrap"></main>
  <footer><div class="wrap"><span>© CloudCart. All prices in Indian rupees, inclusive of GST.</span><span>Free delivery on every order · Cash on delivery available</span></div></footer>`;
  head();
}
const main = html => { $('#main').innerHTML = html; };
const needLogin = () => { if (S.token) return false; toast('Please log in first'); go('#/login?next=' + encodeURIComponent(location.hash)); return true; };

/* ---------- pages ---------- */
async function home() {
  main('<p style="padding:60px 0">Opening the shutters...</p>');
  await Promise.all([loadProducts(), loadStock()]);
  const phones = S.products.filter(p => p.category === 'Mobiles');
  const hero = ['iPhone 17 Pro', 'OnePlus 13', 'Samsung Galaxy S25 Ultra'].map(n => phones.find(p => p.name === n)).filter(Boolean);
  const cats = ['Mobiles', 'Grocery', 'Shoes', 'Furniture'].map(n => {
    const p = S.products.find(x => x.category === n); return p ? `<a class="cat" href="#/shop?cat=${n}">${pic(p)}<b>${n}</b><br><span class="muted">${S.products.filter(x => x.category === n).length} items</span></a>` : '';
  }).join('');
  const coupons = await api('cart', '/coupons').catch(() => []);
  main(`<div class="hero"><h1>Everything you love.<br>Delivered free.</h1>
  <p>Mobiles, grocery, shoes and furniture. Prices in rupees, GST included. Pay by UPI, card or cash on delivery.</p>
  <div class="ctas"><a class="btn" href="#/shop?cat=Mobiles">Shop mobiles</a><a class="btn alt" href="#/shop">Browse everything</a></div>
  <div class="stage">${hero.map(p => pic(p)).join('')}</div></div>
  <section><h2>Shop by category</h2><div class="cats">${cats}</div></section>
  <section><h2>Latest mobiles</h2><div class="grid">${phones.slice(0, 8).map(card).join('')}</div><p style="margin-top:22px"><a class="btn alt" href="#/shop?cat=Mobiles">All ${phones.length} mobiles</a></p></section>
  <section><h2>Offers</h2><p class="muted">Tap a code to copy it, then paste it in your cart.</p><div class="tickets">${coupons.map(c => `<button class="ticket" data-act="copy" data-code="${esc(c.code)}"><b>${esc(c.code)}</b><br>${esc(c.label)}</button>`).join('')}</div></section>`);
}

async function shop(_, qs) {
  S.shop.cat = qs.get('cat') || '';
  S.shop.q = qs.get('q') || '';
  await Promise.all([loadProducts(), loadStock()]);
  const cats = ['', ...new Set(S.products.map(p => p.category))];
  main(`<section><h1 style="font-size:2.4rem">${S.shop.cat || 'Everything in the bazaar'}</h1>
  <div class="pills" id="pills">${cats.map(c => `<button class="pill ${c === S.shop.cat ? 'on' : ''}" data-act="cat" data-cat="${esc(c)}">${c || 'All'}</button>`).join('')}</div>
  <div class="tools"><input id="q" type="search" placeholder="Search by name or brand" value="${esc(S.shop.q)}" aria-label="Search">
  <select id="sort" aria-label="Sort"><option value="featured">Featured</option><option value="price_asc">Price, low to high</option><option value="price_desc">Price, high to low</option><option value="rating">Best rated</option></select>
  <select id="max" aria-label="Budget"><option value="">Any budget</option><option value="1000">Under ₹1,000</option><option value="10000">Under ₹10,000</option><option value="50000">Under ₹50,000</option><option value="100000">Under ₹1,00,000</option></select></div>
  <div class="grid" id="grid"></div></section>`);
  $('#sort').value = S.shop.sort; $('#max').value = S.shop.max;
  drawGrid();
}
async function drawGrid() {
  const grid = $('#grid'); if (!grid) return;
  const prm = new URLSearchParams({sort: S.shop.sort});
  if (S.shop.cat) prm.set('category', S.shop.cat); if (S.shop.q) prm.set('q', S.shop.q); if (S.shop.max) prm.set('max_price', S.shop.max);
  try {
    const list = await api('products', '/products?' + prm);
    list.forEach(p => { if (!byId(p.id)) S.products.push(p); });
    grid.innerHTML = list.length ? list.map(card).join('') : '<p>Nothing matched. Try fewer words or a bigger budget.</p>';
  } catch (e) { grid.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

async function product([id]) {
  let p; try { p = await api('products', '/products/' + +id); } catch { return main('<section><h2>This product has left the shop</h2><p><a class="btn" href="#/shop">Back to shop</a></p></section>'); }
  S.cur = p; await loadStock(); const q = S.stock[p.id]; let color = p.colors[0] && p.colors[0].h;
  main(`<section><div class="pdp"><div id="pimg">${artBox(p).replace('href="#/p/' + p.id + '"', '')}</div><div>
  <div class="brand hand">${esc(p.brand)}</div><h1 style="font-size:2.3rem">${esc(p.name)}</h1>
  <div class="rate" style="margin:6px 0">${stars(p.rating)} <span>${p.rating.toFixed(1)} from ${p.reviews.toLocaleString('en-IN')} reviews</span></div>
  <p>${esc(p.description)}</p><div class="bigprice">${inr(p.price)} <s class="muted" style="font-size:1.1rem;font-weight:400">${inr(p.mrp)}</s> <span class="off">${off(p)}% off</span></div>
  <div class="muted">Inclusive of all taxes. Free delivery.</div>
  ${p.colors.length > 1 ? `<h3 style="margin-top:18px">Colour</h3><div class="swatches">${p.colors.map((c, i) => `<button class="sw ${i ? '' : 'on'}" data-act="swatch" data-id="${p.id}" data-c="${c.h}" style="background:${c.h}" title="${esc(c.n)}" aria-label="${esc(c.n)}"></button>`).join('')}</div>` : ''}
  <ul class="specs">${p.specs.map(s => `<li>${esc(s)}</li>`).join('')}</ul>
  <p class="hand" style="font-weight:500;color:${q === 0 || q <= 5 ? 'var(--red)' : 'var(--green)'}">${q === 0 ? 'Sold out right now' : q <= 5 ? `Hurry, only ${q} left` : 'In stock'}</p>
  <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:center"><span class="qty"><button data-act="pq" data-d="-1" aria-label="Fewer">−</button><span id="pq">1</span><button data-act="pq" data-d="1" aria-label="More">+</button></span>
  <button class="btn" data-act="add" data-id="${p.id}" data-qty="pq" ${q === 0 ? 'disabled' : ''}>Add to cart</button><button class="btn alt" data-act="buy" data-id="${p.id}" ${q === 0 ? 'disabled' : ''}>Buy now</button>
  <button class="btn alt small" data-act="heart" data-id="${p.id}">${wished(p.id) ? '♥ Saved' : '♡ Save'}</button></div>
  <form data-form="pin" style="margin-top:22px;max-width:320px"><label for="pin">Delivery pincode</label><div style="display:flex;gap:8px"><input id="pin" name="pin" inputmode="numeric" maxlength="6" placeholder="e.g. 411001"><button class="btn small mor">Check</button></div><div id="pinmsg" class="hand" style="margin-top:6px"></div></form>
  </div></div></section>`);
}

function lineHtml(i) {
  return `<div class="line"><div class="art-box">${pic(i, i.product_id)}</div>
  <div><b>${esc(i.name)}</b><div class="muted">${inr(i.price)} each</div><span class="qty" style="margin-top:6px"><button data-act="setq" data-id="${i.product_id}" data-q="${i.qty - 1}" aria-label="Fewer">−</button><span>${i.qty}</span><button data-act="setq" data-id="${i.product_id}" data-q="${i.qty + 1}" aria-label="More">+</button></span></div>
  <div style="text-align:right"><b>${inr(i.line_total)}</b><br><button class="link" data-act="setq" data-id="${i.product_id}" data-q="0">Remove</button></div></div>`;
}
const summaryHtml = c => `<div class="sum"><span>Subtotal</span><span>${inr(c.subtotal)}</span></div>
  ${c.coupon ? `<div class="sum" style="color:var(--green)"><span>Coupon ${esc(c.coupon)}</span><span>− ${inr(c.discount)}</span></div>` : ''}
  <div class="sum"><span>Delivery</span><span>Free</span></div><div class="sum tot"><span>Total</span><span>${inr(c.total)}</span></div><div class="muted" style="font-size:.85rem">GST included in all prices</div>`;

async function cart() {
  if (needLogin()) return;
  await Promise.all([loadCart(), loadProducts()]);
  const coupons = await api('cart', '/coupons').catch(() => []);
  if (!S.cart.items.length) return main('<section><h1 style="font-size:2.4rem">Your cart is empty</h1><p>Add something you like to get started.</p><a class="btn" href="#/shop">Start shopping</a></section>');
  main(`<section><h1 style="font-size:2.4rem">Your cart</h1><div class="split"><div class="panel">${S.cart.items.map(lineHtml).join('')}<p style="margin:12px 0 0"><button class="link" data-act="clear">Empty the cart</button></p></div>
  <div class="panel"><h3>Coupon</h3><form data-form="coupon" style="display:flex;gap:8px;margin-top:8px"><input name="code" placeholder="Enter code" value="${esc(S.cart.coupon || '')}" aria-label="Coupon code"><button class="btn small mor">Apply</button></form>
  <div class="chips">${coupons.map(c => `<button class="chip" data-act="usecode" data-code="${esc(c.code)}" title="${esc(c.label)}">${esc(c.code)}</button>`).join('')}</div>
  ${S.cart.coupon ? '<button class="link" data-act="nocoupon">Remove coupon</button>' : ''}<div id="sum" style="margin-top:12px">${summaryHtml(S.cart)}</div>
  <a class="btn" style="display:block;text-align:center;margin-top:14px" href="#/checkout">Proceed to payment</a></div></div></section>`);
}

async function checkout() {
  if (needLogin()) return;
  await loadCart();
  if (!S.cart.items.length) return go('#/cart');
  if (!S.idem) S.idem = crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2);
  const a = (S.user.addresses || [])[0] || {};
  main(`<section><h1 style="font-size:2.4rem">Checkout</h1><div class="split"><form class="panel" data-form="order" novalidate>
  <h3>Where should we deliver?</h3><div class="two" style="margin-top:10px"><div class="field"><label for="n">Full name</label><input id="n" name="name" required value="${esc(a.name || S.user.name)}"></div>
  <div class="field"><label for="ph">Mobile number</label><input id="ph" name="phone" inputmode="numeric" maxlength="10" placeholder="10 digits" value="${esc(a.phone || S.user.phone || '')}"></div></div>
  <div class="field"><label for="l1">House, street, area</label><input id="l1" name="line1" value="${esc(a.line1 || '')}"></div>
  <div class="two"><div class="field"><label for="ci">City</label><input id="ci" name="city" value="${esc(a.city || '')}"></div><div class="field"><label for="pc">Pincode</label><input id="pc" name="pincode" inputmode="numeric" maxlength="6" value="${esc(a.pincode || '')}"></div></div>
  <div class="field"><label for="st">State</label><select id="st" name="state">${STATES.map(s => `<option ${s === (a.state || 'Maharashtra') ? 'selected' : ''}>${s}</option>`).join('')}</select></div>
  <label style="font-weight:400"><input type="checkbox" name="save" style="width:auto" checked> Save this address for next time</label>
  <h3 style="margin:18px 0 8px">How would you like to pay?</h3><div class="pay">
  <label><input type="radio" name="method" value="UPI" checked> UPI (GPay, PhonePe, Paytm)</label><div class="field" id="f-upi"><input name="upi_id" placeholder="yourname@upi" aria-label="UPI ID"></div>
  <label><input type="radio" name="method" value="CARD"> Debit or credit card</label><div class="field" id="f-card" hidden><input name="card_last4" inputmode="numeric" maxlength="4" placeholder="Last 4 digits of card (demo)" aria-label="Last four digits"></div>
  <label><input type="radio" name="method" value="COD"> Cash on delivery</label></div>
  <p class="err" id="err" role="alert"></p><button class="btn" id="place">Place order for ${inr(S.cart.total)}</button></form>
  <div class="panel"><h3>Order summary</h3>${S.cart.items.map(i => `<div class="sum"><span>${esc(i.name)} × ${i.qty}</span><span>${inr(i.line_total)}</span></div>`).join('')}<hr style="border:0;border-top:1px solid var(--line)">${summaryHtml(S.cart)}</div></div></section>`);
}

async function placeOrder(f) {
  const v = Object.fromEntries(new FormData(f)), btn = $('#place'), err = $('#err'); err.textContent = '';
  const address = {name: v.name.trim(), phone: v.phone.trim(), line1: v.line1.trim(), city: v.city.trim(), state: v.state, pincode: v.pincode.trim()};
  if (!/^[6-9]\d{9}$/.test(address.phone)) return err.textContent = 'Enter a valid 10-digit mobile number';
  if (address.line1.length < 3 || address.city.length < 2 || address.name.length < 2) return err.textContent = 'Please fill in your name, address and city';
  if (!/^[1-9]\d{5}$/.test(address.pincode)) return err.textContent = 'Enter a valid 6-digit pincode';
  if (v.method === 'UPI' && !/^[\w.\-]+@[\w]+$/.test(v.upi_id || '')) return err.textContent = 'Enter your UPI id, like name@okbank';
  if (v.method === 'CARD' && !/^\d{4}$/.test(v.card_last4 || '')) return err.textContent = 'Enter the last 4 digits of your card';
  btn.disabled = true; btn.textContent = 'Placing your order...';
  try {
    const o = await api('orders', '/orders', {method: 'POST', headers: {'Idempotency-Key': S.idem}, body: {address, method: v.method, upi_id: v.upi_id || '', card_last4: v.card_last4 || ''}});
    if (v.save) { S.user = await api('users', '/me', {method: 'PUT', body: {addresses: [address]}}); localStorage.setItem('cc_user', JSON.stringify(S.user)); }
    S.idem = null; S.cart = {items:[], count:0, subtotal:0, discount:0, total:0, coupon:null}; head(); go('#/done/' + o.order_no);
  } catch (e) { err.textContent = e.message; btn.disabled = false; btn.textContent = 'Try again'; }
}

async function done([no]) {
  if (needLogin()) return;
  try {
    const o = await api('orders', '/orders/' + encodeURIComponent(no));
    main(`<section style="text-align:center;padding:40px 0"><div class="stamp">✓</div><h2 style="margin-top:26px">Thank you, ${esc(o.name.split(' ')[0])}</h2>
    <p>Order <b>${esc(o.order_no)}</b> for <b>${inr(o.total)}</b> is confirmed.<br>${o.payment_method === 'COD' ? 'Keep cash ready when it arrives.' : 'Payment received, transaction ' + esc(o.txn_id) + '.'}</p>
    <p class="hand" style="font-size:1.2rem">Expected by ${new Date(Date.now() + 4 * 864e5).toLocaleDateString('en-IN', {weekday: 'long', day: 'numeric', month: 'long'})}</p>
    <a class="btn" href="#/orders">Track my orders</a> <a class="btn alt" href="#/shop">Keep shopping</a></section>`);
  } catch (e) { main(`<section><p class="err">${esc(e.message)}</p></section>`); }
}

const stepsHtml = o => o.status === 'CANCELLED' ? '<span class="tag bad">Cancelled</span>' :
  `<div class="steps">${FLOW.map(([k, l], i) => `<div class="step ${i <= FLOW.findIndex(x => x[0] === o.status) ? 'done' : ''}"><i></i>${l}</div>`).join('')}</div>`;
async function orders() {
  if (needLogin()) return;
  const [list, pays] = await Promise.all([api('orders', '/orders').catch(() => []), api('payments', '/payments').catch(() => [])]);
  main(`<section><h1 style="font-size:2.4rem">My orders</h1>${list.length ? list.map(o => `<div class="panel" style="margin:16px 0"><div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px"><div><b>${esc(o.order_no)}</b><div class="muted">${when(o.created_at)}</div></div><div style="text-align:right"><b>${inr(o.total)}</b><br><span class="tag ${o.payment_status === 'SUCCESS' ? 'ok' : ''}">${esc(o.payment_method)}: ${esc(o.payment_status.replace('_', ' '))}</span></div></div>
  ${stepsHtml(o)}<div class="muted">${o.items.map(i => esc(i.name) + ' × ' + i.qty).join(', ')}</div>
  ${['CONFIRMED', 'PACKED'].includes(o.status) ? `<p><button class="btn alt small" data-act="cancel" data-no="${esc(o.order_no)}">Cancel order</button></p>` : ''}</div>`).join('') : '<p>No orders yet. <a href="#/shop">Go find something nice.</a></p>'}
  <h2 style="margin-top:34px">Payments</h2><div class="panel scroll"><table><tr><th>Transaction</th><th>Order</th><th>Amount</th><th>Status</th><th>Note</th></tr>${pays.map(p => `<tr><td>${esc(p.txn_id)}</td><td>${esc(p.order_ref)}</td><td>${inr(p.amount)}</td><td><span class="tag ${p.status === 'SUCCESS' ? 'ok' : p.status === 'FAILED' ? 'bad' : ''}">${esc(p.status.replace('_', ' '))}</span></td><td>${esc(p.detail)}</td></tr>`).join('') || '<tr><td colspan="5">Nothing yet</td></tr>'}</table></div></section>`);
}

function login(_, qs) {
  const next = qs.get('next') || '#/';
  main(`<section style="max-width:880px;margin:auto"><div class="two" style="gap:26px;align-items:start"><form class="panel" data-form="login" data-next="${esc(next)}"><h2>Welcome back</h2><div class="field" style="margin-top:14px"><label for="e1">Email</label><input id="e1" name="email" type="email" required autocomplete="email"></div>
  <div class="field"><label for="p1">Password</label><input id="p1" name="password" type="password" required autocomplete="current-password"></div><p class="err" role="alert"></p><button class="btn">Log in</button></form>
  <form class="panel" data-form="register" data-next="${esc(next)}"><h2>New here?</h2><div class="field" style="margin-top:14px"><label for="r1">Your name</label><input id="r1" name="name" required autocomplete="name"></div>
  <div class="field"><label for="r2">Email</label><input id="r2" name="email" type="email" required autocomplete="email"></div><div class="field"><label for="r3">Mobile (optional)</label><input id="r3" name="phone" inputmode="numeric" maxlength="10"></div>
  <div class="field"><label for="r4">Password (8+ characters)</label><input id="r4" name="password" type="password" minlength="8" required autocomplete="new-password"></div><p class="err" role="alert"></p><button class="btn mor">Create account</button></form></div></section>`);
}

async function account() {
  if (needLogin()) return;
  const u = S.user; main(`<section style="max-width:560px"><h1 style="font-size:2.4rem">Your account</h1><form class="panel" data-form="profile" style="margin-top:16px">
  <div class="field"><label for="a1">Name</label><input id="a1" name="name" value="${esc(u.name)}"></div><div class="field"><label>Email</label><input value="${esc(u.email)}" disabled></div>
  <div class="field"><label for="a2">Mobile</label><input id="a2" name="phone" inputmode="numeric" maxlength="10" value="${esc(u.phone)}"></div><p class="err" role="alert"></p><button class="btn">Save changes</button></form></section>`);
}

async function wishlist() {
  await Promise.all([loadProducts(), loadStock()]);
  const l = S.products.filter(p => wished(p.id));
  main(`<section><h1 style="font-size:2.4rem">Saved for later</h1>${l.length ? `<div class="grid">${l.map(card).join('')}</div>` : '<p>Tap the heart on anything you like and it lands here.</p>'}</section>`);
}

/* ---------- admin ---------- */
async function admin(rest) {
  if (!isAdmin()) return main('<section><h2>Admins only</h2><p><a href="#/login">Log in as admin</a></p></section>');
  const tab = rest[0] || 'products';
  const tabs = ['products', 'inventory', 'orders'].map(t => `<a class="pill ${t === tab ? 'on' : ''}" href="#/admin/${t}" style="text-decoration:none">${t[0].toUpperCase() + t.slice(1)}</a>`).join('');
  let body = '';
  if (tab === 'products') {
    const l = await loadProducts(true);
    body = `<p><button class="btn small" data-act="newp">Add product</button></p><div class="panel scroll"><table><tr><th>Name</th><th>Category</th><th>Price</th><th></th></tr>${l.map(p => `<tr><td>${esc(p.name)}</td><td>${esc(p.category)}</td><td>${inr(p.price)}</td><td><button class="link" data-act="editp" data-id="${p.id}">Edit</button> · <button class="link" data-act="delp" data-id="${p.id}">Delete</button></td></tr>`).join('')}</table></div>`;
  } else if (tab === 'inventory') {
    const [l] = await Promise.all([loadProducts(true), loadStock()]);
    body = `<div class="panel scroll"><table><tr><th>Product</th><th>In stock</th><th>Add stock</th></tr>${l.map(p => { const q = S.stock[p.id] ?? 0; return `<tr><td>${esc(p.name)}</td><td><span class="tag ${q <= 5 ? 'bad' : 'ok'}">${q}${q <= 5 ? ' low' : ''}</span></td><td><form data-form="restock" data-id="${p.id}" style="display:flex;gap:6px"><input name="qty" type="number" min="1" value="10" style="width:90px"><button class="btn small">Restock</button></form></td></tr>`; }).join('')}</table></div>`;
  } else {
    const l = await api('orders', '/orders?all=true').catch(() => []);
    body = `<div class="panel scroll"><table><tr><th>Order</th><th>Customer</th><th>Total</th><th>Status</th></tr>${l.map(o => `<tr><td>${esc(o.order_no)}</td><td>${esc(o.name)}</td><td>${inr(o.total)}</td><td>${o.status === 'CANCELLED' ? '<span class="tag bad">Cancelled</span>' : `<select data-act="status" data-no="${esc(o.order_no)}">${FLOW.map(([k, lab]) => `<option value="${k}" ${k === o.status ? 'selected' : ''}>${lab}</option>`).join('')}</select>`}</td></tr>`).join('') || '<tr><td colspan="4">No orders yet</td></tr>'}</table></div>`;
  }
  main(`<section><h1 style="font-size:2.4rem">Shop manager</h1><div class="pills">${tabs}</div>${body}</section>
  <dialog id="dlg"><form data-form="product" style="padding:20px"><h3 id="dt">Product</h3><input type="hidden" name="pid">
  <div class="field"><label>Name</label><input name="name" required></div><div class="two"><div class="field"><label>Brand</label><input name="brand"></div><div class="field"><label>Category</label><input name="category" list="cl" required><datalist id="cl"><option>Mobiles<option>Grocery<option>Shoes<option>Furniture</datalist></div></div>
  <div class="two"><div class="field"><label>Price (₹)</label><input name="price" type="number" min="1" required></div><div class="field"><label>MRP (₹)</label><input name="mrp" type="number" min="1" required></div></div>
  <div class="field"><label>Description</label><textarea name="description" rows="2"></textarea></div><div class="field"><label>Colour</label><input name="color" type="color" value="#d6246e" style="height:42px"></div>
  <p class="err" role="alert"></p><button class="btn small">Save</button> <button type="button" class="btn alt small" data-act="closedlg">Cancel</button></form></dialog>`);
}

/* ---------- events ---------- */
async function guard(fn) { try { await fn(); } catch (e) { toast(e.message); } }
document.addEventListener('click', e => {
  const t = e.target.closest('[data-act]'); if (!t) return; const a = t.dataset.act, id = +t.dataset.id;
  guard(async () => {
    if (a === 'add' || a === 'buy') {
      if (needLogin()) return; const qty = t.dataset.qty ? +$('#' + t.dataset.qty).textContent : 1;
      S.cart = await api('cart', '/cart/items', {method: 'POST', body: {product_id: id, qty}}); head(); toast('Added to your cart'); if (a === 'buy') go('#/checkout');
    } else if (a === 'heart') {
      S.wish = wished(id) ? S.wish.filter(x => x !== id) : [...S.wish, id]; localStorage.setItem('cc_wish', JSON.stringify(S.wish)); head();
      if (location.hash.startsWith('#/wishlist') || location.hash.startsWith('#/p/')) route(); else t.classList.toggle('on');
    } else if (a === 'logout') logout();
    else if (a === 'cat') { S.shop.cat = t.dataset.cat; document.querySelectorAll('#pills .pill').forEach(b => b.classList.toggle('on', b === t)); history.replaceState(null, '', S.shop.cat ? '#/shop?cat=' + S.shop.cat : '#/shop'); $('h1').textContent = S.shop.cat || 'Everything in the bazaar'; drawGrid(); }
    else if (a === 'swatch') { if ($('#pimg .pimg')) return; const p = S.cur; $('#pimg').innerHTML = artBox(p, t.dataset.c).replace(/href="[^"]*"/, ''); document.querySelectorAll('.sw').forEach(b => b.classList.toggle('on', b === t)); }
    else if (a === 'pq') { const el = $('#pq'); el.textContent = Math.min(10, Math.max(1, +el.textContent + +t.dataset.d)); }
    else if (a === 'setq') { S.cart = await api('cart', `/cart/items/${id}`, {method: 'PUT', body: {qty: Math.max(0, +t.dataset.q)}}); head(); route(); }
    else if (a === 'clear') { S.cart = await api('cart', '/cart', {method: 'DELETE'}); head(); route(); }
    else if (a === 'usecode') { S.cart = await api('cart', '/cart/coupon', {method: 'POST', body: {code: t.dataset.code}}); toast('Coupon applied'); route(); }
    else if (a === 'nocoupon') { S.cart = await api('cart', '/cart/coupon', {method: 'DELETE'}); route(); }
    else if (a === 'copy') { try { await navigator.clipboard.writeText(t.dataset.code); } catch {} toast(t.dataset.code + ' copied'); }
    else if (a === 'cancel') { if (confirm('Cancel this order?')) { await api('orders', `/orders/${t.dataset.no}/cancel`, {method: 'POST'}); toast('Order cancelled'); route(); } }
    else if (a === 'newp') openDlg(); else if (a === 'editp') openDlg(byId(id)); else if (a === 'closedlg') $('#dlg').close();
    else if (a === 'delp') { if (confirm('Delete this product?')) { await api('products', '/products/' + id, {method: 'DELETE'}); route(); } }
  });
});
document.addEventListener('change', e => {
  const t = e.target;
  if (t.id === 'sort') { S.shop.sort = t.value; drawGrid(); } else if (t.id === 'max') { S.shop.max = t.value; drawGrid(); }
  else if (t.dataset.act === 'status') guard(async () => { await api('orders', `/orders/${t.dataset.no}/status`, {method: 'PUT', body: {status: t.value}}); toast('Status updated'); });
  else if (t.name === 'method') { $('#f-upi').hidden = t.value !== 'UPI'; $('#f-card').hidden = t.value !== 'CARD'; }
});
let qT; document.addEventListener('input', e => { if (e.target.id === 'q') { clearTimeout(qT); qT = setTimeout(() => { S.shop.q = e.target.value.trim(); drawGrid(); }, 250); } });
function openDlg(p) {
  const f = $('#dlg form'); f.reset(); f.elements.pid.value = p ? p.id : '';
  if (p) { for (const k of ['name', 'brand', 'category', 'price', 'mrp', 'description']) f.elements[k].value = p[k]; f.elements.color.value = (p.colors[0] || {}).h || '#d6246e'; }
  $('#dt').textContent = p ? 'Edit product' : 'New product'; $('#dlg').showModal();
}
document.addEventListener('submit', e => {
  const f = e.target, kind = f.dataset.form; if (!kind) return; e.preventDefault();
  const v = Object.fromEntries(new FormData(f)), err = $('.err', f), say = m => { if (err) err.textContent = m; else toast(m); };
  guard(async () => {
    if (kind === 'search') { go('#/shop?q=' + encodeURIComponent(v.q)); }
    else if (kind === 'pin') { $('#pinmsg').textContent = /^[1-9]\d{5}$/.test(v.pin) ? 'Delivery by ' + new Date(Date.now() + 4 * 864e5).toLocaleDateString('en-IN', {weekday: 'short', day: 'numeric', month: 'short'}) + ', free' : 'Enter a 6-digit pincode'; }
    else if (kind === 'coupon') { try { S.cart = await api('cart', '/cart/coupon', {method: 'POST', body: {code: v.code}}); toast('Coupon applied'); route(); } catch (x) { toast(x.message); } }
    else if (kind === 'order') await placeOrder(f);
    else if (kind === 'login' || kind === 'register') {
      try {
        const d = await api('users', kind === 'login' ? '/login' : '/register', {method: 'POST', body: kind === 'login' ? {email: v.email, password: v.password} : v});
        setSession(d.token, d.user); await loadCart(); toast('Namaste, ' + d.user.name.split(' ')[0] + '!'); go(f.dataset.next || '#/');
      } catch (x) { say(x.message); }
    }
    else if (kind === 'profile') { try { S.user = await api('users', '/me', {method: 'PUT', body: {name: v.name, phone: v.phone}}); localStorage.setItem('cc_user', JSON.stringify(S.user)); head(); toast('Saved'); } catch (x) { say(x.message); } }
    else if (kind === 'restock') { const r = await api('inventory', `/stock/${f.dataset.id}/restock`, {method: 'POST', body: {qty: +v.qty}}); toast('Stock is now ' + r.qty); route(); }
    else if (kind === 'product') {
      const body = {name: v.name, brand: v.brand, category: v.category, price: +v.price, mrp: +v.mrp, description: v.description, colors: [{n: 'Default', h: v.color}]};
      const old = v.pid ? byId(v.pid) : null; if (old) { body.specs = old.specs; body.rating = old.rating; body.reviews = old.reviews; if (old.colors.length > 1) body.colors = old.colors; }
      try { await api('products', v.pid ? '/products/' + v.pid : '/products', {method: v.pid ? 'PUT' : 'POST', body}); $('#dlg').close(); route(); } catch (x) { say(x.message); }
    }
  });
});

/* ---------- router ---------- */
const routes = {'': home, shop, p: product, cart, checkout, done, orders, login, account, wishlist, admin};
function route() {
  const [path, qs] = location.hash.slice(2).split('?'), [name, ...rest] = path.split('/');
  head();
  Promise.resolve((routes[name] || home)(rest, new URLSearchParams(qs || ''))).catch(e => main(`<section><h2>Oops</h2><p class="err">${esc(e.message)}</p><a class="btn" href="#/">Back to home</a></section>`));
}
addEventListener('hashchange', () => { route(); scrollTo(0, 0); });
shell(); loadCart(); route();
})();
