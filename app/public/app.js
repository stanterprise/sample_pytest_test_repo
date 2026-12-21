// Client behaviour for every Acme Shop page, selected by <body data-page>.
(() => {
  const $ = (selector, scope = document) => scope.querySelector(selector);
  const money = cents => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(cents / 100);
  const page = document.body.dataset.page;

  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
    }
    node.append(...children.filter(child => child != null));
    return node;
  }

  async function api(path, options = {}) {
    const init = { credentials: "same-origin", ...options, headers: { ...(options.headers || {}) } };
    if (options.json !== undefined) {
      init.body = JSON.stringify(options.json);
      init.headers["content-type"] = "application/json";
    }
    const response = await fetch(path, init);
    const body = response.headers.get("content-type")?.includes("json") ? await response.json() : null;
    if (!response.ok) throw new Error(body?.error || `Request failed (${response.status})`);
    return body;
  }

  let toastTimer;
  function toast(message) {
    const node = $("#toast");
    node.textContent = message;
    node.classList.add("visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => node.classList.remove("visible"), 4000);
  }

  function showError(node, error) {
    node.textContent = error instanceof Error ? error.message : String(error);
    node.hidden = false;
  }

  async function refreshCartCount(count) {
    const badge = $("[data-testid=cart-count]");
    if (!badge) return;
    const value = count ?? (await api("/api/cart")).count;
    badge.textContent = String(value);
    badge.setAttribute("aria-label", `${value} items in cart`);
  }

  function shell() {
    const toggle = $(".menu-toggle");
    toggle?.addEventListener("click", () => {
      const open = toggle.getAttribute("aria-expanded") !== "true";
      toggle.setAttribute("aria-expanded", String(open));
      $("#main-nav").classList.toggle("open", open);
    });
    $("#sign-out")?.addEventListener("click", async () => {
      await api("/api/logout", { method: "POST" });
      location.assign("/login");
    });
    if (toggle) {
      refreshCartCount().catch(() => {});
      // Inactivity warning after 14 minutes; tests drive this with page.clock.
      const banner = $("#session-banner");
      setTimeout(() => { banner.hidden = false; }, 14 * 60 * 1000);
      $("button", banner).addEventListener("click", () => { banner.hidden = true; toast("Session extended"); });
    }
  }

  const handlers = {
    login() {
      const form = $("#login-form");
      form.addEventListener("submit", async event => {
        event.preventDefault();
        const data = Object.fromEntries(new FormData(form));
        try {
          await api("/api/login", { method: "POST", json: data });
          location.assign(new URLSearchParams(location.search).get("next") || "/products");
        } catch (error) {
          showError($("#login-error"), error);
        }
      });
    },

    products() {
      const list = $("#product-list");
      const inputs = ["q", "category", "sort"].map(name => $(`[name=${name}]`));
      let timer;
      async function load() {
        const params = new URLSearchParams(inputs.map(input => [input.name, input.value]).filter(([, v]) => v));
        const { items, total } = await api(`/api/products?${params}`);
        $("#result-count").textContent = total ? `${total} ${total === 1 ? "product" : "products"}` : "No products match your search";
        list.replaceChildren(...items.map(product => el("li", { "data-testid": "product-card", class: "card" },
          el("h3", {}, el("a", { href: `/products/${product.id}` }, product.name)),
          el("p", { class: "price" }, money(product.price)),
          el("p", { class: "muted" }, `${product.category} · ${product.sku} · ★ ${product.rating}`),
          el("p", { class: product.stock ? (product.stock < 5 ? "warn" : "ok") : "error" },
            product.stock ? (product.stock < 5 ? `Only ${product.stock} left` : "In stock") : "Out of stock"),
          el("button", {
            type: "button", "aria-label": `Add ${product.name} to cart`, disabled: product.stock === 0,
            onclick: async () => {
              try {
                const cart = await api("/api/cart/items", { method: "POST", json: { productId: product.id, quantity: 1 } });
                await refreshCartCount(cart.count);
                toast(`${product.name} added to cart`);
              } catch (error) { toast(error.message); }
            },
          }, "Add to cart"))));
      }
      for (const input of inputs) input.addEventListener(input.tagName === "SELECT" ? "change" : "input", () => {
        clearTimeout(timer);
        timer = setTimeout(load, 250);
      });
      load().catch(error => { $("#result-count").textContent = error.message; });
      api("/api/recommendations")
        .then(({ items }) => $("#recommendations").replaceChildren(...items.map(p => el("li", {}, el("a", { href: `/products/${p.id}` }, p.name), ` · ${money(p.price)}`))))
        .catch(() => showError($("#recs-error"), "Recommendations are unavailable right now"));
    },

    async product() {
      const root = $("#product");
      const product = await api(`/api/products/${root.dataset.id}`);
      document.title = `${product.name} · Acme Shop`;
      const quantity = el("input", { type: "number", name: "quantity", min: 1, max: product.stock, value: 1 });
      root.replaceChildren(
        el("h1", {}, product.name),
        el("p", { class: "price" }, money(product.price)),
        el("p", {}, product.description),
        el("label", {}, "Quantity ", quantity),
        el("button", {
          type: "button", disabled: product.stock === 0,
          onclick: async () => {
            try {
              const cart = await api("/api/cart/items", { method: "POST", json: { productId: product.id, quantity: Number(quantity.value) } });
              await refreshCartCount(cart.count);
              toast(`Added ${quantity.value} × ${product.name} to cart`);
            } catch (error) { toast(error.message); }
          },
        }, product.stock ? "Add to cart" : "Out of stock"));
    },

    async reviews() {
      const id = document.body.dataset.product;
      const render = ({ items }) => $("#review-list").replaceChildren(...(items.length
        ? items.map(r => el("li", {}, el("strong", {}, `${"★".repeat(r.rating)} ${r.author}`), el("p", {}, r.text)))
        : [el("li", { class: "muted" }, "No reviews yet. Be the first!")]));
      render(await api(`/api/products/${id}/reviews`));
      const form = $("#review-form");
      form.addEventListener("submit", async event => {
        event.preventDefault();
        try {
          await api(`/api/products/${id}/reviews`, { method: "POST", json: Object.fromEntries(new FormData(form)) });
          form.reset();
          $("#review-result").textContent = "Thanks for your review!";
          render(await api(`/api/products/${id}/reviews`));
        } catch (error) { $("#review-result").textContent = error.message; }
      });
    },

    async cart() {
      async function render(cart) {
        cart ??= await api("/api/cart");
        $("#cart-table").hidden = !cart.items.length;
        $("#cart-empty").hidden = !!cart.items.length;
        $("[data-testid=cart-subtotal]").textContent = money(cart.subtotal);
        await refreshCartCount(cart.count);
        $("#cart-table tbody").replaceChildren(...cart.items.map(item => el("tr", {},
          el("th", { scope: "row" }, item.name),
          el("td", {}, el("input", {
            type: "number", min: 1, value: item.quantity, "aria-label": `Quantity for ${item.name}`,
            onchange: async event => {
              try { await render(await api(`/api/cart/items/${item.productId}`, { method: "PATCH", json: { quantity: Number(event.target.value) } })); }
              catch (error) { toast(error.message); await render(); }
            },
          })),
          el("td", {}, money(item.lineTotal)),
          el("td", {}, el("button", {
            type: "button", "aria-label": `Remove ${item.name}`,
            onclick: async () => {
              if (!confirm(`Remove ${item.name} from your cart?`)) return;
              await render(await api(`/api/cart/items/${item.productId}`, { method: "DELETE" }));
              toast(`${item.name} removed`);
            },
          }, "Remove")))));
      }
      $("[name=import]").addEventListener("change", async event => {
        const [file] = event.target.files;
        if (!file) return;
        try {
          const result = await api("/api/cart/import", { method: "POST", json: { csv: await file.text() } });
          $("#import-result").textContent = `Imported ${result.imported} items from ${file.name}`;
          await render(result.cart);
        } catch (error) { $("#import-result").textContent = `Import failed: ${error.message}`; }
        event.target.value = "";
      });
      await render();
    },

    async checkout() {
      const form = $("#checkout-form");
      const cart = await api("/api/cart");
      function summarize() {
        const method = new FormData(form).get("shippingMethod");
        const shipping = method === "express" ? 1499 : cart.subtotal >= 10000 ? 0 : 599;
        $("[data-testid=summary-subtotal]").textContent = money(cart.subtotal);
        $("[data-testid=summary-shipping]").textContent = shipping ? money(shipping) : "Free";
        $("[data-testid=summary-total]").textContent = money(cart.subtotal + shipping);
      }
      form.addEventListener("change", summarize);
      summarize();
      form.addEventListener("submit", async event => {
        event.preventDefault();
        const data = Object.fromEntries(new FormData(form));
        const button = $("button[type=submit]", form);
        button.disabled = true;
        button.textContent = "Placing order…";
        try {
          const order = await api("/api/orders", {
            method: "POST",
            json: {
              shipping: { name: data.name, address: data.address, city: data.city, zip: data.zip, country: data.country },
              shippingMethod: data.shippingMethod, card: data.card,
            },
          });
          location.assign(`/orders/${order.id}?placed=1`);
        } catch (error) {
          showError($("#checkout-error"), error);
          button.disabled = false;
          button.textContent = "Place order";
        }
      });
    },

    async orders() {
      const { items } = await api("/api/orders");
      $("#orders-empty").hidden = items.length > 0;
      $("#orders-table tbody").replaceChildren(...items.map(order => el("tr", {},
        el("th", { scope: "row" }, el("a", { href: `/orders/${order.id}` }, order.id)),
        el("td", {}, new Date(order.createdAt).toLocaleString()),
        el("td", {}, order.status),
        el("td", {}, money(order.total)))));
    },

    async order() {
      const id = $("#order").dataset.id;
      if (new URLSearchParams(location.search).has("placed")) toast("Thank you! Your order has been placed.");
      async function render() {
        const order = await api(`/api/orders/${id}`);
        $("#order").textContent = order.status;
        $("[data-testid=order-total]").textContent = money(order.total);
        $("[data-testid=order-refundable]").textContent = money(order.refundable);
        $("#order-items tbody").replaceChildren(...order.items.map(item => el("tr", {},
          el("th", { scope: "row" }, item.name), el("td", {}, String(item.quantity)), el("td", {}, money(item.lineTotal)))));
        $("#refunds").replaceChildren(...(order.refunds.length
          ? order.refunds.map(r => el("li", {}, `Refunded ${money(r.amount)} — ${r.reason}`))
          : [el("li", { class: "muted" }, "No refunds yet")]));
        if (order.status === "pending") setTimeout(render, 500);
      }
      const form = $("#refund-form");
      form.addEventListener("submit", async event => {
        event.preventDefault();
        const data = Object.fromEntries(new FormData(form));
        $("#refund-error").hidden = true;
        try {
          await api(`/api/orders/${id}/refunds`, { method: "POST", json: { amount: Math.round(Number(data.amount) * 100), reason: data.reason } });
          form.reset();
          toast("Refund requested");
          await render();
        } catch (error) { showError($("#refund-error"), error); }
      });
      await render();
    },

    profile() {
      const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      $("[data-testid=timezone]").textContent = zone;
      $("[data-testid=local-time]").textContent = new Date().toLocaleTimeString(navigator.language, { hour: "2-digit", minute: "2-digit" });
      $("[data-testid=language]").textContent = navigator.language;
      $("#copy-referral").addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText($("#referral").textContent);
          toast("Referral code copied");
        } catch { toast("Copy is not available in this browser"); }
      });
      $("[name=avatar]").addEventListener("change", async event => {
        const [file] = event.target.files;
        if (!file) return;
        $("#avatar-error").hidden = true;
        try {
          const response = await fetch("/api/profile/avatar", {
            method: "POST", body: file, headers: { "content-type": file.type || "application/octet-stream", "x-filename": encodeURIComponent(file.name) },
          });
          const body = await response.json();
          if (!response.ok) throw new Error(body.error);
          $("#avatar-result").textContent = `Uploaded ${body.name} (${(body.size / 1024).toFixed(1)} KB)`;
          const preview = $("#avatar-preview");
          preview.src = `/api/profile/avatar?t=${Date.now()}`;
          preview.hidden = false;
        } catch (error) { showError($("#avatar-error"), error); }
      });
      $("#find-store").addEventListener("click", () => {
        $("#store-result").textContent = "Locating…";
        navigator.geolocation.getCurrentPosition(async ({ coords }) => {
          const store = await api(`/api/stores/nearest?lat=${coords.latitude}&lon=${coords.longitude}`);
          $("#store-result").textContent = `Nearest store: ${store.city}`;
        }, () => { $("#store-result").textContent = "Location access was denied"; }, { timeout: 5000 });
      });
      let dragged;
      const list = $("#favorites");
      list.addEventListener("dragstart", event => { dragged = event.target; event.dataTransfer.effectAllowed = "move"; });
      list.addEventListener("dragover", event => event.preventDefault());
      list.addEventListener("drop", event => {
        event.preventDefault();
        const target = event.target.closest("li");
        if (!dragged || !target || target === dragged) return;
        const after = [...list.children].indexOf(dragged) < [...list.children].indexOf(target);
        target[after ? "after" : "before"](dragged);
        toast(`Favorite order: ${[...list.children].map(li => li.textContent).join(", ")}`);
      });
    },

    async admin() {
      const stats = await api("/api/admin/stats");
      $("[data-testid=admin-stats]").textContent = `${stats.users} users · ${stats.orders} orders · ${money(stats.revenue)} revenue`;
      const { items } = await api("/api/admin/users");
      $("#users-table tbody").replaceChildren(...items.map(user => {
        const select = el("select", { "aria-label": `Role for ${user.name}` },
          ...["customer", "support", "admin"].map(role => el("option", { value: role, selected: role === user.role }, role)));
        return el("tr", {},
          el("th", { scope: "row" }, user.name), el("td", {}, user.email), el("td", {}, select),
          el("td", {}, el("button", {
            type: "button", "aria-label": `Save role for ${user.name}`,
            onclick: async () => {
              try {
                await api(`/api/admin/users/${user.id}`, { method: "PATCH", json: { role: select.value } });
                toast(`${user.name} is now ${select.value}`);
              } catch (error) { toast(error.message); }
            },
          }, "Save")));
      }));
    },
  };

  shell();
  Promise.resolve(handlers[page]?.()).catch(error => {
    console.error(error);
    toast(error.message);
  });
})();
