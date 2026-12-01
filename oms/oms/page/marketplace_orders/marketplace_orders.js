// Marketplace Orders: fetch orders from a marketplace through the Rust
// middleware, either for a date range or by a single order ID, and show them
// as a searchable table.
//
// The browser only talks to this site (oms.api.*). The middleware URL and API
// secret stay on the server, in Marketplace Middleware Settings.
//
// The middleware returns every marketplace's orders in one common format.
// from_common (bottom of this file) turns it into the shape this page draws;
// the order exactly as the marketplace sent it stays under "Raw JSON".

const MARKETPLACES = [
	{ value: "amazon", label: "Amazon" },
	{ value: "flipkart", label: "Flipkart" },
	{ value: "shopify", label: "Shopify" },
];
const PRESETS = [
	{ label: __("Today"), days: 0 },
	{ label: __("Last 7 days"), days: 6 },
	{ label: __("Last 30 days"), days: 29 },
	{ label: __("Last 60 days"), days: 59 },
];
// Rows drawn at once; "Show more" adds another batch.
const PAGE_SIZE = 100;

frappe.pages["marketplace-orders"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Marketplace Orders"),
		single_column: true,
	});
	page.add_inner_button(__("Request Log"), () =>
		frappe.set_route("List", "Marketplace Request Log")
	);
	page.add_inner_button(__("Settings"), () =>
		frappe.set_route("Form", "Marketplace Middleware Settings")
	);
	new MarketplaceOrders(page);
};

class MarketplaceOrders {
	constructor(page) {
		this.page = page;
		this.marketplace = "amazon";
		this.fetch_by = "range";
		this.orders = [];
		this.shown = PAGE_SIZE;

		this.$root = $('<div class="mo"></div>').appendTo(page.main);
		this.make_filters();
		this.$result = $('<div class="mo-result"></div>').appendTo(this.$root);
		this.show_state(
			"start",
			__("Pick a marketplace and fetch"),
			__("Orders are fetched live from the marketplace through the middleware.")
		);
	}

	// ----------------------------------------------------------------- filters

	make_filters() {
		const $card = $(`
			<div class="mo-card mo-filters">
				<div class="mo-field">
					<label>${__("Marketplace")}</label>
					<div class="mo-seg" data-name="marketplace">
						${MARKETPLACES.map(
							(m) =>
								`<button type="button" data-value="${m.value}">
									<span class="mo-dot mo-dot-${m.value}"></span>${m.label}
								</button>`
						).join("")}
					</div>
				</div>
				<div class="mo-field">
					<label>${__("Fetch by")}</label>
					<div class="mo-seg" data-name="fetch_by">
						<button type="button" data-value="range">${__("Date range")}</button>
						<button type="button" data-value="order">${__("Order ID")}</button>
					</div>
				</div>
				<div class="mo-inputs mo-by-range">
					<div class="mo-control" data-control="from_date"></div>
					<div class="mo-control" data-control="to_date"></div>
					<div class="mo-presets">
						${PRESETS.map(
							(p) =>
								`<button type="button" class="btn btn-xs btn-default" data-days="${p.days}">${p.label}</button>`
						).join("")}
					</div>
				</div>
				<div class="mo-inputs mo-by-order">
					<div class="mo-control mo-control-wide" data-control="order_id"></div>
				</div>
				<div class="mo-submit">
					<button type="button" class="btn btn-primary btn-sm mo-fetch">${__("Fetch orders")}</button>
				</div>
			</div>
		`).appendTo(this.$root);

		const control = (fieldname, df) =>
			frappe.ui.form.make_control({
				parent: $card.find(`[data-control="${fieldname}"]`),
				df: { fieldname, ...df },
				render_input: true,
			});
		this.from_date = control("from_date", { fieldtype: "Date", label: __("From") });
		this.to_date = control("to_date", { fieldtype: "Date", label: __("To") });
		this.order_id = control("order_id", {
			fieldtype: "Data",
			label: __("Order ID"),
			placeholder: __("Paste the marketplace's order ID"),
		});
		this.set_range(6);

		$card.on("click", ".mo-seg button", (e) => {
			const $button = $(e.currentTarget);
			this[$button.parent().data("name")] = $button.data("value");
			this.refresh_filters();
		});
		$card.on("click", ".mo-presets button", (e) => this.set_range($(e.currentTarget).data("days")));
		$card.on("click", ".mo-fetch", () => this.fetch());
		$card.on("keydown", "input", (e) => {
			if (e.key === "Enter") this.fetch();
		});

		this.$filters = $card;
		this.refresh_filters();
	}

