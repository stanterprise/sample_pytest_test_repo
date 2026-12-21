// Acme Shop: a dependency-free storefront used as the system under test.
// State is in memory and scoped per user, so parallel workers stay isolated.
import http from "node:http";
import { randomUUID, randomInt } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const PORT = Number(process.env.PORT || 3100);
const root = path.dirname(fileURLToPath(import.meta.url));
const assets = {
  "/assets/app.js": ["text/javascript", readFileSync(path.join(root, "public/app.js"))],
  "/assets/styles.css": ["text/css", readFileSync(path.join(root, "public/styles.css"))],
};

const products = [
  ["ACM-1001", "Trail Running Shoes", "Footwear", 12900, 14, 4.6],
  ["ACM-1002", "Waterproof Hiking Boots", "Footwear", 18950, 3, 4.8],
  ["ACM-1003", "Merino Base Layer", "Apparel", 7400, 25, 4.4],
  ["ACM-1004", "Insulated Rain Jacket", "Apparel", 21900, 0, 4.7],
  ["ACM-1005", "Ultralight Tent", "Camping", 34999, 6, 4.5],
  ["ACM-1006", "Down Sleeping Bag", "Camping", 27450, 9, 4.9],
  ["ACM-1007", "Camp Stove", "Camping", 6499, 31, 4.2],
  ["ACM-1008", "Headlamp 400lm", "Accessories", 3999, 52, 4.3],
  ["ACM-1009", "Trekking Poles", "Accessories", 8999, 17, 4.1],
  ["ACM-1010", "Insulated Water Bottle", "Accessories", 2999, 80, 4.6],
  ["ACM-1011", "Trail Daypack 24L", "Bags", 11950, 12, 4.7],
  ["ACM-1012", "Expedition Duffel 90L", "Bags", 15900, 2, 4.4],
].map(([sku, name, category, price, stock, rating], index) => ({
  id: index + 1, sku, name, category, price, stock, rating,
  description: `${name} built for long days outdoors. Backed by the Acme 2-year warranty.`,
}));

const users = new Map();
const sessions = new Map();
const orders = new Map();
const reviews = new Map();
const stores = [
  { city: "New York", lat: 40.71, lon: -74.0 },
  { city: "Toronto", lat: 43.65, lon: -79.38 },
  { city: "London", lat: 51.5, lon: -0.12 },
  { city: "Berlin", lat: 52.52, lon: 13.4 },
];

function addUser({ email, password, name, role = "customer" }) {
  const user = { id: randomUUID(), email, password, name, role, cart: new Map(), avatar: null, createdAt: Date.now() };
  users.set(email.toLowerCase(), user);
  return user;
}
addUser({ email: "casey@acme.test", password: "demo-pass", name: "Casey Customer" });
addUser({ email: "ada@acme.test", password: "admin-pass", name: "Ada Admin", role: "admin" });

class HttpError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

const money = cents => `$${(cents / 100).toFixed(2)}`;
const findProduct = id => products.find(p => p.id === Number(id));

function orderStatus(order) {
  const refunded = order.refunds.reduce((sum, r) => sum + r.amount, 0);
  if (refunded >= order.total) return "refunded";
  if (refunded > 0) return "partially refunded";
  // Payment confirmation is asynchronous, which tests observe with polling.
  return Date.now() - order.createdAt < 1500 ? "pending" : "confirmed";
}

function publicOrder(order) {
  const refunded = order.refunds.reduce((sum, r) => sum + r.amount, 0);
  const { userEmail, ...rest } = order;
  return { ...rest, status: orderStatus(order), refunded, refundable: order.total - refunded };
}

function cartView(user) {
  const items = [...user.cart].map(([productId, quantity]) => {
    const product = findProduct(productId);
    return { productId, sku: product.sku, name: product.name, price: product.price, quantity, lineTotal: product.price * quantity };
  });
  return { items, count: items.reduce((s, i) => s + i.quantity, 0), subtotal: items.reduce((s, i) => s + i.lineTotal, 0) };
}

