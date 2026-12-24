"""What a visitor who isn't signed in may do."""

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]
MODULE = "frappe.website.doctype.personal_data_download_request.personal_data_download_request"


class Refused(Exception):
	pass


@pytest.fixture
def request_class(monkeypatch):
	class Base:
		def __init__(self):
			self.flags = types.SimpleNamespace(ignore_permissions=False)

		def insert(self, ignore_permissions=False):
			return "inserted"

		def check_permission(self, permtype):
			assert permtype == "create"
			raise Refused

	fake = types.ModuleType("frappe")
	fake.session = types.SimpleNamespace(user="Guest")
	fake.flags = types.SimpleNamespace(in_web_form=False)
	module = types.ModuleType(MODULE)
	module.PersonalDataDownloadRequest = Base
	parts = MODULE.split(".")
	for end in range(2, len(parts)):
		name = ".".join(parts[:end])
		monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
	monkeypatch.setitem(sys.modules, "frappe", fake)
	monkeypatch.setitem(sys.modules, MODULE, module)
	spec = importlib.util.spec_from_file_location(
		"data_requests_under_test", APP / "api" / "data_requests.py"
	)
	loaded = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(loaded)
	return loaded.DataDownloadRequest, fake


@pytest.mark.parametrize("user", ["Guest", "staff@example.com"])
def test_nobody_without_permission_reaches_the_name_lookup(request_class, user):
	request, fake = request_class
	fake.session.user = user
	with pytest.raises(Refused):
		request().insert()


def test_the_web_form_and_our_own_code_are_left_to_frappe(request_class):
	request, fake = request_class
	assert request().insert(ignore_permissions=True) == "inserted"
	doc = request()
	doc.flags.ignore_permissions = True
	assert doc.insert() == "inserted"
	fake.flags.in_web_form = True
	assert request().insert() == "inserted"


def test_every_page_names_the_roles_that_may_open_it():
	pages = sorted((APP / "admin_panel" / "page").glob("*/*.json"))
	assert len(pages) >= 10
	assert [page.stem for page in pages if not json.loads(page.read_text())["roles"]] == []


def test_installing_keeps_the_page_roles():
	# setup.sync_pages() saves its own list over the pages after every migrate.
	setup = (APP / "admin_panel" / "setup.py").read_text()
	assert '"roles": [' in setup
	assert '"roles": []' not in setup


def test_the_newsletter_sign_up_is_replaced():
	namespace = {}
	exec((APP / "hooks.py").read_text(), namespace)
	overrides = namespace["override_whitelisted_methods"]
	for name in ("subscribe", "confirm_subscription"):
		path = f"frappe.email.doctype.newsletter.newsletter.{name}"
		assert overrides[path] == f"admin_panel.api.email_safety.{name}"
	for path in ("frappe.www.contact.send_message", "erpnext.templates.utils.send_message"):
		assert overrides[path] == "admin_panel.api.email_safety.send_contact_message"
	assert namespace["website_context"]["hide_footer_signup"]
	assert (
		namespace["override_doctype_class"]["Personal Data Download Request"]
		== "admin_panel.api.data_requests.DataDownloadRequest"
	)
