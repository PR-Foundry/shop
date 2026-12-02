"""The checkout-test helper is independent of the site's delivery, and restores what it touched.

framework#396: Shop's checkout tests failed with "Choose a delivery option." once the dev site
sold as a company za_courier_guy serves, with no flat rate; a test that set the gateway account
once leaked it into the site. ``own_delivery`` is what every checkout test now starts with, so
it is tested here against a "site" that has both a flat rate and a serving provider. Nothing
here commits; the site's values are set inside this test's own savepoint.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from shop.storefront import cart as cart_module
from shop.tests.own_delivery import own_delivery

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
		commit = patch("frappe.db.commit")
		commit.start()
		self.addCleanup(commit.stop)
		frappe.db.savepoint(SAVEPOINT)
		self.addCleanup(frappe.db.rollback, save_point=SAVEPOINT)
		self.addCleanup(frappe.clear_document_cache, "Shop Settings", "Shop Settings")
		self.addCleanup(frappe.local.request_cache.clear)

	def test_a_site_with_a_flat_rate_and_a_serving_provider_does_not_reach_the_test(self):
		"""Mutations: no providers patch (the site's courier is asked); flat rate not reset
		(the site's rate is charged); no snapshot restore (the gateway account leaks)."""
		account = frappe.db.get_value("Account", {"is_group": 0, "root_type": "Income"}, "name")
		site = {
			"flat_shipping_rate": 77,
			"shipping_account": account,
			"free_shipping_above": 0,
			"payment_gateway_account": None,
		}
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
			# What test_payments does inside a test.
			gateway = frappe.db.get_value("Payment Gateway Account", {}, "name")
			frappe.db.set_single_value("Shop Settings", "payment_gateway_account", gateway)
			case.run_cleanups()

		for field, value in site.items():
			# An unset Link reads back as "", a zero as 0: compare the values, not their empties.
			self.assertEqual(frappe.db.get_single_value("Shop Settings", field) or None, value or None, field)

	def test_the_snapshot_restores_even_when_a_commit_slipped_through(self):
		"""The rollback is the first line; the restore is for a write that escaped it (the
		gateway account that once leaked into dev). Here the rollback is skipped, as if
		the write had been committed. Mutation: no restore."""
		gateway = frappe.db.get_value("Payment Gateway Account", {}, "name")
		before = frappe.db.get_single_value("Shop Settings", "payment_gateway_account") or None
		before_rate = frappe.db.get_single_value("Shop Settings", "flat_shipping_rate") or 0
		case = _Case()
		own_delivery(case)
		frappe.db.set_single_value("Shop Settings", "payment_gateway_account", gateway if gateway != before else None)
		frappe.db.set_single_value("Shop Settings", "flat_shipping_rate", 55)
		# A bound method is a new object on each access: match the rollback by name.
		case.cleanups = [entry for entry in case.cleanups if getattr(entry[0], "__name__", "") != "rollback"]
		case.run_cleanups()
		self.assertEqual(frappe.db.get_single_value("Shop Settings", "payment_gateway_account") or None, before)
		self.assertEqual(frappe.db.get_single_value("Shop Settings", "flat_shipping_rate") or 0, before_rate)

