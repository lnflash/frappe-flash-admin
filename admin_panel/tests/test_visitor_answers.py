"""What a visitor learns from signing in, and from asking for a record."""

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]
REPO = APP.parent


class PermissionError_(Exception):
	pass


class DoesNotExistError(Exception):
	pass


class SecurityException(Exception):
	pass


@pytest.fixture
def frappe(monkeypatch):
	"""The parts of Frappe the module touches, with one user who has a password."""
	fake = types.ModuleType("frappe")
	fake.PermissionError = PermissionError_
	fake.DoesNotExistError = DoesNotExistError
	fake.SecurityException = type("SecurityException", (SecurityException,), {})
	fake._ = lambda text: text
	fake.whitelist = lambda **kwargs: lambda function: function
	fake.request = types.SimpleNamespace(method="POST", path="/api/method/login", args={})
	fake.clear_last_message = lambda: fake.cleared.append(1)
	fake.cleared = []
	fake.session = types.SimpleNamespace(user="Guest")
	fake.form_dict = {}
	fake.headers = {}
	fake.get_request_header = lambda name, default=None: fake.headers.get(name, default)

	def throw(message, exc):
		raise exc(message)

	def has_permission(doctype, ptype):
		if doctype == "Nothing":
			raise DoesNotExistError
		return doctype == "Web Page"

	fake.throw = throw
	fake.has_permission = has_permission

	hashed = []

	class Query:
		names = None

		def from_(self, table):
			return self

		def select(self, column):
			return self

		def limit(self, count):
			return self

		def where(self, condition):
			return self

		def run(self):
			return fake.password_rows

	class Column:
		def __eq__(self, other):
			return self

		def __and__(self, other):
			return self

		__hash__ = None

	fake.password_rows = []
	fake.qb = Query()
	fake.hashed = hashed

	password = types.ModuleType("frappe.utils.password")
	password.Auth = types.SimpleNamespace(
		name=Column(), doctype=Column(), fieldname=Column(), encrypted=Column()
	)
	password.passlibctx = types.SimpleNamespace(dummy_verify=lambda: hashed.append("dummy"))

	class LoginManager:
		def login(self):
			return "signed in"

	class User:
		@classmethod
		def find_by_credentials(cls, user_name, password, validate_password=True):
			if user_name == "unknown":
				return None
			return {"name": user_name, "is_authenticated": password == "right"}

	auth = types.ModuleType("frappe.auth")
	auth.LoginManager = LoginManager
	fake.wrong = []
	auth.get_login_attempt_tracker = lambda key: types.SimpleNamespace(
		add_failure_attempt=lambda: fake.wrong.append(key)
	)
	user = types.ModuleType("frappe.core.doctype.user.user")
	user.User = User
	for name, module in {
		"frappe": fake,
		"frappe.auth": auth,
		"frappe.core.doctype.user.user": user,
		"frappe.utils.password": password,
	}.items():
		monkeypatch.setitem(sys.modules, name, module)
	for name in ("frappe.core", "frappe.core.doctype", "frappe.core.doctype.user", "frappe.utils"):
		monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
	fake.LoginManager, fake.User = LoginManager, User
	return fake


