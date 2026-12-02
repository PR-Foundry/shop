"""The checkout-test helper is independent of the site's delivery, and restores what it touched.

framework#396: Shop's checkout tests failed with "Choose a delivery option." once the dev site
sold as a company za_courier_guy serves, with no flat rate; a test that set the gateway account
once leaked it into the site, because a gateway checkout commits (PayFast's checkout request).
``own_delivery`` is what every checkout test now starts with, so it is tested here: against a
"site" with a flat rate and a serving provider, and through a real commit.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from shop.storefront import cart as cart_module
from shop.tests.own_delivery import delete_own_ledger_rows, own_delivery

SAVEPOINT = "shop_own_delivery_test"


def serving_quotes(**kwargs):
	return []


serving_quotes.serves = lambda company: True


class _Case:
	"""Collects cleanups so the test can run them and look at what they restored."""

	def __init__(self):
		self.cleanups = []

	def addCleanup(self, function, *args, **kwargs):
		self.cleanups.append((function, args, kwargs))

	def run_cleanups(self):
		while self.cleanups:
			function, args, kwargs = self.cleanups.pop()
			function(*args, **kwargs)


class TestOwnDelivery(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.clear_document_cache, "Shop Settings", "Shop Settings")
		self.addCleanup(frappe.local.request_cache.clear)

	def test_a_site_with_a_flat_rate_and_a_serving_provider_does_not_reach_the_test(self):
		"""Mutations: no providers patch (the site's courier is asked); flat rate not reset
		(the site's rate is charged)."""
		frappe.db.savepoint(SAVEPOINT)
		self.addCleanup(frappe.db.rollback, save_point=SAVEPOINT)
		account = frappe.db.get_value("Account", {"is_group": 0, "root_type": "Income"}, "name")
		site = {"flat_shipping_rate": 77, "shipping_account": account, "free_shipping_above": 0}
		frappe.db.set_single_value("Shop Settings", dict(site))  # it adds "modified" to the dict
		frappe.clear_document_cache("Shop Settings", "Shop Settings")
		real = frappe.get_hooks

		def get_hooks(hook=None, *args, **kwargs):
			if hook == cart_module.SHIPPING_QUOTES_HOOK:
				return ["shop.tests.test_own_delivery.serving_quotes"]
			return real(hook, *args, **kwargs)

		with patch("frappe.get_hooks", side_effect=get_hooks):
			frappe.local.request_cache.clear()
			self.assertTrue(cart_module.has_shipping_providers(), "the site's provider serves")

			case = _Case()
			own_delivery(case)
			self.assertFalse(cart_module.has_shipping_providers())
			self.assertEqual(cart_module.shipping_charge(100), 0)
			self.assertFalse(frappe.db.get_single_value("Shop Settings", "flat_shipping_rate"))
			self.assertFalse(frappe.db.get_single_value("Shop Settings", "shipping_account"))
			self.assertFalse(cart_module.shipping_decided_at_checkout())
			case.run_cleanups()

		for field, value in site.items():
			# An unset Link reads back as "", a zero as 0: compare the values, not their empties.
			self.assertEqual(frappe.db.get_single_value("Shop Settings", field) or None, value or None, field)

	def test_settings_a_committing_test_changed_are_restored_and_committed(self):
		"""A gateway checkout commits mid-test (PayFast's checkout request), which is how the
		gateway account once leaked into dev. Here a real commit happens after the test
		changed Shop Settings; the helper must write the snapshot back and commit it, or
		the class's final rollback keeps the leaked values. Mutations: no restore; restore
		without committing it."""
		fields = ("payment_gateway_account", "flat_shipping_rate")
		before = {field: frappe.db.get_single_value("Shop Settings", field) for field in fields}

		def put_back():
			# Safety net for a failing run (or a mutation): dev is never left changed.
			if any(frappe.db.get_single_value("Shop Settings", f) != v for f, v in before.items()):
				frappe.db.set_single_value("Shop Settings", dict(before))
				frappe.db.commit()

		self.addCleanup(put_back)
		case = _Case()
		own_delivery(case)
		other_gateway = frappe.db.get_value(
			"Payment Gateway Account", {"name": ["!=", before["payment_gateway_account"] or ""]}, "name"
		)
		frappe.db.set_single_value(
			"Shop Settings", {"payment_gateway_account": other_gateway, "flat_shipping_rate": 55}
		)
		frappe.db.commit()  # what the code under test does
		case.run_cleanups()
		frappe.db.rollback()  # what the class's final rollback does: a restore left uncommitted is lost

		for field, value in before.items():
			self.assertEqual(frappe.db.get_single_value("Shop Settings", field) or None, value or None, field)

	def test_a_recycled_voucher_names_older_ledger_rows_survive_the_cleanup(self):
		"""framework#396: a test once deleted ledger rows by voucher_no alone, and with a
		recycled Payment Entry name that wiped 1,752 GL and 864 Payment Ledger rows of older,
		deleted vouchers. The cleanup removes only rows of the test's own voucher: same type,
		same name, created no earlier than the voucher. Mutations: drop the creation bound;
		drop the voucher type; accept a missing creation. Nothing here commits."""
		frappe.db.savepoint(SAVEPOINT)
		self.addCleanup(frappe.db.rollback, save_point=SAVEPOINT)
		recycled = f"SHOP-396-RECYCLED-{frappe.generate_hash(length=6)}"
		account = frappe.db.get_value("Account", {"is_group": 0}, ["name", "company"], as_dict=True)
		now = frappe.utils.now_datetime()
		created = frappe.utils.add_to_date(now, minutes=-1)  # when "the test" made its voucher

		def ledger_row(doctype, voucher_type, when, **fields):
			doc = frappe.get_doc(
				{
					"doctype": doctype,
					"name": frappe.generate_hash(length=10),
					"voucher_type": voucher_type,
					"voucher_no": recycled,
					"company": account.company,
					"posting_date": frappe.utils.today(),
					"is_cancelled": 1,
					**fields,
				}
			)
			doc.db_insert()
			frappe.db.set_value(doctype, doc.name, "creation", when, update_modified=False)
			return doc.name

		older_gl = ledger_row(
			"GL Entry", "Payment Entry", frappe.utils.add_days(now, -5), account=account.name
		)
		own_gl = ledger_row("GL Entry", "Payment Entry", now, account=account.name)
		other_type_gl = ledger_row("GL Entry", "Journal Entry", now, account=account.name)
		older_sle = ledger_row("Stock Ledger Entry", "Payment Entry", frappe.utils.add_days(now, -5))
		own_sle = ledger_row("Stock Ledger Entry", "Payment Entry", now)

		delete_own_ledger_rows("Payment Entry", recycled, created)

		self.assertTrue(
			frappe.db.exists("GL Entry", older_gl), "an older voucher's row under the recycled name"
		)
		self.assertTrue(frappe.db.exists("Stock Ledger Entry", older_sle))
		self.assertTrue(
			frappe.db.exists("GL Entry", other_type_gl), "another voucher type with the same name"
		)
		self.assertFalse(frappe.db.exists("GL Entry", own_gl), "the test's own row is removed")
		self.assertFalse(frappe.db.exists("Stock Ledger Entry", own_sle))
		for missing in (
			(None, recycled, created),
			("Payment Entry", None, created),
			("Payment Entry", recycled, None),
		):
			with self.assertRaises(ValueError):
				delete_own_ledger_rows(*missing)
