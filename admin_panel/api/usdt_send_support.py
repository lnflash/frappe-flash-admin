"""Financial staff can reconcile an existing USDT receipt using signed settlement evidence."""

import frappe

from .auth import require_financial, require_financial_read
from .graphql_client import GraphQLClient

FIELDS = "receiptId status amount fee total openedAt message"


@frappe.whitelist()
@require_financial_read()
def checking(receipt_id=None, after=None):
	return GraphQLClient().execute_and_extract(
		"query($id: ID, $after: ID) { usdtSupportChecking(receiptId: $id, after: $after) { "
		+ FIELDS
		+ " } }",
		{"id": receipt_id or None, "after": after or None},
		"usdtSupportChecking",
		result_type=list,
	)


@frappe.whitelist(methods=["POST"])
@require_financial()
def verify(receipt_id, delivery=None):
	"""The upstream verifier authenticates the original delivery and checks both ledgers and finality."""
	archive = None
	if delivery is not None and delivery != "":
		archive = frappe.parse_json(delivery)
		fields = {"webhookId", "timestamp", "signature", "body"}
		if (
			not isinstance(archive, dict)
			or set(archive) != fields
			or not all(isinstance(value, str) and value for value in archive.values())
		):
			frappe.throw(frappe._("Supply all four fields from the original signed delivery."))
	return GraphQLClient().execute_and_extract(
		"mutation($id: ID!, $delivery: SignedUsdtDeliveryInput) { "
		"usdtSupportResolve(receiptId: $id, delivery: $delivery) { " + FIELDS + " } }",
		{"id": receipt_id, "delivery": archive},
		"usdtSupportResolve",
		result_type=dict,
	)