function addToCart(user, productId, quantity) {
  const product = findProduct(productId);
  if (!product) throw new HttpError(404, "Product not found");
  if (!Number.isInteger(quantity) || quantity < 1) throw new HttpError(400, "Quantity must be a positive integer");
  const next = (user.cart.get(product.id) || 0) + quantity;
  if (next > product.stock) throw new HttpError(409, `Only ${product.stock} of ${product.name} left in stock`);
  user.cart.set(product.id, next);
}

const cookieToken = req => /(?:^|;\s*)sid=([^;]+)/.exec(req.headers.cookie || "")?.[1];

function sessionUser(req) {
  const bearer = /^Bearer (.+)$/.exec(req.headers.authorization || "")?.[1];
  const email = sessions.get(bearer || cookieToken(req));
  return email ? users.get(email) : undefined;
}

function requireUser(req, role) {
  const user = sessionUser(req);
  if (!user) throw new HttpError(401, "Sign in required");
  if (role && user.role !== role) throw new HttpError(403, "Admin role required");
  return user;
}

async function readBody(req, limit = 2 * 1024 * 1024) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > limit) throw new HttpError(413, "File is larger than 1 MB");
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}

async function readJson(req) {
  const raw = (await readBody(req)).toString("utf8");
  if (!raw) return {};
  try { return JSON.parse(raw); } catch { throw new HttpError(400, "Malformed JSON body"); }
}

function send(res, status, body, headers = {}) {
  const json = typeof body !== "string" && !Buffer.isBuffer(body);
  res.writeHead(status, { "content-type": json ? "application/json" : "text/html; charset=utf-8", ...headers });
  res.end(json ? JSON.stringify(body) : body);
}

const routes = [];
const route = (method, pattern, handler) => routes.push({ method, pattern, handler });

route("GET", /^\/api\/health$/, () => ({ status: "ok", products: products.length, uptimeMs: Math.round(process.uptime() * 1000) }));

route("POST", /^\/api\/register$/, async req => {
  const { email, password, name } = await readJson(req);
  if (!email || !/^[^@\s]+@[^@\s]+$/.test(email)) throw new HttpError(422, "A valid email is required");
  if (!password || password.length < 8) throw new HttpError(422, "Password must have at least 8 characters");
  if (users.has(email.toLowerCase())) throw new HttpError(409, "An account with this email already exists");
  const user = addUser({ email, password, name: name || email.split("@")[0] });
  return [201, { id: user.id, email: user.email, name: user.name, role: user.role }];
});

route("POST", /^\/api\/login$/, async (req, res) => {
  const { email, password } = await readJson(req);
  const user = users.get(String(email || "").toLowerCase());
  if (!user || user.password !== password) throw new HttpError(401, "Invalid email or password");
  const token = randomUUID();
  sessions.set(token, user.email.toLowerCase());
  res.setHeader("set-cookie", `sid=${token}; Path=/; HttpOnly; SameSite=Lax`);
  return { token, user: { id: user.id, email: user.email, name: user.name, role: user.role } };
});

route("POST", /^\/api\/logout$/, (req, res) => {
  sessions.delete(cookieToken(req));
  res.setHeader("set-cookie", "sid=; Path=/; Max-Age=0");
  return { ok: true };
});

route("GET", /^\/api\/me$/, req => {
  const user = requireUser(req);
  return { id: user.id, email: user.email, name: user.name, role: user.role, avatar: user.avatar && { name: user.avatar.name, size: user.avatar.size } };
});

route("DELETE", /^\/api\/me\/data$/, req => {
  const user = requireUser(req);
  user.cart.clear();
  for (const [id, order] of orders) if (order.userEmail === user.email) orders.delete(id);
  return { ok: true };
});

route("GET", /^\/api\/products$/, (req, res, url) => {
  const q = (url.searchParams.get("q") || "").trim().toLowerCase();
  const category = url.searchParams.get("category") || "";
  const sort = url.searchParams.get("sort") || "featured";
  let list = products.filter(p => (!q || `${p.name} ${p.sku}`.toLowerCase().includes(q)) && (!category || p.category === category));
  if (sort === "price-asc") list = [...list].sort((a, b) => a.price - b.price);
  if (sort === "price-desc") list = [...list].sort((a, b) => b.price - a.price);
  if (sort === "rating") list = [...list].sort((a, b) => b.rating - a.rating);
  return { total: list.length, items: list };
});

