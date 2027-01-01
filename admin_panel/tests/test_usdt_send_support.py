"""The desk transports signed evidence and derives authority from the caller's actual financial role."""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

APP = Path(__file__).resolve().parents[1]
ROUTE = "usdt-send-support"


def load_module(name, path):
	spec = importlib.util.spec_from_file_location(name, path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


@pytest.fixture
def desk(monkeypatch):
	def deny(message, exc=ValueError):
		raise exc(message)

	def whitelist(**options):
		def decorate(fn):
			fn.whitelist_options = options
			return fn

		return decorate

	frappe = SimpleNamespace(
		session=SimpleNamespace(user="staff"),
		get_roles=Mock(return_value=["Accounts Manager"]),
		whitelist=whitelist,
		throw=deny,
		PermissionError=PermissionError,
		parse_json=json.loads,
		_=str,
	)
	monkeypatch.setitem(sys.modules, "frappe", frappe)
	auth = load_module("admin_panel.api.auth", APP / "api/auth.py")
	monkeypatch.setitem(sys.modules, "admin_panel.api.auth", auth)
	client = Mock()
	monkeypatch.setitem(sys.modules, "admin_panel.api.graphql_client", SimpleNamespace(GraphQLClient=client))
	support = load_module("admin_panel.api.usdt_send_support", APP / "api/usdt_send_support.py")
	return support, frappe, client


@pytest.mark.parametrize("role", ["Flash Admin", "Support Lookup", "Guest"])
def test_nonfinancial_roles_never_reach_graphql(desk, role):
	support, frappe, client = desk
	frappe.get_roles.return_value = [role]
	with pytest.raises(PermissionError):
		support.checking()
	with pytest.raises(PermissionError):
		support.verify("receipt")
	client.assert_not_called()


def test_flash_read_only_can_check_but_cannot_verify(desk):
	support, frappe, client = desk
	frappe.get_roles.return_value = ["Flash Read Only"]
	support.checking()
	client.assert_called_once_with()
	client.reset_mock()
	with pytest.raises(PermissionError):
		support.verify("receipt")
	client.assert_not_called()


@pytest.mark.parametrize("role", ["Accounts Manager", "System Manager"])
def test_financial_staff_use_session_context_and_only_live_receipts(desk, role):
	support, frappe, client = desk
	frappe.get_roles.return_value = [role]
	support.checking(after="cursor")
	client.assert_called_once_with()
	frappe.get_roles.assert_called_with(frappe.session.user)
	query, variables, operation = client.return_value.execute_and_extract.call_args.args
	assert operation == "usdtSupportChecking"
	assert variables == {"id": None, "after": "cursor"}
	assert "replay" not in query
	assert client.return_value.execute_and_extract.call_args.kwargs == {"result_type": list}

	support.verify("receipt", "")
	query, variables, operation = client.return_value.execute_and_extract.call_args.args
	assert operation == "usdtSupportResolve"
	assert variables == {"id": "receipt", "delivery": None}
	assert client.return_value.execute_and_extract.call_args.kwargs == {"result_type": dict}
	assert "replay" not in query
	assert support.verify.whitelist_options == {"methods": ["POST"]}
	assert client.call_args.args == () and client.call_args.kwargs == {}


def test_original_signed_envelope_is_relayed_verbatim(desk):
	support, _, client = desk
	envelope = {"webhookId": "id", "timestamp": "timestamp", "signature": "sig", "body": ' { "a": 1 }\n'}
	support.verify("receipt", json.dumps(envelope))
	assert client.return_value.execute_and_extract.call_args.args[1] == {
		"id": "receipt",
		"delivery": envelope,
	}


@pytest.mark.parametrize("delivery", [None, {}, {"status": "Sent"}, ["x"], {"actor": "someone"}])
def test_invalid_envelopes_never_reach_the_upstream(desk, delivery):
	support, _, client = desk
	with pytest.raises(ValueError):
		support.verify("receipt", json.dumps(delivery))
	client.assert_not_called()


@pytest.mark.parametrize(
	("role", "visible"),
	[
		("Flash Admin", False),
		("Accounts Manager", True),
		("System Manager", True),
		("Flash Read Only", True),
	],
)
def test_dashboard_tile_uses_the_same_financial_roles(desk, monkeypatch, role, visible):
	_, frappe, _ = desk
	frappe.get_roles.return_value = [role]
	monkeypatch.setitem(
		sys.modules, "admin_panel.api.common", SimpleNamespace(handle_api_errors=lambda fn: fn)
	)
	nav = load_module("admin_panel.api.nav", APP / "api/nav.py")
	assert nav._visible({"route": ROUTE, "kind": "page"}) is visible


def test_page_and_workspace_use_the_financial_route():
	page = json.loads((APP / "admin_panel/page/usdt_send_support/usdt_send_support.json").read_text())
	assert page["name"] == ROUTE
	assert {r["role"] for r in page["roles"]} == {"Accounts Manager", "System Manager", "Flash Read Only"}
	workspace = json.loads((APP / "fixtures/workspace.json").read_text())
	assert sum(link.get("link_to") == ROUTE for link in workspace["links"]) == 1
