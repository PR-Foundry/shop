from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from shop.storefront import cart, checkout
from shop.tests.demo_data import uses_demo_data
from shop.tests.own_delivery import own_delivery, remove_committed_orders

BUYER = {"email": "payer@example.com", "full_name": "Pay Er", "phone": "9999900000"}
ADDRESS = {"address_line1": "9 Gateway Rd", "city": "Bengaluru", "country": "India", "pincode": "560002"}


def _gateway_account_for(company):
	"""A Payment Gateway Account whose payment account belongs to the Shop's company.

	Upstream took the first gateway account on the site. On a site with several companies
	that can be another company's account, and since Payment Request settles through
	ERPNext (PR-Foundry/framework#387) ERPNext rightly refuses to post this company's
	payment to it, so the test failed for a reason that is not about Shop.
	"""
	for row in frappe.get_all("Payment Gateway Account", fields=["name", "payment_account"], order_by="name"):
		if frappe.db.get_value("Account", row.payment_account, "company") == company:
			return row.name
	return None


class _AfterCommitWatch:
	"""Records what is added to ``frappe.db.after_commit`` (the real queue still gets it).

	framework#396: these tests no longer patch frappe.db.commit, so after-commit work runs
	as it does in production. This tells a test what a step queued, so it can say whether
	an app queued work of its own (an email, an enqueue_after_commit job) and check it ran.
	"""

	def __init__(self, case):
		self.added = []
		manager_class = type(frappe.db.after_commit)  # CallbackManager has __slots__
		real_add = manager_class.add

		def add(manager, function):
			if manager is frappe.db.after_commit:  # not after_rollback or before_commit
				self.added.append(function)
			return real_add(manager, function)

		watch = patch.object(manager_class, "add", add)
		watch.start()
		case.addCleanup(watch.stop)

	def app_callbacks(self) -> list:
		"""What an app queued: its own callbacks and any enqueue_after_commit job, not
		Frappe's cache and realtime flushes."""
		work = []
		for function in self.added:
			module = getattr(function, "__module__", "") or ""
			name = getattr(function, "__qualname__", "") or ""
			if module.startswith("frappe") and "enqueue" not in name:
				continue
			work.append(function)
		return work

	def app_work(self) -> list[str]:
		return [f"{f.__module__}:{getattr(f, '__qualname__', repr(f))}" for f in self.app_callbacks()]

	def still_queued(self) -> list[str]:
		pending = list(frappe.db.after_commit._functions)
		return [
			f"{f.__module__}:{getattr(f, '__qualname__', repr(f))}"
			for f in self.app_callbacks()
			if f in pending
		]


@uses_demo_data
class TestPayments(IntegrationTestCase):
	def setUp(self):
		# Delivery and Shop Settings are the test's own, not the site's (framework#396).
		own_delivery(self)
		# A gateway checkout commits mid-test (PayFast's checkout request), so this test
		# removes what it created, and never touches anyone else's cart.
		self.started = frappe.utils.now_datetime()
		self.orders = []
		self.addCleanup(remove_committed_orders, self.orders, self.started)
		frappe.db.delete("Shop Cart", {"user": frappe.session.user, "status": "Active"})
		self.after_commit = _AfterCommitWatch(self)
		if hasattr(frappe.local, "request"):
			del frappe.local.request
		self.settings = frappe.get_doc("Shop Settings")
		self.gateway_account = _gateway_account_for(self.settings.company)

	def test_gateway_order_creates_payment_request(self):
		if not self.gateway_account:
			self.skipTest("no payment gateway account configured")
		frappe.db.set_single_value("Shop Settings", "payment_gateway_account", self.gateway_account)
		frappe.get_cached_doc("Shop Settings")
		cart.add_item("SHOP-DEMO-003")
		result = checkout.place_order(customer=BUYER, address=ADDRESS, payment_method="gateway")
		self.orders.append(result["sales_order"])
		# A gateway checkout commits inside place_order (PayFast's checkout request). Work
		# queued for after that commit has run by now: on this site pos publishes a stock
		# reservation update for the submitted order. The Payment Request email is muted
		# (Shop makes it with mute_email=1), so no email job is among it.
		self.assertEqual(
			self.after_commit.still_queued(), [], "after-commit work queued at checkout did not run"
		)
		self.assertFalse(
			[w for w in self.after_commit.app_work() if "enqueue" in w],
			"checkout enqueued a job after commit",
		)
		self.assertTrue(result.get("payment_url"))
		payment_request = frappe.get_doc(
			"Payment Request", {"reference_name": result["sales_order"], "docstatus": 1}
		)
		self.assertEqual(payment_request.reference_doctype, "Sales Order")

	def test_on_payment_authorized_marks_paid_and_redirects(self):
		if not self.gateway_account:
			self.skipTest("no payment gateway account configured")
		frappe.db.set_single_value("Shop Settings", "payment_gateway_account", self.gateway_account)
		frappe.get_cached_doc("Shop Settings")
		cart.add_item("SHOP-DEMO-004")
		result = checkout.place_order(customer=BUYER, address=ADDRESS, payment_method="gateway")
		self.orders.append(result["sales_order"])
		payment_request = frappe.get_doc(
			"Payment Request", {"reference_name": result["sales_order"], "docstatus": 1}
		)
		self.after_commit.added.clear()
		redirect = payment_request.run_method("on_payment_authorized", "Completed")
		# Settlement and Shop's fulfilment hand-off queue no app work for after the commit:
		# only Frappe's own cache and realtime flushes. Commit as the ITN request would, and
		# check the queue actually ran (it is empty afterwards). remove_committed_orders
		# removes what this commit made permanent.
		self.assertEqual(self.after_commit.app_work(), [], "settlement queued app work after commit")
		self.assertTrue(self.after_commit.added, "settlement queued Frappe's after-commit flushes")
		frappe.db.commit()
		self.assertEqual(list(frappe.db.after_commit._functions), [], "after-commit work ran")
		self.assertIn(f"/order-confirmation/{result['sales_order']}", redirect)
		self.assertTrue(
			frappe.db.exists(
				"Payment Entry Reference",
				{"reference_name": result["sales_order"], "docstatus": 1},
			)
		)