route("GET", /^\/api\/products\/(\d+)$/, (req, res, url, [id]) => {
  const product = findProduct(id);
  if (!product) throw new HttpError(404, "Product not found");
  return product;
});

route("GET", /^\/api\/recommendations$/, req => {
  const user = requireUser(req);
  return { items: products.filter(p => p.stock > 0 && !user.cart.has(p.id)).sort((a, b) => b.rating - a.rating).slice(0, 3) };
});

route("GET", /^\/api\/products\/(\d+)\/reviews$/, (req, res, url, [id]) => ({ items: reviews.get(Number(id)) || [] }));
route("POST", /^\/api\/products\/(\d+)\/reviews$/, async (req, res, url, [id]) => {
  const user = requireUser(req);
  const { rating, text } = await readJson(req);
  if (!text || text.trim().length < 10) throw new HttpError(422, "Reviews need at least 10 characters");
  const list = reviews.get(Number(id)) || [];
  list.push({ author: user.name, rating: Number(rating) || 5, text: text.trim() });
  reviews.set(Number(id), list);
  return [201, { ok: true }];
});

route("GET", /^\/api\/cart$/, req => cartView(requireUser(req)));
route("POST", /^\/api\/cart\/items$/, async req => {
  const user = requireUser(req);
  const { productId, quantity = 1 } = await readJson(req);
  addToCart(user, Number(productId), Number(quantity));
  return [201, cartView(user)];
});
route("PATCH", /^\/api\/cart\/items\/(\d+)$/, async (req, res, url, [id]) => {
  const user = requireUser(req);
  const { quantity } = await readJson(req);
  const previous = user.cart.get(Number(id));
  if (!previous) throw new HttpError(404, "Item is not in the cart");
  user.cart.delete(Number(id));
  try {
    addToCart(user, Number(id), Number(quantity));
  } catch (error) {
    user.cart.set(Number(id), previous);
    throw error;
  }
  return cartView(user);
});
route("DELETE", /^\/api\/cart\/items\/(\d+)$/, (req, res, url, [id]) => {
  const user = requireUser(req);
  user.cart.delete(Number(id));
  return cartView(user);
});
route("POST", /^\/api\/cart\/import$/, async req => {
  const user = requireUser(req);
  const { csv } = await readJson(req);
  const lines = String(csv || "").trim().split(/\r?\n/);
  if (!/^sku\s*,\s*quantity$/i.test(lines.shift() || "")) throw new HttpError(422, "CSV header must be: sku,quantity");
  const rows = lines.filter(Boolean).map(line => {
    const [sku, quantity] = line.split(",").map(v => v.trim());
    const product = products.find(p => p.sku === sku);
    if (!product) throw new HttpError(422, `Unknown SKU: ${sku}`);
    return [product.id, Number(quantity)];
  });
  for (const [id, quantity] of rows) addToCart(user, id, quantity);
  return { imported: rows.length, cart: cartView(user) };
});

route("POST", /^\/api\/orders$/, async req => {
  const user = requireUser(req);
  const { shipping = {}, shippingMethod = "standard", card = "" } = await readJson(req);
  const cart = cartView(user);
  if (!cart.items.length) throw new HttpError(422, "Your cart is empty");
  for (const field of ["name", "address", "city", "zip", "country"]) {
    if (!String(shipping[field] || "").trim()) throw new HttpError(422, `Shipping ${field} is required`);
  }
  const digits = String(card).replace(/\s+/g, "");
  if (!/^\d{16}$/.test(digits)) throw new HttpError(422, "Card number must have 16 digits");
  if (digits === "4000000000000002") throw new HttpError(402, "Card declined");
  const shippingCost = shippingMethod === "express" ? 1499 : cart.subtotal >= 10000 ? 0 : 599;
  const id = `ORD-${randomInt(100000, 999999)}`;
  const order = {
    id, userEmail: user.email, items: cart.items, subtotal: cart.subtotal, shippingCost,
    total: cart.subtotal + shippingCost, shipping, shippingMethod, createdAt: Date.now(), refunds: [],
  };
  orders.set(id, order);
  user.cart.clear();
  return [201, publicOrder(order)];
});

const ownOrder = (req, id) => {
  const user = requireUser(req);
  const order = orders.get(id);
  if (!order || (order.userEmail !== user.email && user.role !== "admin")) throw new HttpError(404, "Order not found");
  return order;
};

