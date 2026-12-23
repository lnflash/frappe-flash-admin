"""The on_login gate that keeps two-factor from being skipped.

two_factor imports frappe and pyotp, which CI does not have. Stubs are put in
place only while the module loads, so other test modules keep their own.
"""

import importlib.util
import pathlib
import sys
import types

import pytest

APP = pathlib.Path(__file__).resolve().parents[1]
USER = "a@getflash.io"


class AuthenticationError(Exception):
	pass


@pytest.fixture
def env(monkeypatch):
	"""The module under test, with two-factor on and a guest making a request."""
	state = types.SimpleNamespace(
		on=True,
		method="OTP App",
		saved=[],
		frappe_update=None,
		failures=[],
		locked=False,
		enabled=1,
		enrolled=1,
		refuse_ip=False,
		refuse_hour=False,
	)

	frappe = types.ModuleType("frappe")
	frappe.AuthenticationError = AuthenticationError
	frappe._ = lambda text: text
	frappe.whitelist = lambda **_kwargs: lambda function: function
	frappe.request = object()
	frappe.session = types.SimpleNamespace(user="Guest")
	frappe.form_dict = {}

	def refuse(when):
		if when:
			raise AuthenticationError("refused")

	frappe.local = types.SimpleNamespace(
		request_ip="203.0.113.9",
		login_manager=types.SimpleNamespace(user=None, validate_hour=lambda: refuse(state.refuse_hour)),
	)
	frappe.db = types.SimpleNamespace(
		set_value=lambda *args: state.saved.append(args), get_value=lambda *args: state.enabled
	)
	frappe.clear_messages = lambda: None

	def throw(message, exception):
		raise exception(message)

	frappe.throw = throw

	twofactor = types.ModuleType("frappe.twofactor")
	twofactor.should_run_2fa = lambda user: state.on
	twofactor.get_verification_method = lambda: state.method
	twofactor.get_otpsecret_for_ = lambda user: f"secret of {user}"
	twofactor.get_default = lambda key: state.enrolled
	auth = types.ModuleType("frappe.auth")
	auth.validate_ip_address = lambda user: refuse(state.refuse_ip)

	def tracker(user):
		refuse(state.locked)
		return types.SimpleNamespace(add_failure_attempt=lambda: state.failures.append(user))

	auth.get_login_attempt_tracker = tracker
	log = types.ModuleType("frappe.core.doctype.activity_log.activity_log")
	log.add_authentication_log = lambda *args, **kwargs: None
	utils = types.ModuleType("frappe.utils")
	utils.today = lambda: "2026-12-23"
	user_module = types.ModuleType("frappe.core.doctype.user.user")
	user_module.update_password = lambda *args, **kwargs: state.frappe_update(*args, **kwargs)
	pyotp = types.ModuleType("pyotp")
	pyotp.TOTP = lambda secret: types.SimpleNamespace(
		verify=lambda code, valid_window: (secret, code) == (f"secret of {USER}", "123456")
	)

	modules = {
		"frappe": frappe,
		"frappe.twofactor": twofactor,
		"frappe.auth": auth,
		"frappe.core.doctype.activity_log": types.ModuleType("frappe.core.doctype.activity_log"),
		"frappe.core.doctype.activity_log.activity_log": log,
		"frappe.utils": utils,
		"frappe.core": types.ModuleType("frappe.core"),
		"frappe.core.doctype": types.ModuleType("frappe.core.doctype"),
		"frappe.core.doctype.user": types.ModuleType("frappe.core.doctype.user"),
		"frappe.core.doctype.user.user": user_module,
		"pyotp": pyotp,
	}
	for name, module in modules.items():
		monkeypatch.setitem(sys.modules, name, module)
	spec = importlib.util.spec_from_file_location("two_factor_under_test", APP / "api" / "two_factor.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	state.frappe, state.module = frappe, module
	return state


def sign_in(env, user=USER):
	env.module.require_code(types.SimpleNamespace(user=user))


def test_refuses_a_sign_in_without_a_code(env):
	with pytest.raises(env.module.TwoFactorRequired):
		sign_in(env)


@pytest.mark.parametrize("otp", ["000000", "", None, ["123456"]])
def test_refuses_a_wrong_code(env, otp):
	env.frappe.form_dict = {"otp": otp}
	with pytest.raises(env.module.TwoFactorRequired):
		sign_in(env)


def test_wrong_codes_count_towards_the_lock(env):
	env.frappe.form_dict = {"otp": "000000"}
	with pytest.raises(env.module.TwoFactorRequired):
		sign_in(env)
	assert env.failures == [USER]
	env.frappe.form_dict, env.locked = {"otp": "123456"}, True
	with pytest.raises(AuthenticationError):
		sign_in(env)


def test_accepts_the_right_code(env):
	env.frappe.form_dict = {"otp": "123456"}
	sign_in(env)


def test_a_code_opens_only_its_owners_account(env):
	env.frappe.form_dict = {"otp": "123456"}
	with pytest.raises(env.module.TwoFactorRequired):
		sign_in(env, "someone-else@getflash.io")


def test_being_signed_in_as_someone_else_is_no_help(env):
	env.frappe.session.user = "someone-else@getflash.io"
	with pytest.raises(env.module.TwoFactorRequired):
		sign_in(env)


def test_leaves_other_sign_ins_alone(env):
	sign_in(env, "Guest")
	env.frappe.session.user = USER
	sign_in(env)
	env.frappe.session.user = "Guest"
	env.on = False
	sign_in(env)
	env.on, env.method = True, "Email"
	sign_in(env)
	env.method, env.frappe.request = "OTP App", None
	sign_in(env)
	# `bench browse`: a made-up request, with no address
	env.frappe.request, env.frappe.local.request_ip = object(), None
	sign_in(env)


def test_reset_link_saves_the_password_and_asks_for_a_normal_sign_in(env):
	def frappe_update(new_password, logout_all_sessions, key, old_password):
		env.frappe.local.login_manager.user = USER
		env.module.require_code(env.frappe.local.login_manager)

	env.frappe_update = frappe_update
	assert env.module.update_password("new", key="k") == "/login"
	assert env.frappe.local.login_manager.user == "Guest"
	assert env.saved == [("User", USER, {"last_password_reset_date": "2026-12-23", "reset_password_key": ""})]


@pytest.mark.parametrize(
	"setting, value", [("enabled", 0), ("refuse_ip", True), ("refuse_hour", True), ("enrolled", None)]
)
def test_reset_is_refused_where_a_sign_in_would_be(env, setting, value):
	def frappe_update(*_args, **_kwargs):
		env.frappe.local.login_manager.user = USER
		env.module.require_code(env.frappe.local.login_manager)

	env.frappe_update = frappe_update
	setattr(env, setting, value)
	with pytest.raises(AuthenticationError):
		env.module.update_password("new", key="k")
	assert env.saved == []


def test_reset_without_two_factor_is_unchanged(env):
	env.frappe_update = lambda *args, **kwargs: "/app"
	assert env.module.update_password("new", key="k") == "/app"
	assert env.saved == []


def test_hooks_are_registered():
	hooks = {}
	exec((APP / "hooks.py").read_text(), hooks)
	assert hooks["on_login"] == "admin_panel.api.two_factor.require_code"
	assert hooks["override_whitelisted_methods"] == {
		"frappe.core.doctype.user.user.update_password": "admin_panel.api.two_factor.update_password"
	}
