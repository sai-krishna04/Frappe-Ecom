// Marketplace Orders: fetch orders from a marketplace (or from every seller on
// all of them at once) through the Rust middleware, either for a date range of
// at most 30 days, optionally only those in one shipment status, or by a
// single order ID, and show them as a searchable table.
//
// The browser only talks to this site (frappe_ecom.api.*). The middleware URL and API
// secret stay on the server, in Marketplace Middleware Settings.
//
// The middleware returns every marketplace's orders in one common format.
// from_summary (bottom of this file) turns it into the shape this page draws;
// the order exactly as the marketplace sent it stays under "Raw JSON".

const MARKETPLACES = [
	{ value: "amazon", label: "Amazon" },
	{ value: "flipkart", label: "Flipkart" },
	{ value: "shopify", label: "Shopify" },
];
// "All": every seller on every marketplace, fetched at the same time.
const ALL = { value: "all", label: __("All") };
const PRESETS = [
	{ label: __("Today"), days: 0 },
	{ label: __("Last 7 days"), days: 6 },
	{ label: __("Last 15 days"), days: 14 },
	{ label: __("Last 30 days"), days: 29 },
];
// The longest date range fetched at once, both days counted (the server
// refuses longer ones too).
const MAX_DAYS = 30;
// The shipment status every marketplace's orders are given in common.
const SHIPMENT_STATES = [
	["not_shipped", __("Not shipped")],
	["ready_to_ship", __("Ready to ship")],
	["in_transit", __("In transit")],
	["out_for_delivery", __("Out for delivery")],
	["delivered", __("Delivered")],
	["delivery_failed", __("Delivery failed")],
	["return_requested", __("Return requested")],
	["returning", __("Returning")],
	["returned", __("Returned")],
	["cancelled", __("Cancelled")],
	["lost", __("Lost")],
	["unknown", __("Unknown")],
];
const shipment_label = (state) => (SHIPMENT_STATES.find(([v]) => v === state) || [state, pretty(state)])[1];
// Rows drawn at once; "Show more" adds another batch.
const PAGE_SIZE = 100;