route("GET", /^\/api\/orders$/, req => {
  const user = requireUser(req);
  return { items: [...orders.values()].filter(o => o.userEmail === user.email).sort((a, b) => b.createdAt - a.createdAt).map(publicOrder) };
});
route("GET", /^\/api\/orders\/(ORD-\d+)$/, (req, res, url, [id]) => publicOrder(ownOrder(req, id)));
route("POST", /^\/api\/orders\/(ORD-\d+)\/refunds$/, async (req, res, url, [id]) => {
  const order = ownOrder(req, id);
  const { amount, reason } = await readJson(req);
  const view = publicOrder(order);
  if (!Number.isInteger(amount) || amount <= 0) throw new HttpError(422, "Refund amount must be positive");
  if (amount > view.refundable) throw new HttpError(422, `Refund exceeds the refundable amount of ${money(view.refundable)}`);
  // Known defect ACME-142: partial refunds drop the cents.
  const refunded = amount === view.refundable ? amount : Math.floor(amount / 100) * 100;
  order.refunds.push({ amount: refunded, reason: reason || "Other", createdAt: Date.now() });
  return [201, publicOrder(order)];
});

route("GET", /^\/api\/reports\/orders\.csv$/, (req, res) => {
  const user = requireUser(req);
  const rows = [...orders.values()].filter(o => o.userEmail === user.email)
    .map(o => [o.id, new Date(o.createdAt).toISOString(), orderStatus(o), (o.total / 100).toFixed(2)].join(","));
  const date = new Date().toISOString().slice(0, 10);
  res.writeHead(200, { "content-type": "text/csv", "content-disposition": `attachment; filename="orders-${date}.csv"` });
  res.end(["order_id,created_at,status,total", ...rows].join("\n") + "\n");
});

route("POST", /^\/api\/profile\/avatar$/, async req => {
  const user = requireUser(req);
  const type = req.headers["content-type"] || "";
  if (!/^image\/(png|jpeg|webp)$/.test(type)) throw new HttpError(415, "Profile photos must be PNG, JPEG or WebP");
  if (Number(req.headers["content-length"]) > 1024 * 1024) throw new HttpError(413, "File is larger than 1 MB");
  const body = await readBody(req, 1024 * 1024);
  user.avatar = { name: decodeURIComponent(req.headers["x-filename"] || "avatar"), size: body.length, type, body };
  return [201, { name: user.avatar.name, size: body.length }];
});
route("GET", /^\/api\/profile\/avatar$/, (req, res) => {
  const user = requireUser(req);
  if (!user.avatar) throw new HttpError(404, "No profile photo");
  res.writeHead(200, { "content-type": user.avatar.type });
  res.end(user.avatar.body);
});
route("GET", /^\/api\/stores\/nearest$/, (req, res, url) => {
  const lat = Number(url.searchParams.get("lat"));
  const lon = Number(url.searchParams.get("lon"));
  if (!url.searchParams.has("lat") || !url.searchParams.has("lon") || !Number.isFinite(lat) || !Number.isFinite(lon)) {
    throw new HttpError(400, "lat and lon are required");
  }
  const distance = s => Math.hypot(s.lat - lat, s.lon - lon);
  return [...stores].sort((a, b) => distance(a) - distance(b))[0];
});

route("GET", /^\/api\/admin\/users$/, req => {
  requireUser(req, "admin");
  return { items: [...users.values()].map(({ id, email, name, role }) => ({ id, email, name, role })) };
});
route("PATCH", /^\/api\/admin\/users\/([\w-]+)$/, async (req, res, url, [id]) => {
  requireUser(req, "admin");
  const { role } = await readJson(req);
  if (!["customer", "support", "admin"].includes(role)) throw new HttpError(422, `Unknown role: ${role}`);
  const user = [...users.values()].find(u => u.id === id);
  if (!user) throw new HttpError(404, "User not found");
  user.role = role;
  return { id, role };
});
route("DELETE", /^\/api\/admin\/users$/, (req, res, url) => {
  requireUser(req, "admin");
  const suffix = url.searchParams.get("emailSuffix");
  if (!suffix || suffix.length < 6) throw new HttpError(422, "emailSuffix must have at least 6 characters");
  let removed = 0;
  for (const [key, user] of users) {
    if (!key.endsWith(suffix.toLowerCase())) continue;
    for (const [id, order] of orders) if (order.userEmail === user.email) orders.delete(id);
    for (const [token, email] of sessions) if (email === key) sessions.delete(token);
    users.delete(key);
    removed += 1;
  }
  return { removed };
});
route("GET", /^\/api\/admin\/stats$/, req => {
  requireUser(req, "admin");
  const list = [...orders.values()];
  return { users: users.size, orders: list.length, revenue: list.reduce((s, o) => s + o.total, 0) };
});

