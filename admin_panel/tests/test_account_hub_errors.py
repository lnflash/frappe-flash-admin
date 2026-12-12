"""Behavioural tests for two Account Hub endpoints that reported false errors.

``search_account_smart`` answered "no such account" with http 404. frappe.call
turns any 404 into its own "Not found — The resource you are looking for is
not available" dialog and then calls the page's error callback with no
argument, which the page read as a dropped connection. Every partial username
the debounced search sent raised both. No match is now a 200 with no message.

``update_account_status_api`` wrote its audit entry as a Comment whose
reference_doctype was "Flash Account" — not a DocType — so every lock and
unlock failed that insert, and the frappe.throw inside it reached the operator
as "Reference Document Type must be set first" after a change that had worked.
The change is now recorded in the Compliance Audit Event ledger instead.

frappe and friends are stubbed before admin_api is imported, mirroring
test_admin_api_send_user_alert.py.
"""

import sys
import types
from typing import ClassVar

import pytest


def _ensure_module(name):
	try:
		__import__(name)
	except ImportError:
		sys.modules.setdefault(name, types.ModuleType(name))
	return sys.modules[name]


frappe = _ensure_module("frappe")
if not hasattr(frappe, "whitelist"):
	frappe.whitelist = lambda *args, **kwargs: (lambda func: func)
if not hasattr(frappe, "session"):
	frappe.session = types.SimpleNamespace(user="Administrator")
if not hasattr(frappe, "get_roles"):
	frappe.get_roles = lambda user=None: ["System Manager"]
if not hasattr(frappe, "ValidationError"):
	frappe.ValidationError = type("ValidationError", (Exception,), {})
if not hasattr(frappe, "PermissionError"):
	frappe.PermissionError = type("PermissionError", (Exception,), {})
if not hasattr(frappe, "response"):
	frappe.response = {}
if not hasattr(frappe, "throw"):

	def _throw(message, exc=None):
		raise (exc or frappe.ValidationError)(message)

	frappe.throw = _throw

_requests = _ensure_module("requests")
if not hasattr(_requests, "exceptions"):
	_requests.exceptions = types.SimpleNamespace(RequestException=type("RequestException", (Exception,), {}))

_ensure_module("jwt")

from admin_panel.api import admin_api, auth
from admin_panel.api.graphql_client import GraphQLError

UID = "a1b2c3d4-0000-4000-8000-000000000069"


class FakeClient:
	"""Canned GraphQL client. ``accounts`` maps lookup -> account (None = no match)."""

	by_username: ClassVar[dict] = {}
	by_id: ClassVar[dict] = {}
	raise_on_lookup = None
	status_result: ClassVar[dict] = {}
	status_calls: ClassVar[list] = []

	def get_account_by_username(self, username):
		if FakeClient.raise_on_lookup:
			raise FakeClient.raise_on_lookup
		return FakeClient.by_username.get(username)

	def get_account_by_id(self, account_id):
		if FakeClient.raise_on_lookup:
			raise FakeClient.raise_on_lookup
		return FakeClient.by_id.get(account_id)

	def get_account_by_phone(self, phone):
		return None

	def get_account_by_email(self, email):
		return None

	def update_account_status(self, uid, status, comment=None):
		FakeClient.status_calls.append((uid, status, comment))
		return FakeClient.status_result


@pytest.fixture()
def env(monkeypatch):
	response = {}
	events = []
	comments = []
	commits = []
	rollbacks = []
	error_logs = []
	ledger_failure = {"exc": None}

	FakeClient.by_username = {}
	FakeClient.by_id = {}
	FakeClient.raise_on_lookup = None
	FakeClient.status_result = {"errors": [], "accountDetails": {"id": UID, "status": "LOCKED"}}
	FakeClient.status_calls = []

	monkeypatch.setattr(frappe, "response", response, raising=False)
	monkeypatch.setattr(
		frappe,
		"logger",
		lambda: types.SimpleNamespace(error=lambda *a, **k: None, warning=lambda *a, **k: None),
		raising=False,
	)
	monkeypatch.setattr(frappe, "session", types.SimpleNamespace(user="ops@getflash.io"), raising=False)
	monkeypatch.setattr(frappe, "get_roles", lambda user=None: ["Flash Admin"], raising=False)
	monkeypatch.setattr(
		frappe,
		"db",
		types.SimpleNamespace(commit=lambda: commits.append(1), rollback=lambda: rollbacks.append(1)),
		raising=False,
	)
	monkeypatch.setattr(
		frappe, "log_error", lambda message=None, title=None: error_logs.append(title), raising=False
	)
	monkeypatch.setattr(frappe, "get_traceback", lambda *a, **k: "Traceback", raising=False)
	monkeypatch.setattr(admin_api, "GraphQLClient", FakeClient)

	def record_event(event_type, reference_doctype, reference_name, payload):
		if ledger_failure["exc"] is not None:
			raise ledger_failure["exc"]
		events.append(
			{
				"event_type": event_type,
				"reference_doctype": reference_doctype,
				"reference_name": reference_name,
				"payload": payload,
			}
		)
		return "hash"

	monkeypatch.setattr(admin_api, "record_event", record_event)
	monkeypatch.setattr(admin_api, "audit_log", lambda *args, **kwargs: comments.append(args))

	return types.SimpleNamespace(
		response=response,
		events=events,
		comments=comments,
		commits=commits,
		rollbacks=rollbacks,
		error_logs=error_logs,
		ledger_failure=ledger_failure,
	)