	set_range(days_back) {
		const today = frappe.datetime.get_today();
		this.from_date.set_value(frappe.datetime.add_days(today, -days_back));
		this.to_date.set_value(today);
	}

	refresh_filters() {
		this.$filters.find(".mo-seg").each((_, seg) => {
			const current = this[$(seg).data("name")];
			$(seg)
				.find("button")
				.each((_, b) => $(b).toggleClass("active", $(b).data("value") === current));
		});
		this.$filters.find(".mo-by-range").toggle(this.fetch_by === "range");
		this.$filters.find(".mo-by-order").toggle(this.fetch_by === "order");
	}

	// ------------------------------------------------------------------- fetch

	fetch() {
		if (this.loading) return;
		let method, args;
		if (this.fetch_by === "order") {
			const order_id = (this.order_id.get_value() || "").trim();
			if (!order_id) {
				frappe.show_alert({ message: __("Enter an Order ID."), indicator: "orange" });
				this.order_id.$input.focus();
				return;
			}
			method = "oms.api.get_order";
			args = { marketplace: this.marketplace, order_id };
		} else {
			const from_date = this.from_date.get_value();
			const to_date = this.to_date.get_value();
			if (!from_date || !to_date) {
				frappe.show_alert({ message: __("Enter both From and To dates."), indicator: "orange" });
				return;
			}
			method = "oms.api.get_orders";
			args = { marketplace: this.marketplace, from_date, to_date };
		}

		this.set_loading(true);
		const started = Date.now();
		frappe.call({
			method,
			type: "GET",
			args,
			// Errors are shown in the page, not in a popup.
			silent: true,
			callback: (r) => {
				this.set_loading(false);
				if (r.message) this.show_orders(r.message, args, Date.now() - started);
			},
			error: (r) => {
				this.set_loading(false);
				this.show_state("error", __("Could not fetch orders"), error_text(r), true);
			},
		});
	}

	set_loading(loading) {
		this.loading = loading;
		this.$filters
			.find(".mo-fetch")
			.prop("disabled", loading)
			.text(loading ? __("Fetching…") : __("Fetch orders"));
		if (loading) {
			this.$result.html(`
				<div class="mo-card mo-loading">
					<div class="mo-loading-title">${__("Fetching from {0}…", [label_of(this.marketplace)])}</div>
					${'<div class="mo-skeleton"></div>'.repeat(6)}
				</div>
			`);
		}
	}

	// ------------------------------------------------------------------ result

	show_state(kind, title, text, with_links) {
		const links = with_links
			? `<div class="mo-state-actions">
					<a class="btn btn-default btn-sm" href="/app/marketplace-middleware-settings">${__("Open Settings")}</a>
					<a class="btn btn-default btn-sm" href="/app/marketplace-request-log">${__("View Request Log")}</a>
				</div>`
			: "";
		this.$result.html(`
			<div class="mo-card mo-state mo-state-${kind}">
				<div class="mo-state-icon">${STATE_ICONS[kind] || ""}</div>
				<div class="mo-state-title">${esc(title)}</div>
				<div class="mo-state-text">${esc(text)}</div>
				${links}
			</div>
		`);
	}

