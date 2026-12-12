/**
 * Behavioural harness for the Account Hub search result handling.
 *
 * account_hub.js builds a whole desk page in its constructor, so instead of
 * loading the page this lifts the real source of the pieces under test —
 * the top-level accountHubFailureReason helper and the
 * perform_search_with_query / show_no_search_match / show_search_error
 * methods — out of the file, runs them against a minimal `this`, and settles
 * frappe.call the way frappe/public/js/frappe/request.js (version-15) does.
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

const helperSrc = topLevelFunction("accountHubFailureReason");
const classSrc = [
	"class SearchUnderTest {",
	method("perform_search_with_query(query, clearLocal)"),
	method("show_no_search_match(clearLocal)"),
	method("show_search_error(msg)"),
	"}",
	"return SearchUnderTest;",
].join("\n");

function makeEl(children) {
	const el = { visible: false, textValue: "", items: children || [] };
	el.show = () => ((el.visible = true), el);
	el.hide = () => ((el.visible = false), el);
	el.text = (t) => ((el.textValue = String(t)), el);
	el.empty = () => ((el.items = []), el);
	el.children = () => ({ length: el.items.length });
	return el;
}

function run(scenario) {
	const calls = [];
	const msgprints = [];
	const frappe = {
		call: (opts) => calls.push(opts),
		msgprint: (m) => msgprints.push(m),
	};
	const accountHubFailureReason = new Function(
		`${helperSrc}\nreturn accountHubFailureReason;`
	)();
	const SearchUnderTest = new Function("frappe", "accountHubFailureReason", classSrc)(
		frappe,
		accountHubFailureReason
	);

	const hub = new SearchUnderTest();
	const shown = [];
	hub.$ = {
		searchLoading: makeEl(),
		searchError: makeEl(),
		searchErrorText: makeEl(),
		searchEmpty: makeEl(),
		searchResultsList: makeEl(scenario.localResults || []),
	};
	hub.show_search_result = (account) => shown.push(account);

	hub.perform_search_with_query(scenario.query, scenario.clearLocal);
	const call = calls[0];
	const body = scenario.body;
	if (scenario.status === 200) {
		call.callback(body || {});
	} else if (scenario.status === 404 || scenario.status === 500) {
		// frappe's own handlers for these call error_callback() bare (404
		// also prints its "Not found" dialog first).
		if (scenario.status === 404) msgprints.push({ title: "Not found" });
		call.error();
	} else {
		call.error({
			status: scenario.status,
			responseJSON: body,
			responseText: body === undefined ? "" : JSON.stringify(body),
		});
	}

	return {
		method: call.method,
		errorBanner: hub.$.searchError.visible,
		errorText: hub.$.searchErrorText.textValue,
		emptyState: hub.$.searchEmpty.visible,
		resultsKept: hub.$.searchResultsList.items.length,
		shown: shown,
		msgprints: msgprints,
		loading: hub.$.searchLoading.visible,
	};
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
	server_error_500: run({ query: "latk6", clearLocal: false, status: 500 }),
	connection_dropped: run({ query: "latk6", clearLocal: false, status: 0 }),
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