# --- Bug 2: search with no match ---


def test_an_unknown_username_is_an_empty_200_not_a_404(env):
	# "latk6" is username-shaped: the by-username lookup misses, the by-id
	# fallback misses, and the answer is "nothing", not an error.
	result = admin_api.search_account_smart("latk6")

	assert result is None
	assert "http_status_code" not in env.response


def test_a_matching_username_still_returns_the_account(env):
	FakeClient.by_username = {"latk69": {"id": UID, "username": "latk69"}}

	assert admin_api.search_account_smart("latk69") == {"id": UID, "username": "latk69"}
	assert "http_status_code" not in env.response


def test_flash_being_down_is_still_a_visible_503(env):
	# Negative control: an empty answer must not swallow a real failure.
	FakeClient.raise_on_lookup = GraphQLError("upstream exploded")

	result = admin_api.search_account_smart("latk6")

	assert env.response["http_status_code"] == 503
	assert result == {"error": "Flash API unavailable. Account search could not be completed."}


def test_a_blank_query_is_still_a_400(env):
	result = admin_api.search_account_smart("   ")

	assert env.response["http_status_code"] == 400
	assert result == {"error": "Search query is required"}


# --- Bug 3: status change audit ---


@pytest.mark.parametrize("status", ["LOCKED", "ACTIVE"])
def test_a_status_change_is_recorded_in_the_ledger_not_a_comment(env, status):
	result = admin_api.update_account_status_api(
		uid=UID, username="latk69", status=status, comment="Locked for Review on Chargebacks"
	)

	assert FakeClient.status_calls == [(UID, status, "Locked for Review on Chargebacks")]
	assert result["success"] is True
	assert "warning" not in result
	assert env.events == [
		{
			"event_type": "account_status_changed",
			"reference_doctype": "Flash Account",
			"reference_name": UID,
			"payload": {
				"status": status,
				"comment": "Locked for Review on Chargebacks",
				"username": "latk69",
			},
		}
	]
	assert env.commits == [1]
	# The Comment write that raised "Reference Document Type must be set first".
	assert env.comments == []


def test_a_refused_status_change_is_not_audited(env):
	FakeClient.status_result = {"errors": [{"message": "Account not found"}]}

	result = admin_api.update_account_status_api(uid=UID, status="LOCKED", comment="x")

	assert result == {"errors": [{"message": "Account not found"}]}
	assert env.events == []


def test_a_ledger_failure_after_a_live_change_is_a_warning_not_an_error(env):
	# The lock already applied in Flash. Reporting a failure would invite a
	# retry of a change that is already live.
	env.ledger_failure["exc"] = RuntimeError("db gone")

	result = admin_api.update_account_status_api(uid=UID, username="latk69", status="LOCKED")

	assert result["success"] is True
	assert "do not retry" in result["warning"]
	assert "http_status_code" not in env.response
	assert env.rollbacks == [1]
	assert env.error_logs == [f"Account status audit failed for {UID}"]


# --- audit_log: a failed best-effort write leaves no dialog behind ---


def test_a_failed_audit_comment_does_not_queue_an_error_dialog(monkeypatch):
	queued = [{"message": "earlier, unrelated message"}]
	monkeypatch.setattr(frappe, "local", types.SimpleNamespace(message_log=queued), raising=False)
	monkeypatch.setattr(frappe, "session", types.SimpleNamespace(user="ops@getflash.io"), raising=False)
	warnings = []
	monkeypatch.setattr(
		frappe,
		"logger",
		lambda: types.SimpleNamespace(warning=warnings.append, error=lambda *a, **k: None),
		raising=False,
	)

	class ThrowingDoc:
		def insert(self, **kwargs):
			# What frappe.throw does: queue the message, then raise.
			queued.append({"message": "Reference Document Type must be set first"})
			raise frappe.ValidationError("Reference Document Type must be set first")

	monkeypatch.setattr(frappe, "get_doc", lambda payload: ThrowingDoc(), raising=False)

	auth.audit_log("update_status", "Not A DocType", UID, {"status": "LOCKED"})

	assert queued == [{"message": "earlier, unrelated message"}]
	assert "Reference Document Type must be set first" in warnings[0]
