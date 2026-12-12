import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ACCOUNT_HUB_JS = (
	Path(__file__).resolve().parents[1] / "admin_panel" / "page" / "account_hub" / "account_hub.js"
)


def source():
	return ACCOUNT_HUB_JS.read_text()


def test_filter_local_list_contains_matches_all_identity_fields():
	"""The default list filters inline with case-insensitive contains-matching
	across username / phone / email / account id, and an empty query restores
	the full list."""
	js = source()
	body = js.split("filter_local_list(query) {", 1)[1].split("\n\t}", 1)[0]
	assert "this.render_result_list(this.default_results)" in body
	for field in ("username", "phone_number", "email", "name"):
		assert f"r.{field}" in body, f"filter must match on {field}"
	assert body.count(".toLowerCase().includes(q)") == 4


def test_search_input_filters_inline_and_debounces_remote_exact_search():
	"""Typing filters the local default list instantly; the remote exact search
	runs only behind the debounce so keystrokes never spam the API. Both paths
	are load-bearing: local for responsiveness, remote for accounts that are
	not in the default list."""
	js = source()
	handler = re.search(
		r'searchInput\.on\("input", \(\) => \{(?P<body>.*?)\n\t\t\}\);',
		js,
		re.DOTALL,
	)
	assert handler, "Expected Account Hub search input handler"
	body = handler.group("body")
	assert "this.filter_local_list(val)" in body
	assert "debouncedSearch()" in body
	assert "perform_search_with_query" not in body, "remote call must go through the debounce wrapper"
	assert "const debouncedSearch = debounce(" in js


def test_result_clicks_stay_on_account_hub_and_select_account():
	"""Clicking a result selects the account in place — it must never route off
	to a Form view (the regression this file exists to prevent)."""
	js = source()
	assert 'item.on("click", () => this.on_result_click(account, item));' in js
	body = js.split("on_result_click(account, itemEl) {", 1)[1].split("\n\t}", 1)[0]
	assert 'removeClass("active")' in body
	assert 'itemEl.addClass("active")' in body
	assert "frappe.set_route('Form', 'Account Upgrade Request'" not in js
	assert 'frappe.set_route("Form"' not in js


HARNESS = Path(__file__).resolve().parent / "js" / "account_hub_search_harness.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is required to drive the search harness")


@pytest.fixture(scope="module")
def search():
	"""Run the real search handlers under Node (see the harness docstring)."""
	completed = subprocess.run([NODE, str(HARNESS)], capture_output=True, text=True, check=False)
	assert completed.returncode == 0, f"harness failed:\n{completed.stderr}"
	return json.loads(completed.stdout)


@needs_node
def test_no_match_while_typing_is_quiet_and_keeps_local_hits(search):
	"""A partial username ("latk6") with no exact Flash match: no dialog, no
	red banner, and the local fuzzy matches stay on screen."""
	result = search["no_match_debounced_with_local_hits"]

	assert result["method"] == "admin_panel.api.admin_api.search_account_smart"
	assert result["errorBanner"] is False
	assert result["msgprints"] == []
	assert result["resultsKept"] == 1
	assert result["emptyState"] is False
	assert result["loading"] is False


@needs_node
def test_no_match_with_nothing_local_shows_the_empty_state(search):
	for name in ("no_match_debounced_without_local_hits", "no_match_on_enter"):
		result = search[name]
		assert result["errorBanner"] is False, name
		assert result["msgprints"] == [], name
		assert result["emptyState"] is True, name
		assert result["resultsKept"] == 0, name


@needs_node
def test_a_match_is_shown(search):
	result = search["match"]

	assert result["shown"] == [{"id": "a1", "username": "latk69"}]
	assert result["errorBanner"] is False


@needs_node
def test_an_upstream_failure_shows_the_servers_reason(search):
	"""Negative control: a real failure stays visible, with the server's
	reason rather than a blanket connection message."""
	result = search["upstream_down_503"]

	assert result["errorBanner"] is True
	assert result["errorText"] == "Flash API unavailable. Account search could not be completed."


@needs_node
def test_a_500_shows_the_reason_frappe_only_hands_to_always(search):
	"""frappe v15 calls error_callback() bare on a 500; the body (an unhandled
	GraphQLError's reason) only reaches `always`."""
	result = search["server_error_500"]

	assert result["errorBanner"] is True
	assert result["errorText"] == "GraphQL error: Not authorized"


@needs_node
def test_a_failure_with_no_reason_blames_the_connection(search):
	for name in ("server_error_500_no_body", "connection_dropped"):
		result = search[name]
		assert result["errorBanner"] is True, name
		assert result["errorText"] == "Could not reach the server. Check your connection and try again."