// ---- HTML pages ----
const esc = value => String(value).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function layout(user, page, title, body) {
  const nav = user ? `
    <button type="button" class="menu-toggle" aria-expanded="false" aria-controls="main-nav">Menu</button>
    <nav id="main-nav" aria-label="Main">
      <a href="/products">Products</a>
      <a href="/cart">Cart <span class="badge" data-testid="cart-count">0</span></a>
      <a href="/orders">Orders</a>
      <a href="/profile">Profile</a>
      ${user.role === "admin" ? '<a href="/admin">Admin</a>' : ""}
      <button type="button" id="sign-out">Sign out</button>
    </nav>` : "";
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)} · Acme Shop</title><link rel="stylesheet" href="/assets/styles.css"></head>
<body data-page="${page}">
<header class="topbar"><a class="brand" href="/products">Acme Shop</a>${nav}</header>
<div id="session-banner" class="banner" hidden><span>Your session is about to expire.</span> <button type="button">Stay signed in</button></div>
<main>${body}</main>
<div id="toast" role="status" aria-live="polite"></div>
<script src="/assets/app.js"></script></body></html>`;
}

const pages = {
  login: () => `<h1>Sign in</h1>
    <form id="login-form" class="card narrow">
      <label>Email <input name="email" type="email" autocomplete="username" required></label>
      <label>Password <input name="password" type="password" autocomplete="current-password" required></label>
      <p id="login-error" class="error" role="alert" hidden></p>
      <button type="submit">Sign in</button>
    </form>`,
  products: () => `<h1>Products</h1>
    <div class="filters" role="search">
      <label>Search products <input type="search" name="q" placeholder="Name or SKU"></label>
      <label>Category <select name="category"><option value="">All categories</option>
        ${[...new Set(products.map(p => p.category))].map(c => `<option>${c}</option>`).join("")}</select></label>
      <label>Sort by <select name="sort"><option value="featured">Featured</option><option value="price-asc">Price: low to high</option>
        <option value="price-desc">Price: high to low</option><option value="rating">Top rated</option></select></label>
    </div>
    <p id="result-count" aria-live="polite">Loading products…</p>
    <ul id="product-list" class="grid" aria-label="Products"></ul>
    <section aria-labelledby="recs-title" class="card"><h2 id="recs-title">Recommended for you</h2>
      <ul id="recommendations" aria-label="Recommendations"></ul><p id="recs-error" class="error" hidden></p></section>`,
  product: id => `<article id="product" data-id="${Number(id)}" class="card"><h1>Loading…</h1></article>
    <iframe title="Customer reviews" src="/widgets/reviews/${Number(id)}" class="reviews"></iframe>`,
  cart: () => `<h1>Your cart</h1>
    <table id="cart-table" hidden><caption class="sr-only">Cart items</caption>
      <thead><tr><th scope="col">Product</th><th scope="col">Quantity</th><th scope="col">Total</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead><tbody></tbody></table>
    <p id="cart-empty" hidden>Your cart is empty.</p>
    <p>Subtotal: <strong data-testid="cart-subtotal">$0.00</strong></p>
    <div class="card"><label>Import order CSV <input type="file" name="import" accept=".csv,text/csv"></label>
      <p id="import-result" aria-live="polite"></p></div>
    <a class="button" href="/checkout">Proceed to checkout</a>`,
  checkout: () => `<h1>Checkout</h1>
    <form id="checkout-form" class="card">
      <fieldset><legend>Shipping address</legend>
        <label>Full name <input name="name" autocomplete="name" required></label>
        <label>Address <input name="address" autocomplete="street-address" required></label>
        <label>City <input name="city" required></label>
        <label>ZIP code <input name="zip" required pattern="[A-Za-z0-9 \\-]{3,10}"></label>
        <label>Country <select name="country" required><option value="">Choose…</option><option value="US">United States</option>
          <option value="CA">Canada</option><option value="GB">United Kingdom</option><option value="DE">Germany</option></select></label>
      </fieldset>
      <fieldset><legend>Shipping method</legend>
        <label><input type="radio" name="shippingMethod" value="standard" checked> Standard (free over $100)</label>
        <label><input type="radio" name="shippingMethod" value="express"> Express ($14.99)</label>
      </fieldset>
      <label>Card number <input name="card" inputmode="numeric" autocomplete="cc-number" required></label>
      <label><input type="checkbox" name="terms" required> I agree to the <a href="/terms" target="_blank">terms of service</a></label>
      <dl class="summary"><dt>Subtotal</dt><dd data-testid="summary-subtotal">…</dd><dt>Shipping</dt><dd data-testid="summary-shipping">…</dd>
        <dt>Total</dt><dd data-testid="summary-total">…</dd></dl>
      <p id="checkout-error" class="error" role="alert" hidden></p>
      <button type="submit">Place order</button>
    </form>`,
  orders: () => `<h1>Your orders</h1><p><a href="/api/reports/orders.csv" download>Export CSV</a></p>
    <table id="orders-table"><thead><tr><th scope="col">Order</th><th scope="col">Placed</th><th scope="col">Status</th><th scope="col">Total</th></tr></thead><tbody></tbody></table>
    <p id="orders-empty" hidden>You have no orders yet.</p>`,
  order: id => `<h1>Order ${esc(id)}</h1><p>Status: <span data-testid="order-status" id="order" data-id="${esc(id)}">…</span></p>
    <table id="order-items"><thead><tr><th scope="col">Item</th><th scope="col">Qty</th><th scope="col">Total</th></tr></thead><tbody></tbody></table>
    <p>Total: <strong data-testid="order-total">…</strong> · Refundable: <strong data-testid="order-refundable">…</strong></p>
    <form id="refund-form" class="card"><h2>Request a refund</h2>
      <label>Refund amount ($) <input name="amount" type="number" step="0.01" min="0.01" required></label>
      <label>Reason <select name="reason"><option>Damaged item</option><option>Wrong item</option><option>Changed my mind</option></select></label>
      <p id="refund-error" class="error" role="alert" hidden></p>
      <button type="submit">Request refund</button></form>
    <h2>Refund history</h2><ul id="refunds" aria-label="Refund history"></ul>`,
  profile: user => `<h1>Profile</h1>
    <section class="card"><h2>${esc(user.name)}</h2><p>${esc(user.email)}</p>
      <p>Referral code: <code id="referral">ACME-${esc(user.id.slice(0, 8).toUpperCase())}</code>
        <button type="button" id="copy-referral">Copy referral code</button></p>
      <p>Local time: <span data-testid="local-time"></span> (<span data-testid="timezone"></span>)</p>
      <p>Language: <span data-testid="language"></span></p></section>
    <section class="card"><h2>Profile photo</h2>
      <label>Upload profile photo <input type="file" name="avatar" accept="image/png,image/jpeg,image/webp"></label>
      <p id="avatar-result" aria-live="polite"></p><p id="avatar-error" class="error" role="alert" hidden></p>
      <img id="avatar-preview" alt="Profile photo preview" hidden></section>
    <section class="card"><h2>Nearest store</h2><button type="button" id="find-store">Find nearest store</button>
      <p id="store-result" aria-live="polite"></p></section>
    <section class="card"><h2>Favorite categories</h2><p>Drag to rank.</p>
      <ol id="favorites" aria-label="Favorite categories">${["Footwear", "Apparel", "Camping", "Accessories"].map(c => `<li draggable="true">${c}</li>`).join("")}</ol></section>`,
  admin: () => `<h1>Administration</h1><p data-testid="admin-stats">Loading stats…</p>
    <table id="users-table"><thead><tr><th scope="col">Name</th><th scope="col">Email</th><th scope="col">Role</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead><tbody></tbody></table>`,
  terms: () => `<h1>Terms of service</h1><p>Orders ship within 2 business days. Refunds are issued to the original payment method within 5 business days.</p>`,
  forbidden: () => `<h1>Access denied</h1><p>You need the admin role to view this page.</p>`,
  notFound: () => `<h1>Page not found</h1><p><a href="/products">Back to products</a></p>`,
};

function reviewsWidget(id) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><link rel="stylesheet" href="/assets/styles.css"></head>
<body data-page="reviews" data-product="${Number(id)}" class="widget"><h2>Customer reviews</h2><ul id="review-list" aria-label="Reviews"></ul>
<form id="review-form"><label>Rating <select name="rating"><option>5</option><option>4</option><option>3</option><option>2</option><option>1</option></select></label>
<label>Your review <textarea name="text" required minlength="10"></textarea></label><button type="submit">Submit review</button>
<p id="review-result" aria-live="polite"></p></form><script src="/assets/app.js"></script></body></html>`;
}

