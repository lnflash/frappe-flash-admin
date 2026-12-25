"""Keeps the sign-in log to plain text."""

import re

import frappe

# What a user name or email address is made of. Anything else is dropped.
NOT_PLAIN = re.compile(r"[^\w.@+\- ]")
LONGEST = 140


def plain_names(doc, method=None):
	"""``validate`` on Activity Log.

	A failed sign-in is logged under the name as it was typed, and lists show
	that name as it is stored. Rows of real users are left as they are.
	"""
	typed = doc.get("user")
	if not typed or frappe.db.exists("User", typed):
		return
	for field in ("user", "full_name"):
		value = doc.get(field)
		if value and (NOT_PLAIN.search(value) or len(value) > LONGEST):
			doc.set(field, NOT_PLAIN.sub("", value)[:LONGEST].strip() or "invalid name")
