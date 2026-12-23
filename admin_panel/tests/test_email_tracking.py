"""Every ERP email must tell SendGrid not to rewrite its links."""

import importlib.util
import json
from email import policy
from email.mime.multipart import MIMEMultipart
from email.parser import Parser
from pathlib import Path

APP = Path(__file__).resolve().parents[1]


def load():
	spec = importlib.util.spec_from_file_location(
		"email_tracking_under_test", APP / "api" / "email_tracking.py"
	)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


class Email:
	"""The part of frappe.email.email_body.EMail the hook uses."""

	def __init__(self):
		self.msg_root = MIMEMultipart("mixed", policy=policy.SMTP)

	def set_header(self, key, value):
		del self.msg_root[key]
		self.msg_root[key] = value


def test_header_survives_the_trip_through_the_queue():
	mail = Email()
	load().turn_off_tracking(mail)

	# Frappe stores the message as text, then parses it again to send it.
	stored = mail.msg_root.as_string(policy=policy.SMTP)
	sent = Parser(policy=policy.SMTP.clone(refold_source="none")).parsestr(stored)

	assert "=?utf-8?" not in stored
	filters = json.loads(sent["X-SMTPAPI"])["filters"]
	assert filters["clicktrack"] == {"settings": {"enable": 0}}
	assert filters["opentrack"] == {"settings": {"enable": 0}}


def test_building_twice_leaves_one_header():
	mail = Email()
	module = load()
	module.turn_off_tracking(mail)
	module.turn_off_tracking(mail)
	assert len(mail.msg_root.get_all("X-SMTPAPI")) == 1


def test_hook_is_registered():
	hooks = {}
	exec((APP / "hooks.py").read_text(), hooks)
	assert hooks["make_email_body_message"] == "admin_panel.api.email_tracking.turn_off_tracking"
