"""Flash Read Only can call every read endpoint and is refused every mutation.

The suite stubs frappe (see other modules). These tests load the real
``require_*`` decorators and invoke each classified endpoint with a caller
whose only role is Flash Read Only. Reads must get past the gate; mutations
must raise PermissionError before any write runs.
"""

import ast
import importlib.util
import inspect
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

APP = Path(__file__).resolve().parents[1]
REPO = APP.parent
AUTH_PY = APP / "api" / "auth.py"
SETUP_PY = APP / "admin_panel" / "setup.py"

# Guest / public methods are outside the admin panel role model.
OPEN_ENDPOINTS = {
	"subscribe",
	"add_comment",
	"confirm_subscription",
	"update_password",
	"send_contact_message",
}

# Classified by what the function does, not by HTTP method.
READ_ENDPOINTS = {
	"get_account_by_phone",
	"get_user_alerts",
	"get_alert_types",
	"get_upgrade_requests",
	"search_account",
	"get_id_verification",
	"get_idv_settings",
	"search_account_smart",
	"get_upgrade_requests_by_account",
	"get_dashboard_stats",
	"get_cashout_requests",
	"search_cashout_account",
	"get_bridge_transfer_requests",
	"get_customer_banking",
	"get_kyc_overview",
	"get_kyc_customer",
	"preview_bridge_kyc_upgrades",
	"get_census_status",
	"get_latest_census",
	"get_dashboard_pulse",
	"get_transfer_pulse",
	"get_upgrade_pulse",
	"get_referral_rewards",
	"get_revenue_summary",
	"verify_audit_chain",
	"get_audit_anchor",
	"get_customer_detail",
	"get_nav",
	"get_system_accounts",
	"get_system_account_activity",
	"get_funding_invoice_status",
	"get_system_wallet_balance",
	"checking",
	"get_support_contact_by_npub",
}

MUTATE_ENDPOINTS = {
	"update_account_level",
	"send_alert",
	"send_user_alert",
	"approve_upgrade_request",
	"reject_upgrade_request",
	"request_resubmission",
	"approve_bank_account_update_request",
	"reject_bank_account_update_request",
	"get_id_document_url",
	"update_account_status_api",
	"update_user_phone_api",
	"validate_merchant_api",
	"delete_merchant_api",
	"add_bank_account",
	"update_bank_account",
	"set_default_bank_account",
	"delete_bank_account",
	"backfill_bank_account_currency",
	"start_census",
	"record_visit",
	"create_funding_invoice",
	"transfer_between_system_wallets",
	"add_watchlist_entry",
	"remove_watchlist_entry",
	"set_watchlist_transfers",
	"verify",
	"complete_fygaro_topup",
	"cancel_fygaro_topup",
	"create_cashout_request",
	"confirm_cashout_payment",
	"complete_cashout",
	"record_cashout_payment",
	"submit_cashout",
	"create_payment_journal_entry",
}

WRITE_VERBS = ("write", "create", "delete", "submit", "amend", "cancel")


