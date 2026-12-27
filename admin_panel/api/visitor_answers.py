"""What a visitor who isn't signed in is told.

- Signing in is POST only, with the name and password in the body.
- Signing in takes as long, and locks as soon, for an unknown name as for a
  known one. A lock is an ordinary refusal instead of a server error.
- Records a visitor can't read get one answer, whether they exist or not.
- Website comments aren't used, and are closed.

Frappe has no hook for the first two, so ``install`` changes them once per
process, from ``before_request``. Frappe signs people in before it runs that
hook, so the first request of a new process still gets Frappe's own answers. ``refuse_unreadable_records`` runs from
``auth_hooks``: only there is an API key's user known.
"""

import functools
import re

import frappe
from frappe import _

RECORD = re.compile(r"/api/(?:v1/)?resource/([^/]+)/.|/api/v2/document/([^/]+)/.")
# Fields that name a record's type outside those paths, such as print links.
TYPE_FIELDS = ("doctype", "dt", "ref_doctype", "reference_doctype")


def _post_only(frappe_login):
	@functools.wraps(frappe_login)
	def login(self):
		in_address = "usr" in frappe.request.args or "pwd" in frappe.request.args
		if frappe.request.method != "POST" or in_address:
			frappe.throw(_("Not permitted"), frappe.PermissionError)
		return frappe_login(self)

	return login


def _same_time(find_by_credentials):
	from frappe.auth import get_login_attempt_tracker
	from frappe.utils.password import Auth, passlibctx

	def has_password(user):
		return (
			frappe.qb.from_(Auth)
			.select(Auth.name)
			.where((Auth.doctype == "User") & (Auth.name == user))
			.where((Auth.fieldname == "password") & (Auth.encrypted == 0))
			.limit(1)
			.run()
		)

	@functools.wraps(find_by_credentials)
	def find(cls, user_name, password, validate_password=True):
		user = find_by_credentials(cls, user_name, password, validate_password)
		if validate_password and not (user and (user["is_authenticated"] or has_password(user["name"]))):
			passlibctx.dummy_verify()
			if not user:
				# Frappe counts wrong passwords per user too. This refuses a locked name.
				get_login_attempt_tracker(f"unknown:{user_name.casefold()[:140]}").add_failure_attempt()
		return user

	return find


def install():
	"""``before_request`` hook."""
	from frappe.auth import LoginManager
	from frappe.core.doctype.user.user import User

	if getattr(LoginManager, "_visitor_answers", False):
		return
	LoginManager._visitor_answers = True
	LoginManager.login = _post_only(LoginManager.login)
	User.find_by_credentials = classmethod(_same_time(User.find_by_credentials.__func__))
	# The login page shows the message of a 417.
	frappe.SecurityException.http_status_code = 417


def _can_read(doctype):
	try:
		return frappe.has_permission(doctype, "read")
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		return False


def refuse_unreadable_records():
	"""``auth_hooks`` hook."""
	# A browser's OPTIONS check comes without the key that the real request has.
	if frappe.session.user != "Guest" or frappe.request.method == "OPTIONS":
		return
	# Frappe itself refuses an Authorization header that signed nobody in.
	if len(frappe.get_request_header("Authorization", "").split(" ")) == 2:
		return

	record = RECORD.match(frappe.request.path)
	if record and not _can_read(record[1] or record[2]):
		raise frappe.PermissionError
	# The other address of a record's print page.
	if frappe.request.path.casefold().startswith("/user/"):
		raise frappe.PermissionError
	# Print links with a key are open to visitors, but never for a user.
	for field in TYPE_FIELDS:
		if str(frappe.form_dict.get(field) or "").strip().casefold() == "user":
			raise frappe.PermissionError


@frappe.whitelist(methods=["POST"])
def add_comment():
	"""Replaces website comments, which answer differently for a user's address."""
	frappe.throw(_("Comments are closed."), frappe.PermissionError)
