import frappe
from frappe.model.document import Document

from admin_panel.api.auth import audit_log, require_financial


@frappe.whitelist(methods=["POST"])
@require_financial()
def submit_cashout(name):
	frappe.get_doc("Cashout", name).submit()


class Cashout(Document):
	def validate(self):
		bank_account = frappe.get_doc("Bank Account", self.bank_account)
		if bank_account.party_type != "Customer" or bank_account.party != self.customer:
			frappe.throw("Bank Account does not belong to the selected Customer.")
		# Soft-deleted accounts keep their name (it is the app's bankAccountId), so
		# a stale offer or cached client can still point at one the customer
		# removed. New cashouts to it are refused. Checked on insert only: a
		# Cashout created BEFORE the removal has already debited the customer and
		# must stay submittable.
		if self.is_new() and (bank_account.disabled or bank_account.is_company_account):
			frappe.throw("Bank Account is no longer available.")

	def after_insert(self):
		self.create_payable_journal_entry()

	def before_submit(self):
		if not self.transaction_id:
			frappe.throw("Transaction ID is required before submitting.")

	def on_submit(self):
		je = frappe.get_doc("Journal Entry", self.journal_entry)
		je.submit()
		self.db_set("status", "In Progress")
		audit_log(
			"submit_cashout", "Cashout", self.name, {"customer": self.customer, "amount": self.user_pays}
		)

	def create_payable_journal_entry(self):
		company = frappe.defaults.get_user_default("Company")
		settings = frappe.get_single("Cashout Settings")
		is_jmd = self.currency == "JMD"
		payables_account = settings.payables_account_jmd if is_jmd else settings.payables_account_usd

		je = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Journal Entry",
				"company": company,
				"multi_currency": 1,
				"posting_date": frappe.utils.today(),
				"user_remark": f'{{"transactionId": "{self.transaction_id}", "walletId": "{self.wallet_id}"}}',
				"accounts": [
					{
						"account": settings.operating_account,
						"account_currency": "USD",
						"debit_in_account_currency": self.user_pays,
						"debit": self.user_pays,
						"exchange_rate": 1,
					},
					{
						"account": payables_account,
						"account_currency": self.currency,
						"credit_in_account_currency": self.user_receives,
						"credit": self.user_receives / self.exchange_rate if is_jmd else self.user_receives,
						"exchange_rate": 1 / self.exchange_rate if is_jmd else 1,
					},
				],
			}
		)

		# A fully fee-discounted cashout (Fee Discount whitelist at 100%, or a
		# discounted fee that rounds to $0.00) arrives with flash_fee = 0. ERPNext
		# rejects any Journal Entry row whose debit and credit are both zero, which
		# failed the whole Cashout insert — so only book the fee row when there is
		# a fee. The entry still balances: with no fee, user_pays == user_receives.
		if self.flash_fee:
			je.append(
				"accounts",
				{
					"account": settings.service_fees_account,
					"account_currency": "USD",
					"credit_in_account_currency": self.flash_fee,
					"credit": self.flash_fee,
					"exchange_rate": 1,
				},
			)

		# No ignore_permissions: enforce Journal Entry perms. Cashout creation is
		# restricted to Accounts Manager (see cashout.json), which holds Journal
		# Entry permission in standard ERPNext, so this insert succeeds for them.
		je.insert()
		self.db_set("journal_entry", je.name, update_modified=False)

	@frappe.whitelist(methods=["POST"])
	@require_financial()
	def create_payment_journal_entry(self, reference_no=None, reference_date=None):
		if self.payment_journal_entry:
			frappe.throw("Payment Journal Entry already exists.")

		if self.status != "In Progress":
			frappe.throw("Cashout must be In Progress before marking as Completed.")

		company = frappe.defaults.get_user_default("Company")
		settings = frappe.get_single("Cashout Settings")
		is_jmd = self.currency == "JMD"
		payables_account = settings.payables_account_jmd if is_jmd else settings.payables_account_usd

		frappe.logger().info(
			f"Cashout {self.name} payment JE accounts — "
			f"payables: {payables_account}, "
			f"company_bank: resolved from Bank Account (currency: {self.currency})"
		)

		bank_accounts = frappe.get_all(
			"Bank Account", filters={"company": company, "is_company_account": 1}, fields=["account"]
		)
		company_bank_account = next(
			(
				ba.account
				for ba in bank_accounts
				if frappe.get_value("Account", ba.account, "account_currency") == self.currency
			),
			None,
		)
		if not company_bank_account:
			frappe.throw(f"No company Bank Account found for currency {self.currency}.")

		payment_reference_no = reference_no or self.transaction_id or self.name
		if isinstance(payment_reference_no, str):
			payment_reference_no = payment_reference_no.strip()
		payment_reference_date = reference_date or frappe.utils.today()

		payout_entry = {
			"account_currency": self.currency,
			"debit_in_account_currency": self.user_receives,
			"credit_in_account_currency": 0,
			"debit": self.user_receives / self.exchange_rate if is_jmd else self.user_receives,
			"exchange_rate": 1 / self.exchange_rate if is_jmd else 1,
		}

		je = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Bank Entry",
				"company": company,
				"multi_currency": 1,
				"posting_date": frappe.utils.today(),
				"cheque_no": payment_reference_no,
				"cheque_date": payment_reference_date,
				"user_remark": f'{{"transactionId": "{self.transaction_id}", "walletId": "{self.wallet_id}"}}',
				"accounts": [
					{
						**payout_entry,
						"account": payables_account,
					},
					{
						**payout_entry,
						"account": company_bank_account,
						"debit_in_account_currency": 0,
						"debit": 0,
						"credit_in_account_currency": self.user_receives,
						"credit": self.user_receives / self.exchange_rate if is_jmd else self.user_receives,
					},
				],
			}
		)

		je.insert()
		je.submit()

		self.db_set("payment_journal_entry", je.name)
		self.db_set("status", "Completed")
		audit_log(
			"complete_cashout", "Cashout", self.name, {"payment_je": je.name, "amount": self.user_receives}
		)
