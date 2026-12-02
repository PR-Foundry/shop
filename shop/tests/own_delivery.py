"""Give a checkout test its own delivery setup and its own Shop Settings (framework#396).

A test that places an order must not depend on how the site delivers. With a shipping-quote
provider that serves the Shop company (za_courier_guy on a South African site) and no flat
rate, Shop requires a delivery choice, so a test written for upstream Shop fails with
"Choose a delivery option." With a flat rate set on the site, totals move. Either way the
result depended on the site.

``own_delivery(case)`` makes the test independent of both:

- no shipping-quote provider serves the Shop company for the test (upstream Shop);
- the flat rate is the one the test asks for (none by default: free delivery);
- its writes roll back to a savepoint, which covers every test whose code does not
  commit (in a test, neither Shop's checkout nor Payment Request settlement commits:
  ``make_payment_request`` skips its commit under ``frappe.in_test``, and the cart's
  coupon cleanup commits only on a GET request);
- every Shop Settings field these tests touch is snapshotted and restored (STANDARD 5.5).
  A ``set_single_value`` on Shop Settings once leaked into the dev site; the restore is the
  second line of defence after the rollback.

``frappe.db.commit`` is deliberately NOT patched (STANDARD: no DB mocking). Patching it
would also stop ``frappe.db.after_commit`` work (enqueue_after_commit, after-commit sends)
from ever running, so a money-path test could pass with its post-commit path broken. A test
whose code under test does commit removes what it created in its own tearDown.

Call it first in ``setUp``, before any write (``frappe.db.delete("Shop Cart")`` included).
"""

from unittest.mock import patch

import frappe

SAVEPOINT = "shop_own_delivery"

# Every Shop Settings field a Shop test writes, directly or through demo.setup().
SHOP_SETTINGS_FIELDS = (
	"company",
	"currency",
	"price_list",
	"default_warehouse",
	"payment_gateway_account",
	"flat_shipping_rate",
	"shipping_account",
	"free_shipping_above",
	"enable_cod",
	"allow_out_of_stock",
	"tax_template",
	"prices_include_tax",
	"auto_send_to_fulfillment",
	"fulfillment_provider",
)


def isolate_shop_settings(case, fields=SHOP_SETTINGS_FIELDS) -> dict:
	"""Snapshot the fields now and restore them when the test ends (after its rollback)."""
	snapshot = {field: frappe.db.get_single_value("Shop Settings", field) for field in fields}
	case.addCleanup(_restore_shop_settings, snapshot)
	return snapshot


def _restore_shop_settings(snapshot: dict) -> None:
	changed = {
		field: value
		for field, value in snapshot.items()
		if frappe.db.get_single_value("Shop Settings", field) != value
	}
	if changed:
		frappe.db.set_single_value("Shop Settings", changed)
	frappe.clear_document_cache("Shop Settings", "Shop Settings")


def _end_test_transaction(snapshot: dict) -> None:
	"""Roll the test back; if the code under test committed, restore what it leaked.

	A commit releases the savepoint. Then everything written after that commit is rolled
	back, the Shop Settings snapshot is written back and committed (otherwise the class's
	final rollback would undo the restore and keep the leaked values), and the test's own
	``remove_committed_orders`` cleanup has already removed the committed documents.
	"""
	try:
		frappe.db.rollback(save_point=SAVEPOINT)
		committed = False
	except Exception:  # SAVEPOINT does not exist: something committed during the test
		frappe.db.rollback()
		committed = True
	_restore_shop_settings(snapshot)
	if committed:
		frappe.db.commit()


