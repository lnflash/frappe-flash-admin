"""The ERP's IBEX client keeps to the same limits as the backend."""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1] / "api"


@pytest.fixture
def ibex(monkeypatch):
	fake = types.ModuleType("frappe")
	fake.conf = {"ibex_client_id": "id", "ibex_client_secret": "s", "ibex_environment": "sandbox"}
	fake.local = types.SimpleNamespace()
	monkeypatch.setitem(sys.modules, "frappe", fake)
	package = types.ModuleType("ibex_pkg")
	package.__path__ = [str(API)]
	monkeypatch.setitem(sys.modules, "ibex_pkg", package)
	spec = importlib.util.spec_from_file_location("ibex_pkg.ibex_client", API / "ibex_client.py")
	module = importlib.util.module_from_spec(spec)
	monkeypatch.setitem(sys.modules, spec.name, module)
	spec.loader.exec_module(module)
	module.fake, module.waits, module.calls = fake, [], []
	monkeypatch.setattr(module.time, "sleep", module.waits.append)

	def client(statuses):
		made = module.IbexClient()
		made._fetch_token = lambda: setattr(made, "_token", "t") or "t"
		made._token, made._token_expires_at = "t", float("inf")

		def request(method, url, **kwargs):
			module.calls.append((method, url))
			status = statuses.pop(0)
			return types.SimpleNamespace(status_code=status, ok=status < 400, text="", json=lambda: [])

		made._session = types.SimpleNamespace(request=request)
		return made

	module.client = client
	return module


def test_background_jobs_wait_a_minute_and_stop_after_five(ibex):
	ibex.client([429, 429, 200]).list_accounts_page(1)
	assert ibex.waits == [60, 60]
	ibex.waits.clear()
	ibex.calls.clear()
	with pytest.raises(ibex.IbexError):
		ibex.client([429] * 9).list_accounts_page(1)
	assert len(ibex.calls) == 5 and ibex.waits == [60] * 4


@pytest.mark.parametrize("call", [lambda c: c.list_accounts_page(1), lambda c: c.pay_invoice("a", "ln")])
def test_a_page_fails_at_once(call, ibex):
	ibex.fake.local.request = object()
	with pytest.raises(ibex.IbexError):
		call(ibex.client([429, 200]))
	assert ibex.waits == [] and len(ibex.calls) == 1


def test_an_expired_token_is_renewed_once(ibex):
	ibex.client([401, 200]).list_accounts_page(1)
	with pytest.raises(ibex.IbexError):
		ibex.client([401, 401, 200]).list_accounts_page(1)


def test_two_seconds_between_pages(ibex):
	assert ibex.REQUEST_INTERVAL_SECONDS == 2
