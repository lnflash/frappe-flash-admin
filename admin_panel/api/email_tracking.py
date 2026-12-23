"""Keeps SendGrid from rewriting the links in ERP emails.

SendGrid's click tracking is an account-wide setting, shared with Flash's other
emails. It replaces every link with a plain http address on a tracking domain,
so a password reset key would pass through it unencrypted. The ``X-SMTPAPI``
header turns tracking off for one message and leaves the account alone.

SendGrid removes the header before delivery. Other mail servers ignore it.
"""

import json

# The spaces json.dumps leaves in give the mail library places to fold the line.
NO_TRACKING = json.dumps(
	{
		"filters": {
			"clicktrack": {"settings": {"enable": 0}},
			"opentrack": {"settings": {"enable": 0}},
		}
	}
)


def turn_off_tracking(email) -> None:
	"""``make_email_body_message`` hook: runs on every email the ERP builds."""
	email.set_header("X-SMTPAPI", NO_TRACKING)
