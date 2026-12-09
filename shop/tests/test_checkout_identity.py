"""Regression tests for PR-Foundry/framework#388: checkout runs as the shopper, and
the cart shows and totals every line its Sales Order will carry.

Upstream ran the whole checkout as Administrator through ``elevated()``, which also
emptied ``session.data.user_type``: every permission check and every other app's
rule on the path (returnables' staff-only warnings) saw Administrator. And an app
that adds lines to the Sales Order (returnables' deposits) added them only there,
so the shopper paid more than the cart showed.

Self-contained: the fixtures are built here and do not rely on Shop's demo data
(``before_tests``). Each test runs inside a savepoint with ``frappe.db.commit``
suppressed, so the tearDown rollback undoes every row; Shop Settings is restored by
that rollback and its cached copy is dropped afterwards (STANDARD §5.5).

Each test names the mutation it fails against.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from shop.storefront import cart as cart_module
from shop.storefront import checkout

SAVEPOINT = "shop_388_identity"
TAG = "SHOP-388"
PRODUCT_RATE = 45
EXTRA_RATE = 7
SHIPPING = 10
# Products alone (2 x 45 = 90) stay under this; products plus extras (104) would
# not. So a cart or an order that counted the extras towards free shipping drops
# the shipping charge and the two totals part.
FREE_SHIPPING_ABOVE = 95
ADDRESS = {"address_line1": "3 Jar Lane", "city": "Wellington", "pincode": "6011"}
EXTRA_HOOK_PATH = "shop.tests.test_checkout_identity.provide_extra_lines"

_extra_item = None  # set per test; read by the provider below


def provide_extra_lines(products, company, price_list):
	"""A ``shop_cart_extra_lines`` provider: one extra line per product unit."""
	units = sum(p["qty"] for p in products if p["item_code"] != _extra_item)
	return [{"item_code": _extra_item, "qty": units, "rate": EXTRA_RATE}] if units else []


class CheckoutIdentityTestCase(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		# Cleanups run last-in first-out: rollback, un-patch commit, drop the cache.
		self.addCleanup(frappe.clear_document_cache, "Shop Settings", "Shop Settings")
		commit_patcher = patch("frappe.db.commit")
		commit_patcher.start()
		self.addCleanup(commit_patcher.stop)
		frappe.db.savepoint(SAVEPOINT)
		self.addCleanup(frappe.db.rollback, save_point=SAVEPOINT)
		self.addCleanup(frappe.set_user, "Administrator")
		if hasattr(frappe.local, "request"):
			del frappe.local.request

		self.company = frappe.db.get_single_value("Shop Settings", "company") or frappe.db.get_value(
			"Company", {}, "name"
		)
		self.currency = frappe.db.get_value("Company", self.company, "default_currency")
		self.price_list = frappe.db.get_value(
			"Price List", {"selling": 1, "currency": self.currency, "enabled": 1}, "name"
		)
		self.assertTrue(self.price_list, f"needs an enabled selling price list in {self.currency}")
		self.warehouse = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0}, "name")
		self.shipping_account = frappe.db.get_value(
			"Account", {"company": self.company, "is_group": 0, "root_type": "Income", "disabled": 0}, "name"
		)
		self.gateway_account = frappe.db.get_value(
			"Payment Gateway Account", {"currency": self.currency}, "name"
		)
		for field, value in {
			"company": self.company,
			"currency": self.currency,
			"price_list": self.price_list,
			"default_warehouse": self.warehouse,
			"enable_cod": 1,
			"allow_out_of_stock": 1,
			"tax_template": None,
			"payment_gateway_account": self.gateway_account,
			"flat_shipping_rate": SHIPPING,
			"shipping_account": self.shipping_account,
			"free_shipping_above": FREE_SHIPPING_ABOVE,
		}.items():
			frappe.db.set_single_value("Shop Settings", field, value)
		frappe.clear_document_cache("Shop Settings", "Shop Settings")

		self.product = self._item(f"{TAG} Yoghurt", PRODUCT_RATE)
		self.shop_product = self._publish(self.product)
		global _extra_item
		_extra_item = self._item(f"{TAG} Jar Deposit", EXTRA_RATE)
		self.extra_item = _extra_item

	# -- fixtures -------------------------------------------------------------

	def _item(self, code: str, rate: float) -> str:
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
				"stock_uom": frappe.db.get_value("UOM", {"name": "Nos"}) or "Unit",
				"is_stock_item": 0,
				"is_sales_item": 1,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": code,
				"price_list": self.price_list,
				"price_list_rate": rate,
			}
		).insert(ignore_permissions=True)
		return code

	def _publish(self, item_code: str) -> str:
		doc = frappe.get_doc(
			{"doctype": "Shop Product", "item": item_code, "product_name": item_code, "published": 1}
		)
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		return doc.name

	def _website_user(self) -> str:
		email = f"shop-388-{frappe.generate_hash(length=6)}@example.test"
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Shop 388",
				"user_type": "Website User",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
		return email

	def _cart_as(self, user: str, qty: float = 2):
		"""A cart filled as ``user``; Shop finds a guest's by its cookie token."""
		frappe.set_user(user)
		cart = cart_module.resolve_cart(create=True)
		cart.append("items", {"item_code": self.product, "shop_product": self.shop_product, "qty": qty})
		cart_module.save_cart(cart)
		token_patch = patch.object(cart_module, "request_token", return_value=cart.token)
		token_patch.start()
		self.addCleanup(token_patch.stop)
		return cart

	def _with_extra_hook(self):
		real = frappe.get_hooks

		def get_hooks(hook=None, *args, **kwargs):
			if hook == cart_module.EXTRA_LINES_HOOK:
				return [EXTRA_HOOK_PATH]
			return real(hook, *args, **kwargs)

		hook_patch = patch("frappe.get_hooks", side_effect=get_hooks)
		hook_patch.start()
		self.addCleanup(hook_patch.stop)

	def _record_sales_order_identity(self):
		"""Record who ERPNext's Sales Order validation runs as, during the real checkout."""
		seen = []
		cls = type(frappe.new_doc("Sales Order"))
		real_validate = cls.validate

		def validate(doc, *args, **kwargs):
			seen.append(
				{
					"user": frappe.session.user,
					"shopper": frappe.flags.get(checkout.SHOPPER_FLAG),
					"user_type": (frappe.session.data or {}).get("user_type"),
				}
			)
			return real_validate(doc, *args, **kwargs)

		validate_patch = patch.object(cls, "validate", validate)
		validate_patch.start()
		self.addCleanup(validate_patch.stop)
		return seen

	def _record_customer_identity(self):
		seen = []
		real = checkout.get_or_create_customer

		def get_or_create_customer(customer):
			seen.append(frappe.session.user)
			return real(customer)

		customer_patch = patch.object(checkout, "get_or_create_customer", get_or_create_customer)
		customer_patch.start()
		self.addCleanup(customer_patch.stop)
		return seen


