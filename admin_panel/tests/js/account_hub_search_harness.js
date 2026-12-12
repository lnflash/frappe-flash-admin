/**
 * Behavioural harness for the Account Hub search and lock/activate handling.
 *
 * account_hub.js builds a whole desk page in its constructor, so instead of
 * loading the page this lifts the real source of the pieces under test —
 * the top-level accountHubFailureReason / formatApiErrors helpers, the
 * ACCOUNT_STATUSES constant, and the perform_search_with_query /
 * show_no_search_match / show_search_error / render_result_list /
 * change_status methods — out of the file, runs them against a minimal
 * `this`, and settles frappe.call the way
 * frappe/public/js/frappe/request.js (version-15) does.
 * Observations go to stdout as JSON for test_account_hub_search_js.py.
 */

const fs = require("fs");
const path = require("path");

const PAGE_JS = path.join(
	__dirname,
	"..",
	"..",
	"admin_panel",
	"page",
	"account_hub",
	"account_hub.js"
);
const source = fs.readFileSync(PAGE_JS, "utf8");

function topLevelFunction(name) {
	const start = source.indexOf(`function ${name}(`);
	if (start < 0) throw new Error(`missing function ${name}`);
	const end = source.indexOf("\n}\n", start);
	return source.slice(start, end + 2);
}

function method(signature) {
	const start = source.indexOf(`\n\t${signature} {`);
	if (start < 0) throw new Error(`missing method ${signature}`);
	const end = source.indexOf("\n\t}\n", start);
	return source.slice(start + 1, end + 3);
}

function constBlock(name) {
	const start = source.indexOf(`const ${name} = {`);
	if (start < 0) throw new Error(`missing const ${name}`);
	const end = source.indexOf("\n};\n", start);
	return source.slice(start, end + 3);
}

const helperSrc = topLevelFunction("accountHubFailureReason");
const formatApiErrorsSrc = topLevelFunction("formatApiErrors");
const statusesSrc = constBlock("ACCOUNT_STATUSES");
const classSrc = [
	statusesSrc,
	"class HubUnderTest {",
	method("perform_search_with_query(query, clearLocal)"),
	method("show_no_search_match(clearLocal)"),
	method("show_search_error(msg)"),
	method("render_result_list(items)"),
	method("change_status(newStatus)"),
	"}",
	"return { HubUnderTest, ACCOUNT_STATUSES };",
].join("\n");

