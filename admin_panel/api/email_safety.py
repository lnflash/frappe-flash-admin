"""Keeps the emails the ERP builds from loading anything they name.

Frappe styles each email with premailer, which by default also loads the
stylesheets an email links to. Emails can repeat text that a visitor typed, so
only the ERP's own stylesheets should count.

``install`` replaces two functions in Frappe's email builder:

- styling uses the ERP's own stylesheets and loads nothing that the email names;
- text in an email can't place a private file in it.

It runs from the ``before_request`` and ``before_job`` hooks, because Frappe has
no hook for either function. It only does work once per process.
"""

import functools
import os
import re

import cssutils
import frappe
from frappe import _
from frappe.email import email_body
from frappe.utils import escape_html
from premailer import Premailer

# What an address needs, and nothing that could carry HTML.
BARE_ADDRESS = re.compile(r"[A-Za-z0-9.!#$%'*+/=?^_~-]+@[A-Za-z0-9.-]+")


def _load_nothing(url):
	return None


@functools.lru_cache(maxsize=64)
def _parse_css(css, validate):
	# The parser follows @import by itself unless it is given a fetcher.
	return cssutils.CSSParser(fetcher=_load_nothing).parseString(css, validate=validate)


class OfflinePremailer(Premailer):
	"""Premailer that never opens an address or a file."""

	def _load_external(self, url):
		return ""

	def _parse_css_string(self, css_body, validate=True):
		return _parse_css(css_body, validate)


def _own_stylesheets():
	"""The ``email_css`` files, found the way Frappe finds them."""
	from frappe.utils.jinja_globals import bundled_asset

	sheets = []
	for path in frappe.get_hooks("email_css"):
		path = os.path.abspath(bundled_asset(path).lstrip("/"))
		if os.path.exists(path):
			with open(path, encoding="utf-8") as sheet:
				sheets.append(sheet.read())
	return sheets


def inline_style_in_html(html):
	"""Replaces ``frappe.email.email_body.inline_style_in_html``."""
	return OfflinePremailer(html=html, css_text=_own_stylesheets(), strip_important=False).transform()


def _without_private_files(read_file):
	@functools.wraps(read_file)
	def get_filecontent_from_path(path):
		# For every user: staff replies and background jobs repeat visitors' text.
		# Frappe allows assets/, files/ and private/files/, after one leading slash.
		if (path or "").lstrip("/").startswith("private/"):
			return None
		return read_file(path)

	return get_filecontent_from_path


def install():
	"""``before_request`` and ``before_job`` hook."""
	if email_body.inline_style_in_html is inline_style_in_html:
		return
	email_body.get_filecontent_from_path = _without_private_files(email_body.get_filecontent_from_path)
	email_body.inline_style_in_html = inline_style_in_html


def require_bare_address(doc, method=None):
	"""``validate`` on Personal Data Deletion Request.

	Frappe also accepts ``Any text <name@example.com>`` here, and puts the whole
	value into the emails about the request. Confirming a request saves it, so
	``validate`` also covers requests made before this check.
	"""
	doc.email = (doc.email or "").strip()
	if not BARE_ADDRESS.fullmatch(doc.email):
		frappe.throw(_("Please enter a valid email address."), frappe.InvalidEmailAddressError)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def send_contact_message(sender: str, message: str, subject: str = "Website Query"):
	"""Replaces the contact form's method, which escapes the message but not the subject."""
	from frappe.www.contact import send_message

	return send_message(sender=sender, message=message, subject=escape_html(subject))


@frappe.whitelist(methods=["POST"])
def subscribe(email: str, email_group: str | None = None):
	"""Replaces the newsletter sign-up, which emails any address a visitor types."""
	frappe.throw(_("Newsletter sign-up is closed."), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def confirm_subscription(email: str | None = None, email_group: str | None = None):
	"""Replaces the link in newsletter confirmation emails, which never expires."""
	frappe.throw(_("Newsletter sign-up is closed."), frappe.PermissionError)