def load_module(name, path):
	spec = importlib.util.spec_from_file_location(name, path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


def _deny(message, exc=PermissionError):
	raise exc(message)


@pytest.fixture
def auth(monkeypatch):
	frappe = SimpleNamespace(
		session=SimpleNamespace(user="auditor@getflash.io"),
		get_roles=Mock(return_value=["Flash Read Only"]),
		whitelist=lambda *args, **kwargs: lambda fn: fn,
		throw=_deny,
		PermissionError=PermissionError,
	)
	monkeypatch.setitem(sys.modules, "frappe", frappe)
	return load_module("admin_panel.api.auth", AUTH_PY), frappe


def _whitelisted():
	for path in sorted(APP.rglob("*.py")):
		if "tests" in path.parts:
			continue
		tree = ast.parse(path.read_text())
		for node in ast.walk(tree):
			if not isinstance(node, ast.FunctionDef):
				continue
			decorators = [ast.unparse(d) for d in node.decorator_list]
			if any(d.startswith("frappe.whitelist") for d in decorators):
				yield path, node.name, decorators


def test_every_admin_endpoint_is_classified():
	found = {name for _, name, _ in _whitelisted()} - OPEN_ENDPOINTS
	assert found == READ_ENDPOINTS | MUTATE_ENDPOINTS
	assert not (READ_ENDPOINTS & MUTATE_ENDPOINTS)


def test_read_only_role_is_created_with_desk_access():
	assert '("Flash Read Only", 1)' in SETUP_PY.read_text()


def test_every_page_lists_flash_read_only():
	pages = list((APP / "admin_panel" / "page").glob("*/*.json"))
	assert pages
	for page in pages:
		roles = [row["role"] for row in json.loads(page.read_text())["roles"]]
		assert "Flash Read Only" in roles, page.name


def test_setup_sync_pages_lists_flash_read_only_on_every_page():
	setup = SETUP_PY.read_text()
	assert setup.count('"Flash Read Only"') >= 10


def test_app_doctypes_grant_read_never_write():
	doctype_dir = APP / "admin_panel" / "doctype"
	for definition in sorted(doctype_dir.glob("*/*.json")):
		doc = json.loads(definition.read_text())
		if doc.get("istable"):
			continue
		perms = {row["role"]: row for row in doc.get("permissions", [])}
		assert "Flash Read Only" in perms, doc["name"]
		row = perms["Flash Read Only"]
		assert row.get("read") == 1, doc["name"]
		for verb in WRITE_VERBS:
			assert not row.get(verb), f"{doc['name']} grants {verb} to Flash Read Only"


def test_require_read_admits_flash_read_only(auth):
	module, _frappe = auth
	assert module.require_read()(lambda: "ok")() == "ok"
	assert module.require_financial_read()(lambda: "ok")() == "ok"


def test_existing_write_gates_still_reject_flash_read_only(auth):
	module, _frappe = auth
	for gate in (module.require_admin, module.require_financial):
		with pytest.raises(PermissionError):
			gate()(lambda: "ok")()
	with pytest.raises(PermissionError):
		module.require_roles(["System Manager"])(lambda: "ok")()


def test_existing_admin_roles_still_pass_their_original_gates(auth):
	module, frappe = auth
	frappe.get_roles.return_value = ["Flash Admin"]
	assert module.require_admin()(lambda: "ok")() == "ok"
	assert module.require_read()(lambda: "ok")() == "ok"
	with pytest.raises(PermissionError):
		module.require_financial()(lambda: "ok")()
	with pytest.raises(PermissionError):
		module.require_financial_read()(lambda: "ok")()

	frappe.get_roles.return_value = ["Accounts Manager"]
	assert module.require_admin()(lambda: "ok")() == "ok"
	assert module.require_financial()(lambda: "ok")() == "ok"
	assert module.require_financial_read()(lambda: "ok")() == "ok"


def _gate_allows_read_only(decorators):
	joined = "\n".join(decorators)
	if "require_read()" in joined or "require_financial_read()" in joined:
		return True
	if "SUPPORT_LOOKUP_ROLES" in joined:
		return True
	return False


def test_read_endpoints_use_a_gate_that_includes_flash_read_only():
	by_name = {name: decorators for _, name, decorators in _whitelisted()}
	missing = sorted(name for name in READ_ENDPOINTS if not _gate_allows_read_only(by_name[name]))
	assert not missing, missing


def test_mutating_endpoints_keep_a_gate_that_excludes_flash_read_only():
	by_name = {name: decorators for _, name, decorators in _whitelisted()}
	leaks = []
	for name in MUTATE_ENDPOINTS:
		joined = "\n".join(by_name[name])
		if "require_read()" in joined or "require_financial_read()" in joined:
			leaks.append(name)
		if "Flash Read Only" in joined:
			leaks.append(name)
		if not any(token in joined for token in ("require_admin()", "require_financial()", "require_roles(")):
			leaks.append(name)
	assert not leaks, leaks


@pytest.mark.parametrize("name", sorted(READ_ENDPOINTS))
def test_flash_read_only_passes_each_read_gate(auth, name):
	module, _frappe = auth
	by_name = {fn: decorators for _, fn, decorators in _whitelisted()}
	decorators = "\n".join(by_name[name])
	if "require_financial_read()" in decorators:
		assert module.require_financial_read()(lambda: name)() == name
	elif "require_read()" in decorators:
		assert module.require_read()(lambda: name)() == name
	elif "SUPPORT_LOOKUP_ROLES" in decorators:
		roles = ["Support Lookup", *module.ADMIN_ROLES, "Flash Read Only"]
		assert module.require_roles(roles)(lambda: name)() == name
	else:
		pytest.fail(f"{name} has no read gate: {decorators}")


@pytest.mark.parametrize("name", sorted(MUTATE_ENDPOINTS))
def test_flash_read_only_is_denied_each_mutating_gate(auth, name):
	module, _frappe = auth
	by_name = {fn: decorators for _, fn, decorators in _whitelisted()}
	decorators = "\n".join(by_name[name])
	if "require_financial()" in decorators:
		gate = module.require_financial()
	elif "require_roles(" in decorators and "System Manager" in decorators:
		gate = module.require_roles(["System Manager"])
	elif "require_admin()" in decorators:
		gate = module.require_admin()
	else:
		pytest.fail(f"{name} has no write gate: {decorators}")
	with pytest.raises(PermissionError):
		gate(lambda: name)()


def test_flash_admin_still_cannot_use_financial_reads(auth):
	module, frappe = auth
	frappe.get_roles.return_value = ["Flash Admin"]
	with pytest.raises(PermissionError):
		module.require_financial_read()(lambda: "ok")()


def _throw(message, exc=Exception):
	raise exc(message)


def _install_call_stubs(monkeypatch):
	"""A frappe stand-in that lets endpoint bodies run far enough to prove the gate."""
	frappe = types.ModuleType("frappe")
	frappe.session = SimpleNamespace(user="auditor@getflash.io")
	frappe.get_roles = Mock(return_value=["Flash Read Only"])
	frappe.whitelist = lambda *args, **kwargs: lambda fn: fn
	frappe.throw = _throw
	frappe.PermissionError = PermissionError
	frappe.ValidationError = type("ValidationError", (Exception,), {})
	frappe.DoesNotExistError = type("DoesNotExistError", (Exception,), {})
	frappe.response = {}
	frappe.conf = {}
	frappe.db = SimpleNamespace(
		count=lambda *a, **k: 0,
		get_value=lambda *a, **k: None,
		exists=lambda *a, **k: False,
		set_value=lambda *a, **k: None,
		commit=lambda: None,
	)
	frappe.get_all = lambda *a, **k: []
	frappe.get_doc = Mock(side_effect=RuntimeError("read body ran"))
	frappe.new_doc = Mock(side_effect=RuntimeError("write body ran"))
	frappe.logger = lambda *a, **k: SimpleNamespace(
		error=lambda *a, **k: None, warning=lambda *a, **k: None, info=lambda *a, **k: None
	)
	frappe.has_permission = lambda *a, **k: True
	frappe.parse_json = lambda value: value
	frappe.as_json = lambda value: value
	frappe._ = lambda value: value
	frappe.local = SimpleNamespace(message_log=[])

	utils = types.ModuleType("frappe.utils")
	utils.cstr = lambda value: "" if value is None else str(value)
	utils.cint = lambda value: int(value) if str(value).lstrip("-").isdigit() else 0
	utils.nowdate = lambda: "2027-01-01"
	utils.now_datetime = lambda: None
	utils.add_days = lambda *a, **k: None
	frappe.utils = utils

	qb = types.ModuleType("frappe.query_builder")
	qb_fn = types.ModuleType("frappe.query_builder.functions")
	qb_fn.Sum = lambda *a, **k: None
	qb.functions = qb_fn

	model = types.ModuleType("frappe.model")
	document = types.ModuleType("frappe.model.document")

	class Document:
		pass

	document.Document = Document
	model.document = document

	rate_limiter = types.ModuleType("frappe.rate_limiter")
	rate_limiter.rate_limit = lambda *a, **k: lambda fn: fn

	monkeypatch.setitem(sys.modules, "frappe", frappe)
	monkeypatch.setitem(sys.modules, "frappe.utils", utils)
	monkeypatch.setitem(sys.modules, "frappe.query_builder", qb)
	monkeypatch.setitem(sys.modules, "frappe.query_builder.functions", qb_fn)
	monkeypatch.setitem(sys.modules, "frappe.model", model)
	monkeypatch.setitem(sys.modules, "frappe.model.document", document)
	monkeypatch.setitem(sys.modules, "frappe.rate_limiter", rate_limiter)
	for name in ("jwt", "requests", "phonenumbers", "pymongo"):
		if name not in sys.modules:
			try:
				__import__(name)
			except ImportError:
				monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
	return frappe


def _ensure_packages():
	if "admin_panel" not in sys.modules:
		pkg = types.ModuleType("admin_panel")
		pkg.__path__ = [str(APP)]
		sys.modules["admin_panel"] = pkg
	if "admin_panel.api" not in sys.modules:
		api = types.ModuleType("admin_panel.api")
		api.__path__ = [str(APP / "api")]
		sys.modules["admin_panel.api"] = api
	if "admin_panel.admin_panel" not in sys.modules:
		inner = types.ModuleType("admin_panel.admin_panel")
		inner.__path__ = [str(APP / "admin_panel")]
		sys.modules["admin_panel.admin_panel"] = inner
	if "admin_panel.admin_panel.doctype" not in sys.modules:
		doctype = types.ModuleType("admin_panel.admin_panel.doctype")
		doctype.__path__ = [str(APP / "admin_panel" / "doctype")]
		sys.modules["admin_panel.admin_panel.doctype"] = doctype
	if "admin_panel.admin_panel.doctype.cashout" not in sys.modules:
		cashout = types.ModuleType("admin_panel.admin_panel.doctype.cashout")
		cashout.__path__ = [str(APP / "admin_panel" / "doctype" / "cashout")]
		sys.modules["admin_panel.admin_panel.doctype.cashout"] = cashout


def _module_name(path):
	if path.parent.name == "api":
		return f"admin_panel.api.{path.stem}"
	return "admin_panel.admin_panel.doctype.cashout.cashout"


def _load_endpoint_module(path):
	name = _module_name(path)
	if name in sys.modules and getattr(sys.modules[name], "__file__", None) == str(path):
		return sys.modules[name]
	spec = importlib.util.spec_from_file_location(name, path)
	module = importlib.util.module_from_spec(spec)
	sys.modules[name] = module
	spec.loader.exec_module(module)
	return module


def _endpoint_callable(path, name):
	module = _load_endpoint_module(path)
	fn = getattr(module, name, None)
	if fn is not None:
		return fn
	return getattr(module.Cashout, name)


def _call_endpoint(fn):
	signature = inspect.signature(fn)
	kwargs = {}
	args = []
	for param in signature.parameters.values():
		if param.name == "self":
			args.append(SimpleNamespace())
			continue
		if param.default is not inspect.Parameter.empty:
			continue
		if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
			continue
		kwargs[param.name] = "x"
	return fn(*args, **kwargs)


@pytest.fixture
def live_calls(monkeypatch):
	_install_call_stubs(monkeypatch)
	_ensure_packages()
	# Drop previously imported api modules so they bind to this stub.
	for name in list(sys.modules):
		if name.startswith("admin_panel.api.") or name.endswith(".cashout.cashout"):
			monkeypatch.delitem(sys.modules, name, raising=False)
	return {name: path for path, name, _decorators in _whitelisted() if name not in OPEN_ENDPOINTS}


@pytest.mark.parametrize("name", sorted(READ_ENDPOINTS))
def test_flash_read_only_can_call_each_read_endpoint(live_calls, name):
	fn = _endpoint_callable(live_calls[name], name)
	try:
		_call_endpoint(fn)
	except PermissionError as exc:
		pytest.fail(f"{name} refused Flash Read Only: {exc}")
	except Exception:
		# The gate passed; the stubbed body may still fail for missing data.
		pass


@pytest.mark.parametrize("name", sorted(MUTATE_ENDPOINTS))
def test_flash_read_only_gets_permission_error_on_each_mutating_endpoint(live_calls, name):
	fn = _endpoint_callable(live_calls[name], name)
	with pytest.raises(PermissionError):
		_call_endpoint(fn)