class TestCheckoutIdentity(CheckoutIdentityTestCase):
	def test_a_signed_in_shopper_checks_out_as_themselves(self):
		"""Mutations: wrap place_order in elevated() again (the Customer write sees
		Administrator); drop the shop_shopper flag; drop the session.data copy
		(user_type empties, as upstream's set_user did)."""
		shopper = self._website_user()
		self._cart_as(shopper)
		frappe.local.session.data = frappe._dict(user_type="Website User")
		customer_seen = self._record_customer_identity()
		order_seen = self._record_sales_order_identity()

		result = checkout.place_order(
			customer={"email": shopper, "full_name": "Shop 388"}, address=ADDRESS, payment_method="cod"
		)

		self.assertEqual(
			customer_seen, [shopper], "the Customer, Contact and Address are written as the shopper"
		)
		self.assertTrue(order_seen, "the Sales Order was validated")
		for seen in order_seen:
			self.assertEqual(seen["user"], "Administrator")  # only this write is elevated
			self.assertEqual(seen["shopper"], shopper)
			self.assertEqual(seen["user_type"], "Website User")
		self.assertEqual(frappe.db.get_value("Sales Order", result["sales_order"], "docstatus"), 1)

	def test_the_shoppers_whole_identity_comes_back(self):
		"""Mutations: restore only user/sid/data by hand, as upstream did (user_perms
		stays Administrator's, form_dict stays emptied); leave the flag set."""
		shopper = self._website_user()
		self._cart_as(shopper)
		data = frappe._dict(user_type="Website User", csrf_token="t388")
		frappe.local.session.data = data
		frappe.local.session.sid = "sid-388"
		form_dict = frappe._dict(cmd="shop.storefront.checkout.place_order")
		frappe.local.form_dict = form_dict

		checkout.place_order(customer={"email": shopper, "full_name": "Shop 388"}, address=ADDRESS)

		self.assertEqual(frappe.session.user, shopper)
		self.assertEqual(frappe.local.session.sid, "sid-388")
		self.assertIs(frappe.local.session.data, data)
		self.assertIs(frappe.local.form_dict, form_dict)
		self.assertEqual(frappe.get_user().name, shopper)
		self.assertNotIn("System Manager", frappe.get_roles())
		self.assertIsNone(checkout.shopper(), "the flag is unset outside an elevation")

	def test_no_administrator_cache_survives_the_elevation(self):
		"""Mutation: restore session.user by hand instead of set_user, as upstream did
		(the user_perms built inside the block stay Administrator's)."""
		shopper = self._website_user()
		frappe.set_user(shopper)
		with checkout.elevated():
			# ERPNext's validation builds these caches as Administrator.
			self.assertEqual(frappe.get_user().name, "Administrator")
		self.assertEqual(frappe.get_user().name, shopper)
		self.assertNotIn("System Manager", frappe.get_user().get_roles())

	def test_a_failed_switch_still_restores_the_shopper(self):
		"""Mutation: set the flag and switch to Administrator before the try (a failure
		in the switch leaves the flag set for the rest of the request)."""
		shopper = self._website_user()
		frappe.set_user(shopper)
		real_set_user = frappe.set_user

		def set_user(user):
			if user == "Administrator":
				raise RuntimeError("switch failed")
			return real_set_user(user)

		with patch.object(frappe, "set_user", side_effect=set_user):
			with self.assertRaises(RuntimeError):
				with checkout.elevated():
					pass

		self.assertIsNone(checkout.shopper())
		self.assertEqual(frappe.session.user, shopper)

	def test_a_nested_elevation_keeps_the_real_person(self):
		"""Mutation: set the flag from the session user every time (an inner
		elevation names "Administrator"), or clear it on the inner exit."""
		shopper = self._website_user()
		frappe.set_user(shopper)
		with checkout.elevated():
			with checkout.elevated():
				self.assertEqual(checkout.shopper(), shopper)
			self.assertEqual(checkout.shopper(), shopper)
			self.assertEqual(frappe.session.user, "Administrator")
		self.assertIsNone(checkout.shopper())
		self.assertEqual(frappe.session.user, shopper)

	def test_a_guest_still_checks_out(self):
		"""Mutation: elevate nothing (ERPNext refuses the Sales Order: no Account
		permission), or name the session user instead of "Guest" in the flag."""
		self._cart_as("Guest")
		order_seen = self._record_sales_order_identity()
		email = f"guest-388-{frappe.generate_hash(length=6)}@example.test"

		result = checkout.place_order(customer={"email": email, "full_name": "Guest 388"}, address=ADDRESS)

		self.assertEqual(frappe.session.user, "Guest")
		self.assertEqual(frappe.db.get_value("Sales Order", result["sales_order"], "docstatus"), 1)
		self.assertTrue(order_seen)
		for seen in order_seen:
			self.assertEqual(seen["shopper"], "Guest")
		self.assertEqual(
			frappe.db.get_value("Shop Cart", {"sales_order": result["sales_order"]}, "status"), "Converted"
		)