frappe.pages["marketplace-orders"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Marketplace Orders"),
		single_column: true,
	});
	// Logs and settings are for System Managers only.
	if (frappe.user.has_role("System Manager")) {
		page.add_inner_button(__("Request Log"), () =>
			frappe.set_route("List", "Marketplace Request Log")
		);
		page.add_inner_button(__("Settings"), () =>
			frappe.set_route("Form", "Marketplace Middleware Settings")
		);
	}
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
		// Shown over results fetched with other filters than those now set.
		this.$stale = $(`
			<div class="mo-notice mo-notice-orange mo-stale-note">
				<span><strong>${__("Filters changed.")}</strong> ${__("These results are for the earlier filters.")}</span>
				<button type="button" class="btn btn-xs btn-primary">${__("Fetch orders")}</button>
			</div>
		`)
			.hide()
			.appendTo(this.$root);
		this.$stale.on("click", "button", () => this.fetch());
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
						${[...MARKETPLACES, ALL].map(
							(m) =>
								`<button type="button" data-value="${m.value}">
									${m.value === "all" ? "" : `<span class="mo-dot mo-dot-${m.value}"></span>`}${m.label}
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
				<div class="mo-inputs mo-seller">
					<div class="mo-control mo-control-wide" data-control="seller"></div>
				</div>
				<div class="mo-inputs mo-by-range">
					<div class="mo-control" data-control="from_date"></div>
						<div class="mo-control" data-control="to_date"></div>
						<div class="mo-control" data-control="shipment_status"></div>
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
				df: { fieldname, change: () => this.check_stale(), ...df },
				render_input: true,
			});
		this.from_date = control("from_date", { fieldtype: "Date", label: __("From") });
		this.to_date = control("to_date", { fieldtype: "Date", label: __("To") });
		this.shipment_status = control("shipment_status", {
			fieldtype: "Select",
			label: __("Shipment status"),
			options: [{ value: "", label: __("Any status") }, ...SHIPMENT_STATES.map(([value, label]) => ({ value, label }))],
		});
		this.order_id = control("order_id", {
			fieldtype: "Data",
			label: __("Order ID"),
			placeholder: __("Paste the marketplace's order ID"),
		});
		// Needed only when there are several accounts on the marketplace.
		this.seller = control("seller", {
			fieldtype: "Link",
			options: "Marketplace Seller",
			label: __("Seller"),
			placeholder: __("Any (if there is only one)"),
			get_query: () => ({ filters: { marketplace: this.marketplace_label() } }),
		});
		this.set_range(6);

		$card.on("click", ".mo-seg button", (e) => {
			const $button = $(e.currentTarget);
			const name = $button.parent().data("name");
			if (name === "marketplace" && this.marketplace !== $button.data("value")) {
				this.seller.set_value("");
			}
			this[name] = $button.data("value");
			this.refresh_filters();
		});
		$card.on("click", ".mo-presets button", (e) => this.set_range($(e.currentTarget).data("days")));
		$card.on("click", ".mo-fetch", () => this.fetch());
		// Typing counts at once, not only when the field is left.
		$card.on("input change", "input, select", () => this.check_stale());
		$card.on("keydown", "input", (e) => {
			if (e.key === "Enter") this.fetch();
		});

		this.$filters = $card;
		this.refresh_filters();
	}

	marketplace_label() {
		return (MARKETPLACES.find((m) => m.value === this.marketplace) || {}).label;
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
		// One order ID belongs to one marketplace: "All" fetches by date only.
		const all = this.marketplace === "all";
		if (all && this.fetch_by === "order") {
			this.fetch_by = "range";
			return this.refresh_filters();
		}
		this.$filters.find('.mo-seg[data-name="fetch_by"] button[data-value="order"]').prop("disabled", all);
		this.$filters.find(".mo-seller").toggle(!all);
		this.$filters.find(".mo-by-range").toggle(this.fetch_by === "range");
		this.$filters.find(".mo-by-order").toggle(this.fetch_by === "order");
		this.check_stale();
	}

	// The filters that decide what a fetch returns, as one comparable value.
	filter_key() {
		if (this.fetch_by === "order") {
			return JSON.stringify([this.marketplace, "order", this.seller.get_value() || "", (this.order_id.get_value() || "").trim()]);
		}
		return JSON.stringify([
			this.marketplace,
			"range",
			this.from_date.get_value() || "",
			this.to_date.get_value() || "",
			this.shipment_status.get_value() || "",
			this.marketplace === "all" ? "" : this.seller.get_value() || "",
		]);
	}

	// Grey out the results while the filters differ from those they were
	// fetched with (changing them back undoes it).
	check_stale() {
		if (!this.$result || !this.fetched_key || this.loading) return;
		const stale = this.filter_key() !== this.fetched_key;
		this.$result.toggleClass("mo-stale", stale);
		this.$stale.toggle(stale);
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
			method = "frappe_ecom.api.get_order";
			args = { marketplace: this.marketplace, order_id, seller: this.seller.get_value() || null };
		} else {
			const from_date = this.from_date.get_value();
			const to_date = this.to_date.get_value();
			if (!from_date || !to_date) {
				frappe.show_alert({ message: __("Enter both From and To dates."), indicator: "orange" });
				return;
			}
			if (frappe.datetime.get_day_diff(to_date, from_date) < 0) {
				frappe.show_alert({ message: __("From cannot be after To."), indicator: "orange" });
				return;
			}
			if (frappe.datetime.get_day_diff(to_date, from_date) + 1 > MAX_DAYS) {
				frappe.show_alert({ message: __("Pick at most {0} days.", [MAX_DAYS]), indicator: "orange" });
				return;
			}
			method = "frappe_ecom.api.get_orders";
			args = {
				marketplace: this.marketplace,
				from_date,
				to_date,
				status: this.shipment_status.get_value() || null,
				seller: this.marketplace === "all" ? null : this.seller.get_value() || null,
			};
		}

		this.fetched_key = this.filter_key();
		this.set_loading(true);
		const started = Date.now();
		const done = (results) => {
			this.set_loading(false);
			this.show_orders(results, args, Date.now() - started);
		};
		if (this.marketplace !== "all") {
			call_one(method, args, { marketplace: this.marketplace }).then((result) => {
				if (result.data) return done([result]);
				this.set_loading(false);
				this.show_state("error", __("Could not fetch orders"), result.error, true);
			});
			return;
		}
		// Every seller at the same time; one that fails does not hide the others.
		frappe
			.xcall("frappe_ecom.api.get_fetch_targets", {}, "GET")
			.then((targets) => {
				if (!targets.length) {
					this.set_loading(false);
					this.show_state("error", __("No sellers"), __("There is no seller you can fetch orders from."), true);
					return;
				}
				return Promise.all(
					targets.map((target) =>
						call_one(method, { ...args, marketplace: target.marketplace, seller: target.seller }, target)
					)
				).then(done);
			})
			.catch((r) => {
				this.set_loading(false);
				this.show_state("error", __("Could not fetch orders"), error_text(r), true);
			});
	}

	set_loading(loading) {
		this.loading = loading;
		if (loading) {
			this.$result.removeClass("mo-stale");
			this.$stale.hide();
		}
		this.$filters
			.find(".mo-fetch")
			.prop("disabled", loading)
			.text(loading ? __("Fetching…") : __("Fetch orders"));
		if (loading) {
			this.$result.html(`
				<div class="mo-card mo-loading">
					<div class="mo-loading-title">${
						this.marketplace === "all"
							? __("Fetching from every marketplace…")
							: __("Fetching from {0}…", [label_of(this.marketplace)])
					}</div>
					${'<div class="mo-skeleton"></div>'.repeat(6)}
				</div>
			`);
		}
	}

	// ------------------------------------------------------------------ result

	show_state(kind, title, text, with_links) {
		const links = with_links && frappe.user.has_role("System Manager")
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

	// `results`: one { target: { marketplace, seller }, data | error } per
	// seller asked (one, or every seller for "All").
	show_orders(results, args, elapsed_ms) {
		const fetched = results.filter((r) => r.data);
		const failed = results.filter((r) => !r.data);
		this.multi = args.marketplace === "all";
		this.columns = this.multi ? 8 : 7;
		// The request and raw answer are shown for a single fetch only.
		this.data = !this.multi && fetched.length === 1 ? fetched[0].data : null;
		const list = fetched.flatMap(({ target, data }) => {
			const response = data.response || {};
			const orders = response.orders || (response.order ? [response.order] : []);
			return orders.map((order) => ({ order, marketplace: target.marketplace }));
		});
		this.orders = list.map(({ order, marketplace }, index) => ({
			...from_summary(order),
			marketplace,
			raw: order.raw === undefined ? order : order.raw,
			index,
		}));
		this.orders.sort((a, b) => (b.time || 0) - (a.time || 0));
		this.shown = PAGE_SIZE;

		const failures = failed
			.map((r) => notice("red", __("{0} failed", [r.target.seller || label_of(r.target.marketplace)]), r.error))
			.join("");
		const status_text = args.status ? shipment_label(args.status).toLowerCase() + " " : "";
		if (!this.orders.length) {
			if (!fetched.length) {
				this.show_state("error", __("Could not fetch orders"), failed.map((r) => r.error).join(" "), true);
				return;
			}
			const where = this.multi ? __("No marketplace") : label_of(args.marketplace);
			this.show_state(
				"empty",
				__("No orders found"),
				args.order_id
					? __("{0} has no order with the ID {1}.", [where, args.order_id])
					: __("{0} has no {1}orders placed between {2} and {3}.", [
							where,
							status_text,
							frappe.datetime.str_to_user(args.from_date),
							frappe.datetime.str_to_user(args.to_date),
					  ])
			);
			this.$result.prepend(failures);
			this.$result.append(this.technical_html());
			this.bind_result();
			return;
		}

		const statuses = [...new Set(this.orders.map((o) => o.shipment).filter(Boolean))].sort();
		const units = this.orders.reduce((sum, o) => sum + o.units, 0);
		const sandbox = fetched.some((r) => (r.data.response || {}).source === "sandbox");
		const incomplete = fetched.filter((r) => (r.data.response || {}).complete === false);
		const sources = [...new Set(fetched.map((r) => r.target.marketplace))];

		this.$result.html(`
			${failures}
			${
				sandbox
					? notice("orange", __("Sandbox data"), __("These are the marketplace's mock orders. The requested dates are ignored."))
					: ""
			}
			${
				incomplete.length
					? notice(
							"red",
							__("Incomplete"),
							__("{0} had more orders than one fetch returns. Use a shorter date range to get the rest.", [
								incomplete.map((r) => label_of(r.target.marketplace)).join(", "),
							])
					  )
					: ""
			}
			<div class="mo-tiles">
				${tile(__("Orders"), this.orders.length.toLocaleString())}
				${tile(__("Units"), units.toLocaleString())}
				${tile(__("Order value"), totals_text(this.orders))}
				${tile(
					__("Source"),
					`${sources.map((m) => `<span class="mo-dot mo-dot-${esc(m)}"></span>${esc(label_of(m))}`).join(" ")}
					 <span class="indicator-pill ${sandbox ? "orange" : "green"}">${sandbox ? __("Sandbox") : __("Live")}</span>`,
					__("Fetched in {0}s", [(elapsed_ms / 1000).toFixed(1)])
				)}
			</div>
			<div class="mo-card mo-table-card">
				<div class="mo-toolbar">
					<input type="text" class="form-control input-xs mo-search" placeholder="${__("Search order ID, customer, SKU or item")}">
					<select class="form-control input-xs mo-status">
						<option value="">${__("All shipment statuses")}</option>
						${statuses.map((s) => `<option value="${esc(s)}">${esc(shipment_label(s))}</option>`).join("")}
					</select>
					<span class="mo-count"></span>
				</div>
				<div class="mo-table-wrap">
					<table class="mo-table">
						<thead>
							<tr>
								${this.multi ? `<th>${__("Marketplace")}</th>` : ""}
								<th>${__("Order")}</th>
								<th>${__("Placed")}</th>
								<th>${__("Items")}</th>
								<th>${__("Status")}</th>
								<th>${__("Shipment")}</th>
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
		// ("toggle" does not bubble, so the click on the heading is used.)
		$r.on("click.mo", "details.mo-technical > summary", (e) => {
			const $pre = $(e.currentTarget).closest("details").find(".mo-response");
			if (!$pre.text()) $pre.text(JSON.stringify(this.data.response, null, 2));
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
			(o) => (!status || o.shipment === status) && (!query || o.search.includes(query))
		);

		this.$result.find(".mo-table > tbody").html(
			matches.length
				? matches
						.slice(0, this.shown)
						.map((o) => row_html(o, this.multi))
						.join("")
				: `<tr><td colspan="${this.columns}" class="mo-no-match">${__("No orders match this filter.")}</td></tr>`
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
		$row.after(`<tr class="mo-detail-row"><td colspan="${this.columns}">${detail_html(order)}</td></tr>`);
	}

	// The request as the server sent it (secret already masked) and the full answer.
	technical_html() {
		// Only System Managers get the request part; the response is drawn
		// when the section is opened (a large answer would freeze the tab).
		if (!frappe.user.has_role("System Manager") || !this.data) return "";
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
				<pre class="mo-pre-tall mo-response"></pre>
			</details>
		`;
	}
}

// ------------------------------------------------------------------ rendering
// Everything from a marketplace goes through esc(), so it is never read as HTML.

const esc = (value) => frappe.utils.escape_html(value == null ? "" : String(value));
const label_of = (marketplace) =>
	marketplace === "all"
		? __("All marketplaces")
		: (MARKETPLACES.find((m) => m.value === marketplace) || { label: marketplace }).label;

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

function row_html(order, multi) {
	const first = order.items[0] || {};
	const more = order.items.length - 1;
	const sub = [first.sku, more > 0 ? __("+{0} more", [more]) : ""].filter(Boolean).join(" · ");
	const marketplace = multi
		? `<td class="mo-nowrap"><span class="mo-dot mo-dot-${esc(order.marketplace)}"></span>${esc(label_of(order.marketplace))}</td>`
		: "";
	return `<tr class="mo-row" data-index="${order.index}">
		${marketplace}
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
		<td>${shipment_cell(order)}</td>
		<td class="mo-num">${order.units}</td>
		<td class="mo-num mo-strong mo-nowrap">${esc(format_money(order.total))}</td>
		<td class="mo-chevron"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6l4 4 4-4"/></svg></td>
	</tr>`;
}

function detail_html(order) {
	const dash = '<span class="mo-sub">—</span>';
	const cell = (value) => (value === null || value === undefined || value === "" ? dash : esc(value));
	const money_cell = (money) => (money ? esc(format_money(money)) : dash);
	const items = order.items
		.map(
			(item) => `<tr>
				<td class="mo-num">${cell(item.serial)}</td>
				<td>
					<div class="mo-item">
						${item.image ? `<img class="mo-thumb" src="${esc(item.image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}
						<div>
							<div>${esc(item.title || "—")}</div>
							<div class="mo-sub mo-mono">${esc(join([item.sku ? `SKU ${item.sku}` : "", item.item_id ? `ID ${item.item_id}` : ""], " · ") || "—")}</div>
						</div>
					</div>
				</td>
				<td>${cell(item.uom)}</td>
				<td class="mo-num">${cell(item.qty)}</td>
				<td>${item_shipment_html(item) || dash}</td>
				<td class="mo-num mo-nowrap">${money_cell(item.price)}</td>
				<td class="mo-num mo-nowrap">${money_cell(item.tax)}</td>
			</tr>`
		)
		.join("");
	const transactions = order.transactions
		.map(
			(t) => `<tr>
				<td>${cell(t.type)}</td>
				<td>${cell(t.method)}</td>
				<td>${t.status ? status_pill(t.status) : dash}</td>
				<td class="mo-nowrap">${cell(format_datetime(t.date))}</td>
				<td class="mo-num mo-nowrap">${money_cell(t.amount)}</td>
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
					<thead><tr>
						<th class="mo-num">#</th><th>${__("Item")}</th><th>${__("UOM")}</th>
						<th class="mo-num">${__("Qty")}</th><th>${__("Shipment")}</th><th class="mo-num">${__("Price")}</th><th class="mo-num">${__("Tax")}</th>
					</tr></thead>
					<tbody>${items || `<tr><td colspan="7" class="mo-sub">${__("No items in this order.")}</td></tr>`}</tbody>
				</table>
				<h6>${__("Transactions")}</h6>
				<table class="mo-items">
					<thead><tr>
						<th>${__("Type")}</th><th>${__("Method")}</th><th>${__("Status")}</th>
						<th>${__("Date")}</th><th class="mo-num">${__("Amount")}</th>
					</tr></thead>
					<tbody>${transactions || `<tr><td colspan="5" class="mo-sub">${__("No transactions.")}</td></tr>`}</tbody>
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

// States that are shown for the whole order when any shipment is in them
// (see the middleware's ShipmentState::overall): "Partly ..." when only some
// of the order is.
const URGENT_STATES = ["lost", "delivery_failed", "returning", "return_requested", "returned"];

// Units of the order in `state`, and units in all (from the items' shipments).
function units_in(order, state) {
	let in_state = 0;
	let all = 0;
	for (const item of order.items) {
		for (const sh of item.shipments) {
			const qty = Number(sh.qty) || 0;
			all += qty;
			if (sh.state === state) in_state += qty;
		}
	}
	return { in_state, all };
}

function shipment_cell(order) {
	if (!order.shipment) return '<span class="mo-sub">—</span>';
	const label = shipment_label(order.shipment);
	if (!URGENT_STATES.includes(order.shipment)) return status_pill(label);
	const { in_state, all } = units_in(order, order.shipment);
	if (!in_state || in_state >= all) return status_pill(label);
	return `${status_pill(__("Partly {0}", [label.toLowerCase()]))}
		<div class="mo-sub mo-nowrap">${esc(__("{0} of {1} units {2}", [in_state, all, label.toLowerCase()]))}</div>`;
}

// "Returned", or "1 Delivered · 1 Returned" when its units went separately.
function item_shipment_html(item) {
	if (!item.shipments.length) return "";
	const by_state = {};
	for (const sh of item.shipments) by_state[sh.state] = (by_state[sh.state] || 0) + (Number(sh.qty) || 0);
	const states = Object.keys(by_state);
	if (states.length === 1) return status_pill(shipment_label(states[0]));
	return states.map((state) => status_pill(`${by_state[state]} ${shipment_label(state)}`)).join(" ");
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
	["green", /ship|deliver|fulfil|complete|paid|success/],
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

// One get_orders / get_order call; never rejects: { target, data } or
// { target, error } (errors are shown in the page, not in a popup).
function call_one(method, args, target) {
	return new Promise((resolve) =>
		frappe.call({
			method,
			type: "GET",
			args,
			silent: true,
			callback: (r) =>
				resolve(r.message ? { target, data: r.message } : { target, error: __("The server sent an empty answer.") }),
			error: (r) => resolve({ target, error: error_text(r) }),
		})
	);
}

// The server's message for a failed call, as plain text.
function error_text(r) {
	try {
		const messages = JSON.parse((r && r._server_messages) || "[]").map((m) => {
			const message = JSON.parse(m).message;
			// DOMParser builds an inert document: no script or image in the
			// message runs or loads, unlike $("<div>").html(...).
			return new DOMParser().parseFromString(String(message), "text/html").body.textContent;
		});
		if (messages.length) return messages.join(" ");
	} catch (e) {
		// fall through
	}
	return __("The request did not complete. Check your connection and try again.");
}

// ------------------------------------------------------------ order format
// The middleware answers every marketplace in one short order format (see the
// middleware's src/marketplace/summary.rs), the same fields for Amazon,
// Flipkart and Shopify, null where the marketplace sent nothing:
//   order_id, ordered_at, status, customer_name, phone, address,
//   currency, total_amount, total_tax,
//   items: [{ serial_no, item_id, sku, name, uom, quantity, unit_price, tax, image_url }],
//   transactions: [{ transaction_id, type, amount, method, status, date }]
// Amounts are decimal text in `currency`; times are UTC.
// from_summary returns what this page draws:
//   { id, date, status, customer, items: [...], total, transactions, facts, units, time, search }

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

function from_summary(o) {
	const money = (amount) => to_money(amount, o.currency);
	const money_text = (amount) => (money(amount) ? format_money(money(amount)) : "");
	// Shopify IDs ("gid://shopify/...") mean nothing to a person: only the number.
	const readable_id = (id) => (id ? String(id).replace(/^gid:\/\/shopify\/\w+\//, "") : "");
	const a = o.address || {};
	const address = join(
		[
			join([a.line1, a.line2, a.line3]),
			a.landmark,
			join([a.district, a.city]),
			join([a.state, a.postal_code], " "),
			a.country,
		],
		"\n"
	);

	return finish({
		id: o.order_id,
		date: o.ordered_at,
		status: o.status,
		shipment: o.shipment_status || "",
		customer: o.customer_name || "",
		items: (o.items || []).map((item) => ({
			serial: item.serial_no,
			title: item.name,
			sku: item.sku,
			item_id: readable_id(item.item_id),
			uom: item.uom,
			qty: item.quantity,
			price: money(item.unit_price),
			tax: money(item.tax),
			// Only web addresses; anything else is not shown.
			image: /^https:\/\//.test(item.image_url || "") ? item.image_url : "",
			// Where its units are: [{ state, qty }], one per shipment it is in.
			shipments: (item.shipments || []).map((sh) => ({ state: sh.state, qty: sh.quantity })),
		})),
		total: money(o.total_amount),
		transactions: (o.transactions || []).map((t) => ({
			type: pretty(t.type),
			amount: money(t.amount),
			method: t.method,
			status: t.status,
			date: t.date,
			id: readable_id(t.transaction_id),
		})),
		facts: [
			[__("Status"), pretty(o.status)],
			[__("Shipment"), o.shipment_status ? shipment_label(o.shipment_status) : ""],
			[__("Customer"), o.customer_name],
			[__("Phone"), o.phone],
			[__("Address"), address],
			[__("Total tax"), money_text(o.total_tax)],
			[__("Total amount"), money_text(o.total_amount)],
		],
	});
}