@needs_node
def test_a_stale_empty_state_clears_when_local_hits_remain(search):
	"""Enter on a no-match query leaves "No accounts found" up; typing again
	lists local rows and a debounced no-match keeps them, so the empty state
	must go."""
	result = search["stale_empty_state_with_local_hits"]

	assert result["emptyState"] is False
	assert result["resultsKept"] == 1
	assert result["errorBanner"] is False


@needs_node
def test_listing_rows_hides_the_empty_state(search):
	assert search["render_after_empty"] == {"afterRows": False, "afterNoRows": True}


@needs_node
def test_failure_reason_reads_every_shape_frappe_hands_back(search):
	assert search["reasons"] == {
		"error_string": "nope",
		"errors_list": "a, b",
		"parsed_body": "from 417 body",
		"html_body": "",
		"nothing": "",
	}


LOCKED_OK = {"message": "Account locked successfully", "indicator": "green"}


@needs_node
def test_status_change_sends_the_dialog_values(search):
	result = search["status"]["applied"]

	assert result["dialogs"] == ["Lock Account"]
	assert result["method"] == "admin_panel.api.admin_api.update_account_status_api"
	assert result["args"] == {
		"uid": "acc-1",
		"account_uuid": "uuid-1",
		"username": "latk69",
		"status": "LOCKED",
		"comment": "x",
	}
	assert search["status"]["activated"]["args"]["status"] == "ACTIVE"


@needs_node
def test_applied_status_change_with_audit_warning_says_not_to_retry(search):
	"""The change applied in Flash but the ledger row failed: one orange
	dialog with the (escaped) warning, and still the success alert."""
	result = search["status"]["applied_with_warning"]

	assert result["msgprints"] == [
		{
			"title": "Applied \u2014 audit trail failed",
			"indicator": "orange",
			"message": "Account locked, but the &lt;audit&gt; row failed to write \u2014 do not retry.",
		}
	]
	assert result["alerts"] == [LOCKED_OK]
	assert result["refreshed"] == 1


@needs_node
def test_applied_status_change_is_quiet_apart_from_the_alert(search):
	result = search["status"]["applied"]

	assert result["msgprints"] == []
	assert result["alerts"] == [LOCKED_OK]
	assert result["refreshed"] == 1
	assert search["status"]["activated"]["alerts"] == [
		{"message": "Account activated successfully", "indicator": "green"}
	]


@needs_node
def test_refused_status_change_shows_the_mutation_error(search):
	result = search["status"]["refused"]

	assert result["msgprints"] == [{"title": "Error", "indicator": "red", "message": "Account not found"}]
	assert result["alerts"] == []
	assert result["refreshed"] == 0


@needs_node
def test_status_change_400_shows_the_servers_reason_escaped(search):
	"""The error path used to read err.responseJSON.exception, which a
	whitelisted method's {"error": ...} body never carries."""
	result = search["status"]["bad_request_400"]

	assert result["msgprints"] == [
		{"title": "Error", "indicator": "red", "message": "Invalid &lt;b&gt;status&lt;/b&gt;"}
	]
	assert result["alerts"] == []


@needs_node
def test_status_change_417_leaves_frappes_own_dialog_alone(search):
	result = search["status"]["frappe_throw_417"]

	assert result["frappeDialogs"], "the scenario must print frappe's own message"
	assert result["msgprints"] == []
	assert result["alerts"] == []


@needs_node
def test_status_change_500_shows_the_reason_frappe_only_hands_to_always(search):
	"""An unhandled GraphQLError becomes a 500 whose body reaches `always`
	only; the operator must still see why the lock failed."""
	result = search["status"]["server_error_500"]

	assert result["msgprints"] == [
		{"title": "Error", "indicator": "red", "message": "GraphQL error: Not authorized"}
	]
	assert search["status"]["server_error_500_no_body"]["msgprints"] == [
		{"title": "Error", "indicator": "red", "message": "Failed to lock account"}
	]


def test_graphql_client_treats_invalid_account_id_as_not_found():
	client_py = (ACCOUNT_HUB_JS.parents[3] / "api" / "graphql_client.py").read_text()

	assert "_is_not_found_error" in client_py
	assert "InvalidAccountIdError" in client_py
	assert "UNEXPECTED_CLIENT_ERROR" in client_py


def test_graphql_client_lookups_tolerate_partial_responses():
	"""A resolved account node with field-level errors (e.g. Kratos 404 on
	owner.email) must be returned with nulls, not raised — the admin panel
	exists to inspect broken accounts."""
	client_py = (ACCOUNT_HUB_JS.parents[3] / "api" / "graphql_client.py").read_text()

	assert "GraphQL partial response" in client_py
	assert "if allow_not_found:" in client_py