@pytest.fixture
def answers(frappe):
	spec = importlib.util.spec_from_file_location("visitor_answers_test", APP / "api" / "visitor_answers.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


@pytest.mark.parametrize("method", ["GET", "HEAD", "PUT"])
def test_sign_in_is_refused_unless_posted(method, frappe, answers):
	answers.install()
	assert frappe.LoginManager().login() == "signed in"
	frappe.request.method = method
	with pytest.raises(PermissionError_):
		frappe.LoginManager().login()


def test_install_changes_frappe_once(frappe, answers):
	answers.install()
	login = frappe.LoginManager.login
	answers.install()
	assert frappe.LoginManager.login is login
	assert frappe.SecurityException.http_status_code == 417


@pytest.mark.parametrize(
	"name, password, has_password, extra_checks",
	[
		("unknown", "wrong", False, 1),
		("no-password-set", "wrong", False, 1),
		("staff", "wrong", True, 0),
		("staff", "right", True, 0),
	],
)
def test_every_sign_in_checks_one_password(name, password, has_password, extra_checks, frappe, answers):
	answers.install()
	frappe.password_rows = [(name,)] if has_password else []
	found = frappe.User.find_by_credentials(name, password)
	assert (found is None) == (name == "unknown")
	assert len(frappe.hashed) == extra_checks
	assert frappe.wrong == (["unknown:unknown"] if name == "unknown" else [])


@pytest.mark.parametrize("field", ["usr", "pwd"])
def test_sign_in_details_are_refused_in_the_address(field, frappe, answers):
	answers.install()
	frappe.request.args = {field: "x"}
	with pytest.raises(PermissionError_):
		frappe.LoginManager().login()


def test_looking_a_user_up_without_a_password_checks_none(frappe, answers):
	answers.install()
	frappe.User.find_by_credentials("unknown", "", validate_password=False)
	assert frappe.hashed == []


@pytest.mark.parametrize(
	"path",
	[
		"/api/resource/User/Administrator",
		"/api/resource/User/nobody@example.com",
		"/api/v1/resource/User/Administrator",
		"/api/v2/document/User/Administrator/",
		"/api/resource/Nothing/x",
		"/User/Administrator",
		"/user/nobody@example.com",
	],
)
def test_visitors_are_refused_before_the_record_is_read(path, frappe, answers):
	frappe.request.path = path
	with pytest.raises(PermissionError_) as refused:
		answers.refuse_unreadable_records()
	assert str(refused.value) == ""
	# Frappe's "not found" message must not go out with the refusal.
	assert bool(frappe.cleared) == ("Nothing" in path)


def test_a_browsers_advance_check_passes(frappe, answers):
	frappe.request.path, frappe.request.method = "/api/resource/Customer/X", "OPTIONS"
	answers.refuse_unreadable_records()


@pytest.mark.parametrize("path", ["/api/resource/Web Page/about", "/api/method/ping", "/login", "/"])
def test_other_visitor_requests_pass(path, frappe, answers):
	frappe.request.path = path
	answers.refuse_unreadable_records()


@pytest.mark.parametrize("field", ["doctype", "dt", "reference_doctype"])
@pytest.mark.parametrize("value", ["User", "user", " USER "])
def test_visitors_cannot_name_a_user_record_elsewhere(field, value, frappe, answers):
	frappe.request.path = "/printview"
	frappe.form_dict = {field: value, "name": "Administrator"}
	with pytest.raises(PermissionError_):
		answers.refuse_unreadable_records()


def test_print_links_for_other_records_pass(frappe, answers):
	frappe.request.path = "/printview"
	frappe.form_dict = {"doctype": "Sales Invoice", "name": "1", "key": "k"}
	answers.refuse_unreadable_records()


def test_signed_in_users_and_key_holders_are_left_alone(frappe, answers):
	frappe.request.path = "/api/resource/User/Administrator"
	frappe.session.user = "staff@example.com"
	answers.refuse_unreadable_records()
	# A wrong key keeps Frappe's own answer.
	frappe.session.user = "Guest"
	frappe.headers = {"Authorization": "token wrong:key"}
	answers.refuse_unreadable_records()
	# Frappe ignores a header without a value, so it is a visitor like any other.
	frappe.headers = {"Authorization": "token"}
	with pytest.raises(PermissionError_):
		answers.refuse_unreadable_records()


def test_website_comments_are_closed(answers):
	with pytest.raises(PermissionError_):
		answers.add_comment()


def test_hooks_are_registered():
	hooks = {}
	exec((APP / "hooks.py").read_text(), hooks)
	assert "admin_panel.api.visitor_answers.install" in hooks["before_request"]
	assert hooks["auth_hooks"] == ["admin_panel.api.visitor_answers.refuse_unreadable_records"]
	assert (
		hooks["override_whitelisted_methods"]["frappe.templates.includes.comments.comments.add_comment"]
		== "admin_panel.api.visitor_answers.add_comment"
	)
	assert "/assets/admin_panel/js/plain_text_cells.js" in hooks["app_include_js"]


DATA = {"fieldtype": "Data", "parent": "Activity Log"}
FORMATTERS = """
const frappe = { form: { formatters: {
	Data: (value, df) => (value == null ? "" : value),
	Text: (value) => frappe.form.formatters.Data(value),
	SmallText: (value) => frappe.form.formatters.Text(value),
} } };
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
@pytest.mark.parametrize(
	"formatter, df, value, shown",
	[
		("Data", DATA, "<img src=x onerror=a()>", "&lt;img src=x onerror=a()&gt;"),
		("Data", DATA, "A &amp; B &lt;i&gt;", "A &amp; B &lt;i&gt;"),
		("Data", DATA, None, ""),
		("Data", DATA, 5, 5),
		("Data", {**DATA, "options": "URL"}, "<b>", "<b>"),
		("Data", {**DATA, "fieldtype": "HTML"}, "<b>x</b>", "<b>x</b>"),
		("Data", {**DATA, "fieldtype": "Barcode"}, "<svg></svg>", "<svg></svg>"),
		# A report's column, which can hold a link its script built.
		("Data", {"fieldtype": "Data"}, "<a href='/app'>x</a>", "<a href='/app'>x</a>"),
		("Data", {**DATA, "fieldtype": "Long Text"}, "<i>x</i>", "&lt;i&gt;x&lt;/i&gt;"),
		("SmallText", {}, "<i>12 Main St</i><br>Kingston", "&lt;i&gt;12 Main St&lt;/i&gt;<br>Kingston"),
		("SmallText", {}, "<br onclick=a()>", "&lt;br onclick=a()&gt;"),
	],
)
def test_cells_show_text(formatter, df, value, shown):
	script = (APP / "public" / "js" / "plain_text_cells.js").read_text()
	call = f"frappe.form.formatters.{formatter}({json.dumps(value)}, {json.dumps(df)})"
	run = subprocess.run(
		["node", "-e", f"{FORMATTERS}{script}\nconsole.log(JSON.stringify({call}))"],
		capture_output=True,
		text=True,
		check=True,
	)
	assert json.loads(run.stdout) == shown


@pytest.fixture
def harden():
	spec = importlib.util.spec_from_file_location("harden_realtime", REPO / "docker" / "harden_realtime.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


def test_live_update_build_step(harden, tmp_path):
	(tmp_path / "middlewares").mkdir()
	index, authenticate = tmp_path / "index.js", tmp_path / "middlewares" / "authenticate.js"
	index.write_text("before" + harden.DEVELOPER_EVENT + "after")
	authenticate.write_text("{\n" + harden.KNOWN_USER + "}")
	harden.main(tmp_path)
	assert index.read_text() == "beforeafter"
	assert re.search(r'"Guest"\) \{.*return;.*socket\.user =', authenticate.read_text(), re.DOTALL)
	# The build stops when the code isn't there as expected.
	with pytest.raises(SystemExit):
		harden.main(tmp_path)


def test_dockerfile_runs_the_build_step():
	assert (
		"docker/harden_realtime.py /home/frappe/frappe-bench/apps/frappe/realtime"
		in (REPO / "Dockerfile").read_text()
	)
