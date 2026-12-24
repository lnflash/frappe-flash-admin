"""Emails must not make the ERP load anything named in their text.

These run the real premailer against a stand-in for Frappe's email builder.
"""

import html
import http.server
import importlib.util
import sys
import threading
import types
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]


class InvalidEmail(Exception):
	pass


@pytest.fixture
def frappe(monkeypatch, tmp_path):
	"""The parts of Frappe the module touches, with one stylesheet of its own."""
	(tmp_path / "email.css").write_text(".own { color: green }")
	monkeypatch.chdir(tmp_path)

	fake = types.ModuleType("frappe")
	fake._ = lambda text: text
	fake.whitelist = lambda **kwargs: lambda method: method
	fake.get_hooks = lambda name: ["email.bundle.css", "gone.css"] if name == "email_css" else []
	fake.InvalidEmailAddressError = InvalidEmail

	def throw(message, exc):
		raise exc(message)

	fake.throw = throw

	email = types.ModuleType("frappe.email")
	body = types.ModuleType("frappe.email.email_body")
	body.inline_style_in_html = lambda html: "frappe's own"
	body.get_filecontent_from_path = lambda path: b"content of " + (path or "").encode()
	email.email_body = body
	utils = types.ModuleType("frappe.utils")
	utils.escape_html = html.escape
	jinja = types.ModuleType("frappe.utils.jinja_globals")
	jinja.bundled_asset = lambda path: "/" + path.replace(".bundle", "")

	for module in (fake, email, body, utils, jinja):
		monkeypatch.setitem(sys.modules, module.__name__, module)
	return fake


@pytest.fixture
def safety(frappe):
	spec = importlib.util.spec_from_file_location("email_safety_under_test", APP / "api" / "email_safety.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


@pytest.fixture
def server():
	"""An internal service that records who asked for what."""
	seen = []

	class Handler(http.server.BaseHTTPRequestHandler):
		def do_GET(self):
			seen.append(self.path)
			self.send_response(200)
			self.end_headers()
			self.wfile.write(b".own { color: red }")

		def log_message(self, *args):
			pass

	httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
	threading.Thread(target=httpd.serve_forever, daemon=True).start()
	yield types.SimpleNamespace(url=f"http://127.0.0.1:{httpd.server_port}", seen=seen)
	httpd.shutdown()


def page(planted):
	return f'<html><head></head><body><p class="own">hello</p>{planted}</body></html>'


@pytest.mark.parametrize(
	"planted",
	[
		'<link rel="stylesheet" href="{url}/a">',
		'<link rel="alternate stylesheet" href="{url}/b">',
		'<link rel="stylesheet" href="//{host}/c">',
		'<style>@import url("{url}/d");</style>',
		'<style>@import "{url}/e"; .own {{ color: blue }}</style>',
		'<link rel="stylesheet">',
	],
)
def test_no_address_is_opened(safety, server, planted):
	html = safety.inline_style_in_html(
		page(planted.format(url=server.url, host=server.url.removeprefix("http://")))
	)
	assert server.seen == []
	assert "hello" in html and "red" not in html


@pytest.mark.parametrize("scheme", ["", "file://"])
@pytest.mark.parametrize(
	"planted", ['<link rel="stylesheet" href="{}">', '<style>@import url("{}");</style>']
)
def test_no_file_is_opened(safety, tmp_path, planted, scheme):
	secret = tmp_path / "site_config.json"
	secret.write_text(".own { color: red }")
	assert "red" not in safety.inline_style_in_html(page(planted.format(f"{scheme}{secret}")))


def test_own_styles_still_apply(safety):
	html = safety.inline_style_in_html(page("<style>.own { font-size: 9px }</style>"))
	assert "color:green" in html.replace(" ", "")
	assert "font-size:9px" in html.replace(" ", "")


def test_private_files_cannot_be_placed_in_an_email(safety):
	safety.install()
	read = sys.modules["frappe.email.email_body"].get_filecontent_from_path
	assert read("/private/files/id.png") is None
	assert read("private/files/id.png") is None
	assert read("/files/logo.png") == b"content of /files/logo.png"
	assert read(None) == b"content of "


def test_install_replaces_frappes_functions_once(safety):
	body = sys.modules["frappe.email.email_body"]
	safety.install()
	styled, read = body.inline_style_in_html, body.get_filecontent_from_path
	safety.install()
	assert styled is safety.inline_style_in_html
	assert body.inline_style_in_html is styled and body.get_filecontent_from_path is read


@pytest.mark.parametrize(
	"typed",
	[
		'"<link rel=stylesheet href=//a.example>" <a@example.com>',
		"Name <a@example.com>",
		"a@example.com, b@example.com",
		"a@example.com\nb",
		"<b>@example.com",
		"",
		None,
	],
)
def test_deletion_request_refuses_more_than_an_address(safety, typed):
	with pytest.raises(InvalidEmail):
		safety.require_bare_address(types.SimpleNamespace(email=typed))


@pytest.mark.parametrize(
	"typed", ["a@example.com", "first.last+tag@mail.example.co", " o'brien@example.com\n"]
)
def test_deletion_request_accepts_an_address(safety, typed):
	doc = types.SimpleNamespace(email=typed)
	safety.require_bare_address(doc)
	assert doc.email == typed.strip()


def test_contact_subject_is_escaped(safety, monkeypatch):
	sent = {}
	contact = types.ModuleType("frappe.www.contact")
	contact.send_message = lambda **kwargs: sent.update(kwargs)
	monkeypatch.setitem(sys.modules, "frappe.www", types.ModuleType("frappe.www"))
	monkeypatch.setitem(sys.modules, "frappe.www.contact", contact)
	safety.send_contact_message("a@example.com", "hi", "</title><b>")
	assert sent == {"sender": "a@example.com", "message": "hi", "subject": "&lt;/title&gt;&lt;b&gt;"}


def test_hooks_are_registered():
	hooks = {}
	exec((APP / "hooks.py").read_text(), hooks)
	assert hooks["before_request"] == ["admin_panel.api.email_safety.install"]
	assert hooks["before_job"] == ["admin_panel.api.email_safety.install"]
	assert hooks["doc_events"]["Personal Data Deletion Request"] == {
		"validate": "admin_panel.api.email_safety.require_bare_address"
	}
	assert hooks["override_whitelisted_methods"]["frappe.www.contact.send_message"] == (
		"admin_panel.api.email_safety.send_contact_message"
	)
