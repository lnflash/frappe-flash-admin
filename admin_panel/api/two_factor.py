"""Closes the sign-ins that skip Frappe's two-factor login.

Frappe asks for a code only in its password login. The link in a "Forgot
password" email, "Login with email link" and social logins all sign the person
in directly, so anyone who can read that person's email gets in without a code.

Every one of those ends in ``LoginManager.post_login``, which runs the
``on_login`` hook before it opens the session. The hook checks the code again
for the person being signed in, rather than trying to tell the sign-in routes
apart: one request can name two of them (``cmd`` in the body, another in the
path).

It does nothing while two-factor is off. It covers the "OTP App" method, the
one Flash uses. "Impersonate" is refused as well while two-factor is on.

Someone with no authenticator yet cannot reset their password by email: Frappe
emails the setup code after the first password login, so their mailbox alone
would be enough. An admin sets their password and enrols them with
``scripts/erp-two-factor.sh`` in lnflash/deployments.
"""

import frappe
import pyotp
from frappe import _
from frappe.auth import get_login_attempt_tracker, validate_ip_address
from frappe.core.doctype.activity_log.activity_log import add_authentication_log
from frappe.twofactor import get_default, get_otpsecret_for_, get_verification_method, should_run_2fa
from frappe.utils import today


class TwoFactorRequired(frappe.AuthenticationError):
	pass


def require_code(login_manager):
	"""``on_login`` hook: refuse to open a session without a valid code."""
	user = login_manager.user
	# Only a real web request has an address; `bench browse` fakes a request.
	if not frappe.request or not frappe.local.request_ip or user == "Guest":
		return
	# Changing your own password while signed in renews your own session.
	if user == frappe.session.user:
		return
	if not should_run_2fa(user) or get_verification_method() != "OTP App":
		return

	code = str(frappe.form_dict.get("otp") or "")
	if code:
		# Refuses a locked account, and counts wrong codes towards the lock.
		tracker = get_login_attempt_tracker(user)
		# The password login has just checked this code with no allowance. One
		# step is allowed here so that it cannot expire between the two checks.
		if pyotp.TOTP(get_otpsecret_for_(user)).verify(code, valid_window=1):
			return
		tracker.add_failure_attempt()
		add_authentication_log("Incorrect Verification code", user, status="Failed")

	frappe.throw(
		_("Please sign in with your password and your authenticator code."),
		TwoFactorRequired,
	)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def update_password(
	new_password: str,
	logout_all_sessions: int = 0,
	key: str | None = None,
	old_password: str | None = None,
):
	"""Frappe's ``update_password``, sending two-factor users to the login page.

	Frappe signs the person in as its last step. ``require_code`` refuses that,
	which would undo the new password too, so finish the reset without it.
	"""
	from frappe.core.doctype.user.user import update_password as frappe_update_password

	login_manager = frappe.local.login_manager
	try:
		return frappe_update_password(
			new_password, logout_all_sessions=logout_all_sessions, key=key, old_password=old_password
		)
	except TwoFactorRequired:
		user = login_manager.user
		# Frappe makes these checks after the hook. An error undoes the reset.
		if not frappe.db.get_value("User", user, "enabled"):
			frappe.throw(_("User {0} is disabled").format(user), frappe.AuthenticationError)
		validate_ip_address(user)
		login_manager.validate_hour()
		if not get_default(user + "_otplogin"):
			frappe.throw(
				_("Ask an administrator to reset your password and set up your authenticator app."),
				TwoFactorRequired,
			)
		login_manager.user = frappe.session.user
		frappe.clear_messages()
		frappe.db.set_value("User", user, {"last_password_reset_date": today(), "reset_password_key": ""})
		return "/login"