def remove_committed_orders(orders: list[str], created_since) -> None:
	"""Remove what a committing checkout test created (STANDARD 5.5), and commit that.

	For each Sales Order: its Payment Entries (cancelled, then their own ledger rows through
	``delete_own_ledger_rows``), its Payment Requests (cancelled) and their Integration
	Requests, its Shop Carts and queued emails, then the order itself (cancelled). Then the
	Addresses, Contacts and Customers of those orders created since ``created_since``. Only
	records the test produced are touched.
	"""
	parties = set()
	for order in orders:
		if not order or not frappe.db.exists("Sales Order", order):
			continue
		parties.add(frappe.db.get_value("Sales Order", order, "customer"))
		entries = frappe.get_all(
			"Payment Entry Reference", filters={"reference_name": order}, pluck="parent", distinct=True
		)
		for entry in entries:
			created = frappe.db.get_value("Payment Entry", entry, "creation")
			_cancel_and_delete("Payment Entry", entry)
			delete_own_ledger_rows("Payment Entry", entry, created)
		for request in frappe.get_all("Payment Request", filters={"reference_name": order}, pluck="name"):
			for log in frappe.get_all(
				"Integration Request", filters={"reference_docname": request}, pluck="name"
			):
				frappe.delete_doc("Integration Request", log, force=True, ignore_permissions=True)
			_cancel_and_delete("Payment Request", request)
		for cart in frappe.get_all("Shop Cart", filters={"sales_order": order}, pluck="name"):
			frappe.delete_doc("Shop Cart", cart, force=True, ignore_permissions=True)
		for mail in frappe.get_all("Email Queue", filters={"reference_name": order}, pluck="name"):
			frappe.delete_doc("Email Queue", mail, force=True, ignore_permissions=True)
		_cancel_and_delete("Sales Order", order)
	for party in parties:
		# Only what this test created: a returning test customer keeps its older records.
		for doctype in ("Address", "Contact"):
			for name in frappe.get_all(
				"Dynamic Link",
				filters={"parenttype": doctype, "link_doctype": "Customer", "link_name": party},
				pluck="parent",
			):
				if frappe.db.get_value(doctype, name, "creation") >= created_since:
					frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
		if frappe.db.get_value("Customer", party, "creation") >= created_since:
			frappe.delete_doc("Customer", party, force=True, ignore_permissions=True)
	frappe.db.commit()


# Ledger tables a test may clean, and only for a voucher it created itself.
LEDGERS = (
	"GL Entry",
	"Payment Ledger Entry",
	"Advance Payment Ledger Entry",
	"Stock Ledger Entry",
	"Repost Item Valuation",
)


def delete_own_ledger_rows(voucher_type: str, voucher_no: str, created) -> None:
	"""Delete the ledger rows of one voucher this test created, and nothing older.

	PR-Foundry/framework#396. Test cleanup only; production code never deletes ledger rows.
	Voucher names are recycled by the naming series, and earlier deleted vouchers of the
	same name leave cancelled ledger rows behind, so a delete by ``voucher_no`` alone wipes
	every one of them. The filter is always the voucher type, the name, and a creation no
	earlier than the voucher's own (``created``, read when the test made it). A ledger
	without a ``voucher_type`` column is skipped, never deleted by name alone.
	"""
	if not (voucher_type and voucher_no and created):
		raise ValueError("delete_own_ledger_rows needs the voucher type, the name and its creation")
	for ledger in LEDGERS:
		if not frappe.db.exists("DocType", ledger) or not frappe.get_meta(ledger).has_field("voucher_type"):
			continue
		frappe.db.delete(
			ledger, {"voucher_type": voucher_type, "voucher_no": voucher_no, "creation": [">=", created]}
		)


def _cancel_and_delete(doctype: str, name: str) -> None:
	doc = frappe.get_doc(doctype, name)
	if doc.docstatus == 1:
		doc.flags.ignore_permissions = True
		doc.cancel()
	frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)


def own_delivery(
	case, flat_rate: float = 0, shipping_account: str | None = None, free_above: float = 0
) -> None:
	"""This test's delivery: no provider, and the flat rate given (none by default)."""
	snapshot = {field: frappe.db.get_single_value("Shop Settings", field) for field in SHOP_SETTINGS_FIELDS}
	frappe.db.savepoint(SAVEPOINT)
	# Runs after the test's own cleanups (last in, first out), remove_committed_orders included.
	case.addCleanup(_end_test_transaction, snapshot)

	providers = patch("shop.storefront.cart.serving_providers", return_value=[])
	providers.start()
	case.addCleanup(providers.stop)

	frappe.db.set_single_value(
		"Shop Settings",
		{
			"flat_shipping_rate": flat_rate,
			"shipping_account": shipping_account,
			"free_shipping_above": free_above,
		},
	)
	frappe.clear_document_cache("Shop Settings", "Shop Settings")