const HTML_ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function escapeHtml(text) {
	if (text === undefined || text === null) return "";
	return String(text).replace(/[&<>"']/g, (c) => HTML_ESCAPES[c]);
}

function makeEl(children) {
	const el = { visible: false, textValue: "", items: children || [] };
	el.show = () => ((el.visible = true), el);
	el.hide = () => ((el.visible = false), el);
	el.toggle = (state) => ((el.visible = Boolean(state)), el);
	el.text = (t) => ((el.textValue = String(t)), el);
	el.empty = () => ((el.items = []), el);
	el.append = (item) => (el.items.push(item), el);
	el.children = () => ({ length: el.items.length });
	return el;
}

// Settle a frappe.call the way frappe/public/js/frappe/request.js
// (version-15) does. A 2xx runs `callback` with the body. A non-2xx first
// prints any _server_messages (frappe.request.cleanup), then jQuery fires the
// `.always` frappe chains before its `.fail`, so `always` gets the parsed
// body; `error` then gets nothing (404, 500 — 404 also prints frappe's own
// "Not found" dialog), the parsed body (417), or the raw jqXHR (400, 503, a
// dropped connection). frappe's own dialogs go to `frappeDialogs`, so the
// scenarios can tell them apart from the page's msgprints.
function settle(call, status, body, frappeDialogs) {
	if (status === 200) {
		call.callback(body || {});
		if (call.always) call.always(body || {});
		return;
	}
	if (body && body._server_messages) frappeDialogs.push(JSON.parse(body._server_messages));
	if (call.always) call.always(body === undefined ? null : body);
	if (status === 404) {
		frappeDialogs.push({ title: "Not found" });
		call.error();
	} else if (status === 500) {
		call.error();
	} else if (status === 417) {
		call.error(body);
	} else {
		call.error({
			status: status,
			responseJSON: body,
			responseText: body === undefined ? "" : JSON.stringify(body),
		});
	}
}

function makeHub() {
	const calls = [];
	const msgprints = [];
	const alerts = [];
	const frappeDialogs = [];
	const dialogs = [];
	const frappe = {
		call: (opts) => calls.push(opts),
		msgprint: (m) => msgprints.push(m),
		show_alert: (m, seconds) => alerts.push(m),
		utils: { escape_html: escapeHtml },
		ui: {
			// show() submits the dialog straight away, as an operator would.
			Dialog: function (opts) {
				this.opts = opts;
				this.hidden = false;
				this.hide = () => {
					this.hidden = true;
				};
				this.show = () => {
					dialogs.push(opts.title);
					opts.primary_action({ comment: "x" });
				};
			},
		},
	};
	// render_result_list builds each row with jQuery; only `.on` is touched.
	const $ = (html) => ({ html: html, on: () => {} });
	const accountHubFailureReason = new Function(
		`${helperSrc}\nreturn accountHubFailureReason;`
	)();
	const formatApiErrors = new Function(`${formatApiErrorsSrc}\nreturn formatApiErrors;`)();
	const { HubUnderTest, ACCOUNT_STATUSES } = new Function(
		"frappe",
		"$",
		"accountHubFailureReason",
		"formatApiErrors",
		"getRequestedLevelLabel",
		"getLevelBadge",
		"statusDotHtml",
		classSrc
	)(
		frappe,
		$,
		accountHubFailureReason,
		formatApiErrors,
		(level) => level,
		() => "badge-trial",
		() => ""
	);

	const hub = new HubUnderTest();
	hub.$ = {
		searchLoading: makeEl(),
		searchError: makeEl(),
		searchErrorText: makeEl(),
		searchEmpty: makeEl(),
		searchResultsList: makeEl(),
	};
	return { hub, calls, msgprints, alerts, frappeDialogs, dialogs, ACCOUNT_STATUSES };
}

function run(scenario) {
	const { hub, calls, msgprints, frappeDialogs } = makeHub();
	const shown = [];
	hub.$.searchResultsList.items = (scenario.localResults || []).slice();
	if (scenario.emptyStateVisible) hub.$.searchEmpty.show();
	hub.show_search_result = (account) => shown.push(account);

	hub.perform_search_with_query(scenario.query, scenario.clearLocal);
	const call = calls[0];
	settle(call, scenario.status, scenario.body, frappeDialogs);

	return {
		method: call.method,
		errorBanner: hub.$.searchError.visible,
		errorText: hub.$.searchErrorText.textValue,
		emptyState: hub.$.searchEmpty.visible,
		resultsKept: hub.$.searchResultsList.items.length,
		shown: shown,
		msgprints: frappeDialogs.concat(msgprints),
		loading: hub.$.searchLoading.visible,
	};
}

// Lock (or activate) the current account and settle the status call.
function runStatus(scenario) {
	const { hub, calls, msgprints, alerts, frappeDialogs, dialogs, ACCOUNT_STATUSES } = makeHub();
	let refreshed = 0;
	hub.current_account = { id: "acc-1", uuid: "uuid-1", username: "latk69" };
	hub.refresh_current_account = () => {
		refreshed += 1;
	};

	hub.change_status(ACCOUNT_STATUSES[scenario.newStatus || "LOCKED"]);
	const call = calls[0];
	settle(call, scenario.status, scenario.body, frappeDialogs);

	return {
		dialogs: dialogs,
		method: call.method,
		args: call.args,
		msgprints: msgprints,
		frappeDialogs: frappeDialogs,
		alerts: alerts,
		refreshed: refreshed,
	};
}

// The empty state after a stale no-match: typing again lists local rows.
function runRenderAfterEmpty() {
	const { hub } = makeHub();
	hub.$.searchEmpty.show();
	hub.render_result_list([{ name: "a1", username: "latk69" }]);
	const afterRows = hub.$.searchEmpty.visible;
	hub.render_result_list([]);
	return { afterRows: afterRows, afterNoRows: hub.$.searchEmpty.visible };
}

const results = {
	// search_account_smart now answers "no match" with a 200 and no message.
	no_match_debounced_with_local_hits: run({
		query: "latk6",
		clearLocal: false,
		status: 200,
		localResults: ["latk69"],
	}),
	no_match_debounced_without_local_hits: run({ query: "latk6", clearLocal: false, status: 200 }),
	no_match_on_enter: run({ query: "latk6", clearLocal: true, status: 200, localResults: ["x"] }),
	match: run({
		query: "latk69",
		clearLocal: true,
		status: 200,
		body: { message: { id: "a1", username: "latk69" } },
	}),
	upstream_down_503: run({
		query: "latk6",
		clearLocal: false,
		status: 503,
		body: {
			message: { error: "Flash API unavailable. Account search could not be completed." },
		},
	}),
	// A 500 (an unhandled GraphQLError) reaches `error` bare; its body only
	// reaches `always`.
	server_error_500: run({
		query: "latk6",
		clearLocal: false,
		status: 500,
		body: { message: { success: false, error: "GraphQL error: Not authorized" } },
	}),
	server_error_500_no_body: run({ query: "latk6", clearLocal: false, status: 500 }),
	connection_dropped: run({ query: "latk6", clearLocal: false, status: 0 }),
	// Enter on "zz9" left the empty state up; then "lat" listed local rows,
	// and its debounced remote search matched nothing.
	stale_empty_state_with_local_hits: run({
		query: "lat",
		clearLocal: false,
		status: 200,
		localResults: ["latk69"],
		emptyStateVisible: true,
	}),
	render_after_empty: runRenderAfterEmpty(),
	status: {
		applied_with_warning: runStatus({
			status: 200,
			body: {
				message: {
					success: true,
					warning: "Account locked, but the <audit> row failed to write — do not retry.",
				},
			},
		}),
		applied: runStatus({ status: 200, body: { message: { success: true } } }),
		activated: runStatus({
			newStatus: "ACTIVE",
			status: 200,
			body: { message: { success: true } },
		}),
		refused: runStatus({
			status: 200,
			body: { message: { errors: [{ message: "Account not found" }] } },
		}),
		bad_request_400: runStatus({
			status: 400,
			body: { message: { success: false, error: "Invalid <b>status</b>" } },
		}),
		frappe_throw_417: runStatus({
			status: 417,
			body: {
				exc_type: "PermissionError",
				_server_messages: JSON.stringify([
					JSON.stringify({ message: "Not permitted to change status" }),
				]),
			},
		}),
		server_error_500: runStatus({
			status: 500,
			body: { message: { success: false, error: "GraphQL error: Not authorized" } },
		}),
		server_error_500_no_body: runStatus({ status: 500 }),
	},
	reasons: {
		error_string: accountHubReason({ responseJSON: { message: { error: "nope" } } }),
		errors_list: accountHubReason({
			responseText: JSON.stringify({ message: { errors: [{ message: "a" }, "b"] } }),
		}),
		parsed_body: accountHubReason({ message: { error: "from 417 body" } }),
		html_body: accountHubReason({ responseText: "<html>bad gateway</html>" }),
		nothing: accountHubReason(undefined),
	},
};

function accountHubReason(source) {
	return new Function(`${helperSrc}\nreturn accountHubFailureReason;`)()(source);
}

process.stdout.write(JSON.stringify(results));