	show_orders(data, args, elapsed_ms) {
		const response = data.response || {};
		const list = response.orders || (response.order ? [response.order] : []);
		this.orders = list.map((order, index) => ({
			...from_common(order),
			raw: order.raw === undefined ? order : order.raw,
			index,
		}));
		this.orders.sort((a, b) => (b.time || 0) - (a.time || 0));
		this.shown = PAGE_SIZE;
		this.data = data;

		if (!this.orders.length) {
			const where = label_of(args.marketplace);
			this.show_state(
				"empty",
				__("No orders found"),
				args.order_id
					? __("{0} has no order with the ID {1}.", [where, args.order_id])
					: __("{0} has no orders placed between {1} and {2}.", [
							where,
							frappe.datetime.str_to_user(args.from_date),
							frappe.datetime.str_to_user(args.to_date),
					  ])
			);
			this.$result.append(this.technical_html());
			this.bind_result();
			return;
		}

		const statuses = [...new Set(this.orders.map((o) => o.status).filter(Boolean))].sort();
		const units = this.orders.reduce((sum, o) => sum + o.units, 0);
		const sandbox = response.source === "sandbox";

		this.$result.html(`
			${
				sandbox
					? notice("orange", __("Sandbox data"), __("These are the marketplace's mock orders. The requested dates are ignored."))
					: ""
			}
			${
				response.complete === false
					? notice("red", __("Incomplete"), __("The marketplace had more orders than one fetch returns. Use a shorter date range to get the rest."))
					: ""
			}
			<div class="mo-tiles">
				${tile(__("Orders"), this.orders.length.toLocaleString())}
				${tile(__("Units"), units.toLocaleString())}
				${tile(__("Order value"), totals_text(this.orders))}
				${tile(
					__("Source"),
					`<span class="mo-dot mo-dot-${esc(args.marketplace)}"></span>${esc(label_of(args.marketplace))}
					 <span class="indicator-pill ${sandbox ? "orange" : "green"}">${sandbox ? __("Sandbox") : __("Live")}</span>`,
					__("Fetched in {0}s", [(elapsed_ms / 1000).toFixed(1)])
				)}
			</div>
			<div class="mo-card mo-table-card">
				<div class="mo-toolbar">
					<input type="text" class="form-control input-xs mo-search" placeholder="${__("Search order ID, customer, SKU or item")}">
					<select class="form-control input-xs mo-status">
						<option value="">${__("All statuses")}</option>
						${statuses.map((s) => `<option value="${esc(s)}">${esc(pretty(s))}</option>`).join("")}
					</select>
					<span class="mo-count"></span>
				</div>
				<div class="mo-table-wrap">
					<table class="mo-table">
						<thead>
							<tr>
								<th>${__("Order")}</th>
								<th>${__("Placed")}</th>
								<th>${__("Items")}</th>
								<th>${__("Status")}</th>
								<th class="mo-num">${__("Qty")}</th>
								<th class="mo-num">${__("Total")}</th>
								<th></th>
							</tr>
						</thead>
						<tbody></tbody>
					</table>
				</div>
				<div class="mo-more"></div>
			</div>
			${this.technical_html()}
		`);
		this.bind_result();
		this.render_rows();
		// A single order (fetch by ID) opens straight away.
		if (this.orders.length === 1) this.$result.find("tr.mo-row").trigger("click");
	}

	// $result itself stays across fetches, so its handlers are replaced each time.
	bind_result() {
		const $r = this.$result.off(".mo");
		$r.on(
			"input.mo",
			".mo-search",
			frappe.utils.debounce(() => this.render_rows(true), 150)
		);
		$r.on("change.mo", ".mo-status", () => this.render_rows(true));
		$r.on("click.mo", ".mo-more button", () => {
			this.shown += PAGE_SIZE;
			this.render_rows();
		});
		$r.on("click.mo", "tr.mo-row", (e) => {
			if (window.getSelection().toString()) return; // the user is selecting text
			this.toggle_detail($(e.currentTarget));
		});
		$r.on("click.mo", "[data-copy]", (e) => {
			const target = $(e.currentTarget).data("copy");
			const text =
				target === "response"
					? JSON.stringify(this.data.response, null, 2)
					: JSON.stringify(this.orders.find((o) => o.index === Number(target)).raw, null, 2);
			frappe.utils.copy_to_clipboard(text);
		});
		$r.on("click.mo", ".mo-raw-toggle", (e) => {
			const $detail = $(e.currentTarget).closest(".mo-detail");
			const order = this.orders.find((o) => o.index === Number($detail.data("index")));
			const $raw = $detail.find(".mo-raw");
			if (!$raw.text()) $raw.text(JSON.stringify(order.raw, null, 2));
			$raw.toggle();
		});
	}