class TestCartExtraLines(CheckoutIdentityTestCase):
	def setUp(self):
		super().setUp()
		self._with_extra_hook()

	def test_the_cart_shows_and_totals_the_extra_lines(self):
		"""Mutations: leave extra_total out of total; count the extras towards free
		shipping. (The coupon is covered by test_the_cart_leaves_extra_lines_out_of_the_coupon.)"""
		cart = self._cart_as(self._website_user())

		payload = cart_module.cart_payload(cart)

		self.assertEqual(
			[(row["item_code"], row["qty"], row["rate"]) for row in payload["extra_lines"]],
			[(self.extra_item, 2, EXTRA_RATE)],
		)
		self.assertEqual(payload["subtotal"], 2 * PRODUCT_RATE)
		self.assertEqual(payload["extra_total"], 2 * EXTRA_RATE)
		self.assertEqual(payload["shipping"], SHIPPING)
		self.assertEqual(payload["total"], 2 * PRODUCT_RATE + 2 * EXTRA_RATE + SHIPPING)

	def test_the_order_and_payment_request_equal_the_cart(self):
		"""Mutations: do not append the extra lines to the Sales Order; apply shipping
		after appending them (the order's free-shipping test then counts the extras)."""
		if not self.gateway_account:
			self.skipTest(f"no Payment Gateway Account in {self.currency}")
		shopper = self._website_user()
		cart = self._cart_as(shopper)
		cart_total = cart_module.cart_payload(cart)["total"]

		with patch(
			"shop.overrides.payment_request.ShopPaymentRequest.get_payment_url", return_value="/pay/388"
		):
			result = checkout.place_order(
				customer={"email": shopper, "full_name": "Shop 388"},
				address=ADDRESS,
				payment_method="gateway",
			)

		order = frappe.get_doc("Sales Order", result["sales_order"])
		self.assertEqual(
			[(row.item_code, row.qty, row.rate) for row in order.items if row.item_code == self.extra_item],
			[(self.extra_item, 2, EXTRA_RATE)],
		)
		self.assertEqual(order.grand_total, cart_total)
		request_total = frappe.db.get_value(
			"Payment Request", {"reference_name": order.name, "docstatus": 1}, "grand_total"
		)
		self.assertEqual(request_total, cart_total)
		self.assertEqual(result["payment_url"], "/pay/388")

	def _refusal_logs(self):
		return frappe.get_all(
			"Error Log",
			filters={"method": cart_module.EXTRA_LINE_REFUSED, "creation": (">=", self.started)},
			pluck="name",
		)

	def _drop_refusal_logs(self):
		# Error Log is in frappe's SQLite log database: the rollback never reaches it.
		for name in self._refusal_logs():
			frappe.delete_doc("Error Log", name, force=True, ignore_permissions=True)

	def test_the_cart_leaves_extra_lines_out_of_the_coupon(self):
		"""Mutations: compute the coupon on subtotal + extra_total; take a coupon share
		off the extra lines in the cart. The order side is in returnables'
		test_shop_checkout (test_a_coupon_leaves_the_deposit_whole): it needs a registered
		exempt item (framework#394)."""
		from shop.api import discounts

		discounts.save_coupon(
			{"coupon_code": "SHOP388TEN", "discount_type": "Percentage", "value": 10, "enabled": True}
		)
		cart = self._cart_as(self._website_user())
		cart.coupon_code = frappe.db.get_value("Coupon Code", {"coupon_code": "SHOP388TEN"})
		cart.save(ignore_permissions=True)

		payload = cart_module.cart_payload(cart)

		self.assertEqual(payload["discount"], 0.10 * 2 * PRODUCT_RATE)  # 9.00, not 10.40
		self.assertEqual(payload["extra_total"], 2 * EXTRA_RATE)
		# 90 + 14 - 9 + 10 shipping (81 after the coupon is under the threshold)
		self.assertEqual(payload["total"], 2 * PRODUCT_RATE + 2 * EXTRA_RATE - 9 + SHIPPING)

	def test_a_coupon_erpnext_cannot_keep_off_the_deposits_is_refused_plainly(self):
		"""Mutation: let ERPNext's refusal through (staff copy about "deposit lines" and
		"tax", and nothing tells the shopper to remove the coupon)."""
		from erpnext.accounts.discount_exempt_rows import DiscountNotMovableError

		from shop.api import discounts

		discounts.save_coupon(
			{"coupon_code": "SHOP394TEN", "discount_type": "Percentage", "value": 10, "enabled": True}
		)
		shopper = self._website_user()
		cart = self._cart_as(shopper)
		cart.coupon_code = frappe.db.get_value("Coupon Code", {"coupon_code": "SHOP394TEN"})
		cart.save(ignore_permissions=True)
		order_class = type(frappe.new_doc("Sales Order"))

		def refuse(*args, **kwargs):
			frappe.throw("no product on this document has the same tax", exc=DiscountNotMovableError)

		with patch.object(order_class, "insert", side_effect=refuse):
			with self.assertRaises(frappe.ValidationError) as refused:
				checkout.place_order(customer={"email": shopper, "full_name": "Shop 388"}, address=ADDRESS)

		self.assertEqual(str(refused.exception), checkout.COUPON_WITH_DEPOSITS_REFUSAL)
		self.assertFalse(
			[m for m in frappe.local.message_log if "same tax" in str(m)], "ERPNext's staff copy is dropped"
		)

	def test_a_provider_that_raises_refuses_the_cart_plainly(self):
		"""Mutations: let the provider's exception through unlogged (the operator cannot
		find the product); name the hook to the shopper; drop the traceback."""
		self.started = frappe.utils.now()
		self.addCleanup(self._drop_refusal_logs)
		cart = self._cart_as(self._website_user())

		with patch(f"{__name__}.provide_extra_lines", side_effect=KeyError("boom")):
			with self.assertRaises(frappe.ValidationError) as refused:
				cart_module.extra_lines(cart)

		self.assertNotIn(EXTRA_HOOK_PATH, str(refused.exception))
		logs = self._refusal_logs()
		self.assertEqual(len(logs), 1)
		error = frappe.get_doc("Error Log", logs[0]).error
		self.assertIn(self.product, error)
		self.assertIn("KeyError", error, "the provider's traceback is kept")

	def test_a_malformed_extra_line_is_refused(self):
		"""Mutation: accept the line unchecked (a missing rate books a 0.00 line and
		undercharges; a zero quantity books nothing)."""
		self.started = frappe.utils.now()
		self.addCleanup(self._drop_refusal_logs)
		cart = self._cart_as(self._website_user())
		for bad in (
			{"item_code": self.extra_item, "qty": 1},
			{"item_code": self.extra_item, "qty": 0, "rate": EXTRA_RATE},
			{"qty": 1, "rate": EXTRA_RATE},
			"not a line",
		):
			with patch(f"{__name__}.provide_extra_lines", return_value=[bad]), self.subTest(bad=bad):
				with self.assertRaises(frappe.ValidationError) as refused:
					cart_module.extra_lines(cart)
				self.assertNotIn(EXTRA_HOOK_PATH, str(refused.exception), "no internal names to a shopper")
		self.assertEqual(len(self._refusal_logs()), 4, "the operator gets each malformed line")


