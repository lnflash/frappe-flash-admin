"""Gives the same answer about every name in a data download request."""

import frappe
from frappe.website.doctype.personal_data_download_request.personal_data_download_request import (
	PersonalDataDownloadRequest,
)


class DataDownloadRequest(PersonalDataDownloadRequest):
	def insert(self, *args, **kwargs):
		# Frappe looks up the name before it checks permission, so the answer
		# would show whether the name has an account. The web form saves with
		# permissions ignored, so it's left to Frappe.
		ignored = kwargs.get("ignore_permissions") or self.flags.ignore_permissions
		if not (ignored or frappe.flags.in_web_form):
			self.check_permission("create")
		return super().insert(*args, **kwargs)
