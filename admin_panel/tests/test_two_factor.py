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
	state = types.SimpleNamespace(on=True, method="OTP App", saved=[], frappe_update=None)

	frappe = types.ModuleType("frappe")
	frappe.AuthenticationError = AuthenticationError
	frappe._ = lambda text: text
	frappe.whitelist = lambda **_kwargs: lambda function: function
	frappe.request = object()
	frappe.session = types.SimpleNamespace(user="Guest")
	frappe.form_dict = {}
	frappe.local = types.SimpleNamespace(login_manager=types.SimpleNamespace(user=None))
	frappe.db = types.SimpleNamespace(set_value=lambda *args: state.saved.append(args))
	frappe.clear_messages = lambda: None

	def throw(message, exception):
		raise exception(message)

	frappe.throw = throw

	twofactor = types.ModuleType("frappe.twofactor")
	twofactor.should_run_2fa = lambda user: state.on
	twofactor.get_verification_method = lambda: state.method
	twofactor.get_otpsecret_for_ = lambda user: f"secret of {user}"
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


def test_reset_link_saves_the_password_and_asks_for_a_normal_sign_in(env):
	def frappe_update(new_password, logout_all_sessions, key, old_password):
		env.frappe.local.login_manager.user = USER
		env.module.require_code(env.frappe.local.login_manager)

	env.frappe_update = frappe_update
	assert env.module.update_password("new", key="k") == "/login"
	assert env.frappe.local.login_manager.user == "Guest"
	assert env.saved == [("User", USER, {"last_password_reset_date": "2026-12-23", "reset_password_key": ""})]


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