class TestSubmitControls(CheckoutIdentityTestCase):
	"""ERPNext's submit-time money controls decide on the shopper, not Administrator."""

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.clear_document_cache, "Accounts Settings", "Accounts Settings")
		# A credit controller role Administrator holds: under the old blanket
		# elevation the submit-time check passed for every shopper.
		frappe.db.set_single_value("Accounts Settings", "credit_controller", "Accounts Manager")
		frappe.clear_document_cache("Accounts Settings", "Accounts Settings")
		self.shopper = self._website_user()
		self.customer = self._customer_for(self.shopper)

	def _customer_for(self, email: str, credit_limit: float = 0) -> str:
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": f"Shop 388 Credit {frappe.generate_hash(length=4)}",
				"customer_type": "Individual",
			}
		).insert(ignore_permissions=True)
		contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "Shop 388",
				"links": [{"link_doctype": "Customer", "link_name": customer.name}],
			}
		)
		contact.add_email(email, is_primary=True)
		contact.insert(ignore_permissions=True)
		return customer.name

	def _limit(self, credit_limit: float):
		customer = frappe.get_doc("Customer", self.customer)
		customer.append("credit_limits", {"company": self.company, "credit_limit": credit_limit})
		customer.save(ignore_permissions=True)

	def _group_limit(self, credit_limit: float, bypass: int):
		"""Move the Customer into a fresh Customer Group carrying the credit limit."""
		root = frappe.db.get_value(
			"Customer Group", {"is_group": 1, "parent_customer_group": ("in", ("", None))}, "name"
		)
		group = frappe.get_doc(
			{
				"doctype": "Customer Group",
				"customer_group_name": f"Shop 388 Group {frappe.generate_hash(length=4)}",
				"parent_customer_group": root,
				"credit_limits": [
					{
						"company": self.company,
						"credit_limit": credit_limit,
						"bypass_credit_limit_check": bypass,
					}
				],
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value("Customer", self.customer, "customer_group", group.name)
		frappe.clear_document_cache("Customer", self.customer)

	def _place(self):
		self._cart_as(self.shopper)
		queued = len(frappe.local.message_log)
		try:
			return checkout.place_order(
				customer={"email": self.shopper, "full_name": "Shop 388"},
				address=ADDRESS,
				payment_method="cod",
			)
		finally:
			self.messages = [str(m) for m in frappe.local.message_log[queued:]]

	def _submitted_orders(self) -> list[str]:
		return frappe.get_all("Sales Order", {"customer": self.customer, "docstatus": 1}, pluck="name")

	def test_an_order_over_the_credit_limit_is_refused_plainly(self):
		"""Mutations: drop the pre-submit credit check (the elevated submit checks
		Administrator's roles and passes); pass no extra_amount (the draft is not yet
		outstanding); let ERPNext's message through (it names the Customer and the
		credit controllers' emails)."""
		self._limit(50)  # the order is 2 x 45 + 10 shipping = 100

		with self.assertRaises(frappe.ValidationError) as refused:
			self._place()

		self.assertEqual(str(refused.exception), checkout.CREDIT_LIMIT_REFUSAL)
		self.assertEqual(self._submitted_orders(), [])
		self.assertFalse([m for m in self.messages if self.customer in m or "@" in m], self.messages)

	def test_an_order_under_the_credit_limit_goes_through(self):
		"""Mutation: refuse whenever a credit limit exists."""
		self._limit(1000)

		result = self._place()

		self.assertEqual(self._submitted_orders(), [result["sales_order"]])

	def test_a_bypassed_credit_limit_is_honoured(self):
		"""Mutation: ignore the Customer's bypass_credit_limit_check."""
		self._limit(50)
		frappe.db.set_value(
			"Customer Credit Limit", {"parent": self.customer}, "bypass_credit_limit_check", 1
		)

		result = self._place()

		self.assertEqual(self._submitted_orders(), [result["sales_order"]])

	def test_a_customer_group_bypass_is_honoured(self):
		"""PR-Foundry/framework#388. Mutation: read the bypass from the Customer's own
		Customer Credit Limit row only. ERPNext's SalesOrder.check_credit_limit asks
		is_sales_order_credit_check_bypassed, which takes a Customer Group's limit and
		its 'bypass at Sales Order' when the Customer has no limit of its own."""
		self._group_limit(50, bypass=1)

		result = self._place()

		self.assertEqual(self._submitted_orders(), [result["sales_order"]])

	def test_a_customer_group_limit_without_bypass_still_refuses(self):
		"""Mutation: treat any Customer Group credit limit as bypassed."""
		self._group_limit(50, bypass=0)

		with self.assertRaises(frappe.ValidationError) as refused:
			self._place()

		self.assertEqual(str(refused.exception), checkout.CREDIT_LIMIT_REFUSAL)
		self.assertEqual(self._submitted_orders(), [])

	def test_an_authorization_rule_applies_to_the_shopper(self):
		"""Mutations: drop the pre-submit Authorization Rule check (Administrator holds
		the approving role); let ERPNext's message through (it names the approvers)."""
		frappe.get_doc(
			{
				"doctype": "Authorization Rule",
				"transaction": "Sales Order",
				"based_on": "Grand Total",
				"company": self.company,
				"value": 50,
				"approving_role": "Accounts Manager",
			}
		).insert(ignore_permissions=True)

		with self.assertRaises(frappe.ValidationError) as refused:
			self._place()

		self.assertEqual(str(refused.exception), checkout.APPROVAL_REFUSAL)
		self.assertEqual(self._submitted_orders(), [])
		self.assertFalse([m for m in self.messages if "Accounts Manager" in m], self.messages)