	render_rows(reset) {
		if (reset) this.shown = PAGE_SIZE;
		const query = (this.$result.find(".mo-search").val() || "").trim().toLowerCase();
		const status = this.$result.find(".mo-status").val();
		const matches = this.orders.filter(
			(o) => (!status || o.status === status) && (!query || o.search.includes(query))
		);

		this.$result.find(".mo-table > tbody").html(
			matches.length
				? matches.slice(0, this.shown).map(row_html).join("")
				: `<tr><td colspan="7" class="mo-no-match">${__("No orders match this filter.")}</td></tr>`
		);
		this.$result
			.find(".mo-count")
			.text(
				matches.length === this.orders.length
					? __("{0} orders", [this.orders.length])
					: __("{0} of {1} orders", [matches.length, this.orders.length])
			);
		this.$result
			.find(".mo-more")
			.html(
				matches.length > this.shown
					? `<button class="btn btn-default btn-sm">${__("Show {0} more", [
							Math.min(PAGE_SIZE, matches.length - this.shown),
					  ])}</button>`
					: ""
			);
	}

	toggle_detail($row) {
		const $next = $row.next(".mo-detail-row");
		$row.toggleClass("open", !$next.length);
		if ($next.length) {
			$next.remove();
			return;
		}
		const order = this.orders.find((o) => o.index === Number($row.data("index")));
		$row.after(`<tr class="mo-detail-row"><td colspan="7">${detail_html(order)}</td></tr>`);
	}

	// The request as the server sent it (secret already masked) and the full answer.
	technical_html() {
		const request = this.data.request || {};
		const lines = [`${request.method} ${request.url}`];
		for (const [name, value] of Object.entries(request.headers || {})) {
			lines.push(`${name}: ${value}`);
		}
		return `
			<details class="mo-card mo-technical">
				<summary>${__("Technical details")}<span class="mo-muted">${__("request sent and raw response")}</span></summary>
				<h6>${__("Request")}</h6>
				<pre>${esc(lines.join("\n"))}</pre>
				<h6>
					${__("Response ({0})", [esc(this.data.status)])}
					<button class="btn btn-xs btn-default" data-copy="response">${__("Copy JSON")}</button>
				</h6>
				<pre class="mo-pre-tall">${esc(JSON.stringify(this.data.response, null, 2))}</pre>
			</details>
		`;
	}
}

// ------------------------------------------------------------------ rendering
// Everything from a marketplace goes through esc(), so it is never read as HTML.

const esc = (value) => frappe.utils.escape_html(value == null ? "" : String(value));
const label_of = (marketplace) =>
	(MARKETPLACES.find((m) => m.value === marketplace) || { label: marketplace }).label;

const STATE_ICONS = {
	start: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7l9-4 9 4-9 4-9-4z"/><path d="M3 7v10l9 4 9-4V7"/><path d="M12 11v10"/></svg>',
	empty: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></svg>',
	error: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5"/><path d="M12 16.5h.01"/></svg>',
};

function notice(color, title, text) {
	return `<div class="mo-notice mo-notice-${color}"><strong>${esc(title)}</strong> ${esc(text)}</div>`;
}

// `value_html` is already-safe HTML built by the caller.
function tile(label, value_html, hint) {
	return `<div class="mo-card mo-tile">
		<div class="mo-tile-label">${esc(label)}</div>
		<div class="mo-tile-value">${value_html}</div>
		${hint ? `<div class="mo-tile-hint">${esc(hint)}</div>` : ""}
	</div>`;
}

function row_html(order) {
	const first = order.items[0] || {};
	const more = order.items.length - 1;
	const sub = [first.sku, more > 0 ? __("+{0} more", [more]) : ""].filter(Boolean).join(" · ");
	return `<tr class="mo-row" data-index="${order.index}">
		<td>
			<div class="mo-strong mo-mono">${esc(order.id || "—")}</div>
			${order.customer ? `<div class="mo-sub">${esc(order.customer)}</div>` : ""}
		</td>
		<td class="mo-nowrap">
			<div>${esc(format_date(order.date))}</div>
			<div class="mo-sub">${esc(format_time(order.date))}</div>
		</td>
		<td class="mo-items-cell">
			<div class="mo-clip" title="${esc(first.title)}">${esc(first.title || "—")}</div>
			${sub ? `<div class="mo-sub mo-clip">${esc(sub)}</div>` : ""}
		</td>
		<td>${status_pill(order.status)}</td>
		<td class="mo-num">${order.units}</td>
		<td class="mo-num mo-strong mo-nowrap">${esc(format_money(order.total))}</td>
		<td class="mo-chevron"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6l4 4 4-4"/></svg></td>
	</tr>`;
}

