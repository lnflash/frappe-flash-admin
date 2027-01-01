frappe.pages["usdt-send-support"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("USDT Send Support"),
		single_column: true,
	});
	const search = page.add_field({
		fieldname: "receipt",
		fieldtype: "Data",
		label: __("Receipt number"),
	});
	const list = $("<div>").addClass("p-4").appendTo(page.body);
	const api = "admin_panel.api.usdt_send_support.";
	let generation = 0;
	function button(label, action, parent, primary = false) {
		return $("<button>", {
			type: "button",
			class: primary ? "btn btn-primary btn-sm" : "btn btn-default btn-sm",
		})
			.text(__(label))
			.on("click", action)
			.appendTo(parent);
	}
	function render(row) {
		const card = $("<section>").addClass("border rounded p-3 mb-3").appendTo(list);
		const title = $("<h4>").addClass("mb-1").appendTo(card);
		$("<span>")
			.text(row.amount + " USDT")
			.appendTo(title);
		const state = $("<span>").addClass("ml-3 small").text(row.status).appendTo(title);
		$("<div>")
			.addClass("text-muted mb-1")
			.text(__("Fee {0} · Total {1} USDT", [row.fee, row.total]))
			.appendTo(card);
		$("<div>").addClass("mb-2 text-break").text(row.receiptId).appendTo(card);
		$("<time>")
			.addClass("d-block text-muted mb-2")
			.attr("datetime", row.openedAt)
			.text(new Date(row.openedAt).toLocaleString())
			.appendTo(card);
		const message = $("<p>", { role: "status" })
			.addClass("mb-2")
			.text(row.message || "")
			.appendTo(card);
		if (row.status !== "Checking") return;
		if (frappe.flash_is_read_only_only && frappe.flash_is_read_only_only()) return;
		const actions = $("<div>").addClass("d-flex flex-wrap gap-2").appendTo(card);
		async function verify(delivery) {
			const buttons = actions.find("button").prop("disabled", true);
			message.text(__("Checking payment evidence…"));
			try {
				const response = await frappe.call({
					method: api + "verify",
					type: "POST",
					args: { receipt_id: row.receiptId, delivery },
				});
				const result = response.message;
				state.text(result.status);
				message.text(result.message);
				if (result.status !== "Checking") actions.remove();
			} catch {
				message.text(__("Could not verify this receipt. Refresh to check its status."));
			} finally {
				buttons.prop("disabled", false);
			}
		}
		button("Verify settlement", () => verify(), actions, true);
		button(
			"Use signed delivery",
			() => {
				const dialog = new frappe.ui.Dialog({
					title: __("Signed IBEX delivery"),
					fields: [
						{
							fieldname: "webhookId",
							label: "webhook-id",
							fieldtype: "Data",
							reqd: 1,
						},
						{
							fieldname: "timestamp",
							label: "webhook-timestamp",
							fieldtype: "Data",
							reqd: 1,
						},
						{
							fieldname: "signature",
							label: "webhook-signature",
							fieldtype: "Small Text",
							reqd: 1,
						},
						{
							fieldname: "body",
							label: __("Original delivery body"),
							fieldtype: "Long Text",
							reqd: 1,
						},
					],
					primary_action_label: __("Verify settlement"),
					primary_action(values) {
						dialog.hide();
						verify(values);
					},
				});
				dialog.show();
			},
			actions
		);
	}
	async function load(after) {
		const revision = ++generation;
		const receipt = (search.get_value() || "").trim();
		if (!after) list.empty();
		try {
			const response = await frappe.call({
				method: api + "checking",
				args: { receipt_id: receipt, after },
			});
			if (revision !== generation) return;
			list.find(".usdt-next").remove();
			const rows = response.message;
			if (!Array.isArray(rows)) throw new Error("Invalid support queue");
			if (!rows.length && !after)
				$("<p>")
					.addClass("text-muted")
					.text(receipt ? __("Receipt not found.") : __("No sends in Checking."))
					.appendTo(list);
			rows.forEach(render);
			if (rows.length === 25 && !receipt)
				button("Show more", () => load(rows[rows.length - 1].receiptId), list).addClass(
					"usdt-next"
				);
		} catch {
			if (revision === generation)
				frappe.show_alert({ message: __("Could not load USDT sends."), indicator: "red" });
		}
	}
	page.set_primary_action(__("Find receipts"), () => load(), "search");
	search.$input.on("keydown", (e) => {
		if (e.key === "Enter") load();
	});
	wrapper.refresh_usdt = () => load();
};
frappe.pages["usdt-send-support"].on_page_show = (wrapper) => wrapper.refresh_usdt?.();
