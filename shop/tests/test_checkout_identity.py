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
		shipping; discount them."""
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
