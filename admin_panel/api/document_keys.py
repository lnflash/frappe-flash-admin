"""Keeps the ID document field on upgrade requests to file paths.

The form uses the field's value as a link address, so it may only hold what
the ERP or the Flash backend puts there: the path of a stored file.
"""

import re

import frappe
from frappe import _

# A colon would make the path another kind of address. "..", an encoded "..",
# "?" and "#" would point the link at something other than a file.
FILE_PATH = re.compile(
	r"""(id_documents|/files|/private/files)(/(?!\.\.?(/|$))[^/:<>"`\\?#%\x00-\x1f\x7f]+)+"""
)


def require_file_path(doc, method=None):
	"""``validate`` on Account Upgrade Request.

	Older requests can hold other values, and staff must still be able to
	approve or reject them, so only a new value is checked.
	"""
	if not doc.id_document or not doc.has_value_changed("id_document"):
		return
	if not FILE_PATH.fullmatch(doc.id_document):
		frappe.throw(_("The ID document must be an uploaded file."), frappe.ValidationError)
