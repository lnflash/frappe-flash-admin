"""Methods of this app that change something accept only POST."""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1]

# These answer GET too, because they only read, or only note what was read.
READS = {
	"checking",
	"record_visit",
	"search_account",
	"search_account_smart",
	"search_cashout_account",
	"verify_audit_chain",
	"preview_bridge_kyc_upgrades",
}


def whitelisted():
	for path in APP.rglob("*.py"):
		if "tests" in path.parts:
			continue
		for node in ast.walk(ast.parse(path.read_text())):
			if isinstance(node, ast.FunctionDef):
				for decorator in node.decorator_list:
					source = ast.unparse(decorator)
					if source.startswith("frappe.whitelist("):
						yield node.name, source


def test_every_method_that_is_not_a_read_is_post_only():
	open_to_get = {
		name
		for name, decorator in whitelisted()
		if "methods=['POST']" not in decorator and not name.startswith("get_") and name not in READS
	}
	# Replaces Frappe's contact form method and keeps its signature.
	assert open_to_get == {"send_contact_message"}


def test_viewing_an_id_document_is_post_only():
	# It records the view, which Frappe would undo at the end of a GET.
	assert "methods=['POST']" in dict(whitelisted())["get_id_document_url"]