function renderPage(req, res, url) {
  const user = sessionUser(req);
  const p = url.pathname;
  if (p === "/") return send(res, 302, "", { location: "/products" });
  if (p === "/login") return send(res, 200, layout(user, "login", "Sign in", pages.login()));
  if (p === "/terms") return send(res, 200, layout(user, "terms", "Terms of service", pages.terms()));
  if (!user) return send(res, 302, "", { location: `/login?next=${encodeURIComponent(p + url.search)}` });
  let m;
  if (p === "/products") return send(res, 200, layout(user, "products", "Products", pages.products()));
  if ((m = /^\/products\/(\d+)$/.exec(p)) && findProduct(m[1])) return send(res, 200, layout(user, "product", "Product", pages.product(m[1])));
  if ((m = /^\/widgets\/reviews\/(\d+)$/.exec(p))) return send(res, 200, reviewsWidget(m[1]));
  if (p === "/cart") return send(res, 200, layout(user, "cart", "Cart", pages.cart()));
  if (p === "/checkout") return send(res, 200, layout(user, "checkout", "Checkout", pages.checkout()));
  if (p === "/orders") return send(res, 200, layout(user, "orders", "Orders", pages.orders()));
  if ((m = /^\/orders\/(ORD-\d+)$/.exec(p))) return send(res, 200, layout(user, "order", `Order ${m[1]}`, pages.order(m[1])));
  if (p === "/profile") return send(res, 200, layout(user, "profile", "Profile", pages.profile(user)));
  if (p === "/admin") {
    if (user.role !== "admin") return send(res, 403, layout(user, "forbidden", "Access denied", pages.forbidden()));
    return send(res, 200, layout(user, "admin", "Administration", pages.admin()));
  }
  return send(res, 404, layout(user, "not-found", "Not found", pages.notFound()));
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host || "localhost"}`);
  try {
    if (assets[url.pathname]) {
      const [type, body] = assets[url.pathname];
      return send(res, 200, body, { "content-type": type });
    }
    if (!url.pathname.startsWith("/api/")) return renderPage(req, res, url);
    // Opt-in fault injection lets API tests simulate an unreliable dependency.
    const latency = Number(req.headers["x-simulate-latency"] || 0);
    if (latency > 0) await new Promise(resolve => setTimeout(resolve, Math.min(latency, 30_000)));
    const faultRate = Number(req.headers["x-simulate-fault"] || 0);
    if (faultRate > 0 && Math.random() < faultRate) throw new HttpError(503, "Upstream inventory service unavailable");
    for (const { method, pattern, handler } of routes) {
      const match = pattern.exec(url.pathname);
      if (!match || method !== req.method) continue;
      const result = await handler(req, res, url, match.slice(1));
      if (res.writableEnded) return;
      const [status, body] = Array.isArray(result) ? result : [200, result];
      return send(res, status, body);
    }
    throw new HttpError(404, `No route for ${req.method} ${url.pathname}`);
  } catch (error) {
    const status = error instanceof HttpError ? error.status : 500;
    if (status === 500) console.error(error);
    if (!res.headersSent) send(res, status, { error: status === 500 ? "Internal server error" : error.message });
  }
});

server.listen(PORT, () => console.log(`Acme Shop listening on http://localhost:${PORT}`));
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => server.close(() => process.exit(0)));
