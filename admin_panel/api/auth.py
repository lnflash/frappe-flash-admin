"""
Role-based access control for admin_panel API endpoints.

All whitelisted endpoints require authentication + specific roles.
This prevents any logged-in Frappe user from calling admin/financial operations.
"""

import functools

import frappe

# Roles that can access admin API endpoints
ADMIN_ROLES = ["System Manager", "Accounts Manager", "Flash Admin"]

# Stricter roles for financial mutations
FINANCIAL_ROLES = ["System Manager", "Accounts Manager"]

# Audit / assistant role: open every admin page and call every read endpoint,
# never a mutation. Desk access is required so the role can use the panel.
READ_ONLY_ROLE = "Flash Read Only"

# Reads that today sit behind require_admin. Financial reads keep their
# narrower writer set and only add READ_ONLY_ROLE (see FINANCIAL_READ_ROLES).
READ_ROLES = [*ADMIN_ROLES, *FINANCIAL_ROLES, READ_ONLY_ROLE]
FINANCIAL_READ_ROLES = [*FINANCIAL_ROLES, READ_ONLY_ROLE]


def require_roles(allowed_roles=None):
	"""Decorator: require the caller to have at least one of the allowed roles.

	Usage:
	    @frappe.whitelist()
	    @require_roles()  # uses ADMIN_ROLES by default
	    def my_endpoint(...):

	    @frappe.whitelist()
	    @require_roles(["System Manager"])
	    def sensitive_endpoint(...):
	"""
	if allowed_roles is None:
		allowed_roles = ADMIN_ROLES

	def decorator(func):
		@functools.wraps(func)
		def wrapper(*args, **kwargs):
			user = frappe.session.user
			if user == "Administrator":
				return func(*args, **kwargs)

			user_roles = set(frappe.get_roles(user))
			if not user_roles.intersection(allowed_roles):
				frappe.throw(
					f"User {user} does not have permission to perform this action. "
					f"Required roles: {', '.join(allowed_roles)}",
					frappe.PermissionError,
				)
			return func(*args, **kwargs)

		return wrapper

	return decorator


def require_admin():
	"""Shortcut for admin-level endpoints."""
	return require_roles(ADMIN_ROLES)


def require_financial():
	"""Shortcut for financial endpoints (cashout, journal entries)."""
	return require_roles(FINANCIAL_ROLES)


def require_read():
	"""Read endpoints: admin roles, financial roles, and Flash Read Only."""
	return require_roles(READ_ROLES)


def require_financial_read():
	"""Financial reads: System Manager, Accounts Manager, and Flash Read Only.

	Flash Admin stays excluded, matching require_financial.
	"""
	return require_roles(FINANCIAL_READ_ROLES)


def audit_log(action, doc_type, doc_name, details=None):
	"""Write a best-effort audit entry (Frappe Comment) for admin mutations.

	Note: Comments are editable/deletable by System Managers, so this is a
	traceability aid, not a tamper-proof log. A dedicated append-only audit
	DocType is tracked as a follow-up.

	Args:
	    action: e.g. "approve_upgrade", "reject_upgrade", "update_status"
	    doc_type: Frappe DocType name
	    doc_name: Document name/ID
	    details: Optional dict with additional context
	"""
	# A failed insert raises through frappe.throw, which first queues its
	# message for the response. Swallowing the exception alone still shows the
	# operator an error dialog after an action that succeeded, so drop whatever
	# this write queued along with it.
	message_log = getattr(getattr(frappe, "local", None), "message_log", None)
	queued_before = len(message_log) if isinstance(message_log, list) else None
	try:
		log = frappe.get_doc(
			{
				"doctype": "Comment",
				"comment_type": "Info",
				"reference_doctype": doc_type,
				"reference_name": str(doc_name),
				"content": (f"[{action}] by {frappe.session.user}" + (f" — {details}" if details else "")),
			}
		)
		log.insert(ignore_permissions=True)
	except Exception as exc:
		# Audit logging is best-effort — don't block the operation
		if queued_before is not None:
			del message_log[queued_before:]
		frappe.logger().warning(f"Failed to write audit log for {action} on {doc_type} {doc_name}: {exc}")