function detail_html(order) {
	const items = order.items
		.map(
			(item) => `<tr>
				<td>
					<div class="mo-item">
						${item.image ? `<img class="mo-thumb" src="${esc(item.image)}" alt="" loading="lazy">` : ""}
						<div>
							<div>${esc(item.title || "—")}</div>
							${item.sku ? `<div class="mo-sub mo-mono">${esc(item.sku)}</div>` : ""}
							${item.details ? `<div class="mo-sub">${esc(item.details)}</div>` : ""}
						</div>
					</div>
				</td>
				<td class="mo-num">${esc(item.qty)}</td>
				<td class="mo-num mo-nowrap">${esc(format_money(item.amount))}</td>
			</tr>`
		)
		.join("");
	const facts = order.facts
		.filter(([, value]) => value)
		.map(([label, value]) => `<dt>${esc(label)}</dt><dd>${esc(value)}</dd>`)
		.join("");

	return `<div class="mo-detail" data-index="${order.index}">
		<div class="mo-detail-grid">
			<div>
				<h6>${__("Items")}</h6>
				<table class="mo-items">
					<thead><tr><th>${__("Item")}</th><th class="mo-num">${__("Qty")}</th><th class="mo-num">${__("Amount")}</th></tr></thead>
					<tbody>${items || `<tr><td colspan="3" class="mo-sub">${__("No items in this order.")}</td></tr>`}</tbody>
				</table>
			</div>
			<div>
				<h6>${__("Details")}</h6>
				<dl class="mo-facts">${facts || `<dd class="mo-sub">${__("No further details.")}</dd>`}</dl>
			</div>
		</div>
		<div class="mo-detail-actions">
			<button class="btn btn-xs btn-default mo-raw-toggle">${__("Raw JSON")}</button>
			<button class="btn btn-xs btn-default" data-copy="${order.index}">${__("Copy JSON")}</button>
		</div>
		<pre class="mo-raw" style="display: none"></pre>
	</div>`;
}

// "READY_TO_DISPATCH" -> "Ready to dispatch"
function pretty(status) {
	const text = String(status || "").replace(/_/g, " ").toLowerCase();
	return text.charAt(0).toUpperCase() + text.slice(1);
}

// Colour by meaning. Order matters: "unshipped" must not match "shipped".
const STATUS_TONES = [
	["red", /cancel|fail|return|reject|refund/],
	["orange", /unship|unfulfil|pending|hold|approved|progress|await|scheduled|open/],
	["blue", /partial|transit|packed|ready|pickup|dispatch/],
	["green", /ship|deliver|fulfil|complete|paid/],
];
function status_pill(status) {
	if (!status) return '<span class="mo-sub">—</span>';
	const lower = String(status).toLowerCase();
	const tone = (STATUS_TONES.find(([, pattern]) => pattern.test(lower)) || ["gray"])[0];
	return `<span class="indicator-pill ${tone} mo-nowrap">${esc(pretty(status))}</span>`;
}

function format_money(money) {
	if (!money) return "—";
	try {
		return new Intl.NumberFormat(undefined, { style: "currency", currency: money.currency }).format(money.amount);
	} catch (e) {
		// No (or an unknown) currency code.
		return `${money.amount.toFixed(2)} ${money.currency || ""}`.trim();
	}
}

// One sum per currency, so different currencies are never added together.
function totals_text(orders) {
	const sums = {};
	for (const { total } of orders) {
		if (total) sums[total.currency] = (sums[total.currency] || 0) + total.amount;
	}
	const parts = Object.entries(sums).map(([currency, amount]) => format_money({ amount, currency }));
	return esc(parts.join(" · ") || "—");
}

