"""An upgrade request's ID document must be the path of a stored file."""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]


class Invalid(Exception):
	pass


@pytest.fixture
def check(monkeypatch):
	fake = types.ModuleType("frappe")
	fake._ = lambda text: text
	fake.ValidationError = Invalid

	def throw(message, exc):
		raise exc(message)

	fake.throw = throw
	monkeypatch.setitem(sys.modules, "frappe", fake)
	spec = importlib.util.spec_from_file_location(
		"document_keys_under_test", APP / "api" / "document_keys.py"
	)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)

	def run(value, changed=True):
		module.require_file_path(
			types.SimpleNamespace(id_document=value, has_value_changed=lambda field: changed)
		)

	return run


@pytest.mark.parametrize(
	"value",
	[
		None,
		"",
		"id_documents/alice/passport_1.jpg",
		"id_documents/alice_passport.jpg",
		"/private/files/ID front, page 1.pdf",
		"/private/files/John's ID.jpg",
		"/files/id.png",
		"/files/..id.png",
	],
)
def test_accepts_stored_files(check, value):
	check(value)


@pytest.mark.parametrize(
	"value",
	[
		"javascript:void(0)",
		" javascript:void(0)",
		"https://example.com/id.jpg",
		"//example.com/id.jpg",
		"id_documents/",
		# The form reads "name,address" as a file name and its address.
		"id_documents/a.jpg,javascript:void(0)",
		"id_documents/<b>a</b>.jpg",
		'id_documents/a".jpg',
		"id_documents/a\n.jpg",
		"id_documents/a.jpg\n",
		"/files/../api/method/ping",
		"/files/./id.png",
		"/files/a/..",
		"/files/%2e%2e/api/method/ping",
		"/files//example.com",
		"/files/id.png?a=1",
		"/files/id.png#a",
	],
)
def test_refuses_anything_else(check, value):
	with pytest.raises(Invalid):
		check(value)


def test_leaves_an_older_value_alone(check):
	check("https://example.com/id.jpg", changed=False)


def test_runs_on_upgrade_requests():
	namespace = {}
	exec((APP / "hooks.py").read_text(), namespace)
	assert (
		namespace["doc_events"]["Account Upgrade Request"]["validate"]
		== "admin_panel.api.document_keys.require_file_path"
	)
