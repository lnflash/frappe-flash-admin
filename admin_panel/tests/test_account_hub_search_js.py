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
def test_a_failure_with_no_reason_blames_the_connection(search):
	for name in ("server_error_500", "connection_dropped"):
		result = search[name]
		assert result["errorBanner"] is True, name
		assert result["errorText"] == "Could not reach the server. Check your connection and try again."


@needs_node
def test_failure_reason_reads_every_shape_frappe_hands_back(search):
	assert search["reasons"] == {
		"error_string": "nope",
		"errors_list": "a, b",
		"parsed_body": "from 417 body",
		"html_body": "",
		"nothing": "",
	}


def test_status_change_errors_use_the_shared_reason_reader():
	"""The lock/activate error path used to read err.responseJSON.exception,
	which a whitelisted method's {"error": ...} body never carries."""
	js = source()
	body = js.split("change_status(newStatus) {", 1)[1].split("\n\t}\n", 1)[0]

	assert "accountHubFailureReason(err)" in body
	assert "responseJSON?.exception" not in body
	assert "result.warning" in body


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