function format_date(value) {
	const date = new Date(value);
	if (!value || isNaN(date)) return value || "—";
	return date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
function format_time(value) {
	const date = new Date(value);
	if (!value || isNaN(date)) return "";
	return date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}
function format_datetime(value) {
	return value ? [format_date(value), format_time(value)].filter(Boolean).join(", ") : "";
}

// The server's message for a failed call, as plain text.
function error_text(r) {
	try {
		const messages = JSON.parse((r && r._server_messages) || "[]").map((m) => {
			const message = JSON.parse(m).message;
			return $("<div>").html(message).text();
		});
		if (messages.length) return messages.join(" ");
	} catch (e) {
		// fall through
	}
	return __("The request did not complete. Check your connection and try again.");
}

// ------------------------------------------------------------ common format
// The middleware answers every marketplace in one common order format (see
// the middleware's src/marketplace/order.rs): the same fields whether the
// order came from Amazon, Flipkart or Shopify, null where a marketplace has
// no such data. Amounts are decimal text in `currency`; times are UTC.
// from_common returns what this page draws:
//   { id, date, status, customer, items: [{ title, sku, qty, amount, image,
//     details }], total, facts: [[label, value]], units, time, search }

function to_money(amount, currency) {
	const number = parseFloat(amount);
	return isNaN(number) ? null : { amount: number, currency: currency || "" };
}
const join = (parts, separator = ", ") => parts.filter(Boolean).join(separator);

function finish(order) {
	order.items = order.items || [];
	order.units = order.items.reduce((sum, item) => sum + (Number(item.qty) || 0), 0);
	order.time = Date.parse(order.date) || 0;
	order.search = [
		order.id,
		order.customer,
		order.status,
		...order.items.flatMap((item) => [item.title, item.sku]),
	]
		.filter(Boolean)
		.join(" ")
		.toLowerCase();
	return order;
}

function from_common(o) {
	const money = (amount) => to_money(amount, o.currency);
	const money_text = (amount) => (money(amount) ? format_money(money(amount)) : "");
	const fulfillment = o.fulfillment || {};
	const to = o.ship_to || {};
	// Shopify IDs ("gid://shopify/...") mean nothing to a person: not shown.
	const readable_id = (id) => (id && !id.startsWith("gid://") ? id : "");
	const percent = (rate) => (rate || rate === 0 ? `${rate}%` : "");
	const lines = (list, fn) => (list || []).map(fn).filter(Boolean).join("\n");

	const shipments = lines(o.shipments, (s) =>
		join(
			[
				s.name || (s.tracking_number ? "" : readable_id(s.shipment_id)),
				s.carrier,
				s.service,
				s.tracking_number,
				pretty(s.status),
				s.delivered_at
					? __("delivered {0}", [format_datetime(s.delivered_at)])
					: s.shipped_at
					? __("shipped {0}", [format_datetime(s.shipped_at)])
					: "",
			],
			" · "
		)
	);
	// A warehouse by name and town where known, else by its ID (Flipkart).
	const ship_from = lines(
		o.ship_from,
		(l) =>
			// A trailing comma in the name ("4/1, 3rd Street,") would double up.
			join([(l.name || "").replace(/[,\s]+$/, ""), l.city, l.state, l.postal_code, l.country]) ||
			readable_id(l.location_id)
	);
	const address = (a) =>
		a
			? join(
					[
						a.name,
						a.company,
						join([a.line1, a.line2, a.line3]),
						a.landmark,
						join([a.district, a.city, a.state, a.postal_code, a.country]),
						a.phone,
					],
					"\n"
			  )
			: "";
	const shipping_address = address(o.shipping_address) || join([to.city, to.state, to.postal_code, to.country]);
	const billing_address = address(o.billing_address);
	const discounts = lines(o.discounts, (d) =>
		join([d.code || d.title, pretty(d.kind), money_text(d.amount) || percent(d.percentage)], " · ")
	);
	const taxes = lines(o.tax_lines, (t) => join([t.title, percent(t.rate_percent), money_text(t.amount)], " · "));
	const shipping_lines = lines(o.shipping_lines, (l) =>
		join([l.title, l.carrier, money_text(l.discounted_price || l.price)], " · ")
	);
	const refunds = lines(o.refunds, (r) => join([format_datetime(r.refunded_at), money_text(r.amount), r.note], " · "));
	const invoice = o.invoice ? join([o.invoice.number, format_date(o.invoice.date)], " · ") : "";
	const attributes = lines(o.attributes, (a) => join([pretty(a.name), a.value], ": "));

	return finish({
		id: o.order_id,
		date: o.ordered_at,
		// The marketplace's own words, as before ("Ready to dispatch").
		status: o.marketplace_status || o.status,
		customer: o.customer || "",
		items: (o.items || []).map((item) => ({
			title: item.title,
			sku: item.sku,
			qty: item.quantity,
			amount: money(item.line_total) || money(item.unit_price),
			// Only web addresses; anything else is not shown.
			image: /^https:\/\//.test(item.image_url || "") ? item.image_url : "",
			details: join(
				[
					item.variant && !(item.title || "").includes(item.variant) ? item.variant : "",
					item.vendor,
					readable_id(item.listing_id),
					readable_id(item.product_id),
					item.hsn_code ? `HSN ${item.hsn_code}` : "",
					item.condition ? pretty(item.condition) : "",
					item.unit_price ? __("{0} each", [money_text(item.unit_price)]) : "",
					item.discount && parseFloat(item.discount) ? __("discount {0}", [money_text(item.discount)]) : "",
					item.tax && parseFloat(item.tax) ? __("tax {0}", [money_text(item.tax)]) : "",
					item.fulfilled_quantity != null && item.fulfilled_quantity !== item.quantity
						? __("{0} shipped", [item.fulfilled_quantity])
						: "",
					item.status && item.status !== o.marketplace_status ? pretty(item.status) : "",
					item.cancel_reason ? pretty(item.cancel_reason) : "",
					item.gift_message ? __("Gift: {0}", [item.gift_message]) : "",
				],
				" · "
			),
		})),
		total: money(o.total),
		facts: [
			[__("Status"), join([pretty(o.status), o.test ? __("Test order") : ""], " · ")],
			// Who placed it, when that is not who it goes to (a gift).
			[__("Ordered by"), o.account_name && o.account_name !== o.customer ? o.account_name : ""],
			[__("Email"), o.email],
			[__("Phone"), o.phone],
			[__("Buyer tax ID"), o.buyer_tax_id],
			[__("Channel"), fulfillment.channel],
			[__("Payment"), join([pretty(o.payment_status), (o.payment_method || "").toUpperCase()], " · ")],
			[__("Paid with"), (o.payment_methods || []).join(", ")],
			[__("Fulfilled by"), pretty(fulfillment.fulfilled_by)],
			[__("Service level"), pretty(fulfillment.service_level)],
			[__("Shipping method"), shipping_lines],
			[__("Dispatch after"), format_datetime(fulfillment.dispatch_after)],
			[__("Ship by"), format_datetime(fulfillment.ship_by)],
			[__("Deliver by"), format_datetime(fulfillment.deliver_by)],
			[__("Ship from"), ship_from],
			[__("Ship to"), shipping_address],
			// Only when it is not the same as the delivery address.
			[__("Bill to"), billing_address && billing_address !== address(o.shipping_address) ? billing_address : ""],
			[__("Shipments"), shipments],
			[__("Subtotal"), money_text(o.subtotal)],
			[__("Discount"), money_text(o.discount)],
			[__("Discounts"), discounts],
			[__("Shipping"), money_text(o.shipping)],
			[__("Tax"), join([money_text(o.tax), o.taxes_included ? __("included in prices") : ""], " · ")],
			[__("Taxes"), taxes],
			[__("Refunded"), parseFloat(o.refunded) ? money_text(o.refunded) : ""],
			[__("Refunds"), refunds],
			[__("Invoice"), invoice],
			[__("Programs"), (o.programs || []).map(pretty).join(", ")],
			[__("Tags"), (o.tags || []).join(", ")],
			[__("Note"), o.note],
			[__("Other details"), attributes],
			[__("Cancelled"), join([format_datetime(o.cancelled_at), pretty(o.cancel_reason)], " · ")],
			[__("Closed"), format_datetime(o.closed_at)],
			[__("Last updated"), format_datetime(o.updated_at)],
		],
	});
}
