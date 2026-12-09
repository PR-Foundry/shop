"""Regression tests for PR-Foundry/framework#396: the ``shop_shipping_quotes`` hook.

Upstream Shop could charge only its flat rate, so a courier app had no way to quote
or book delivery at Shop checkout. These tests drive the real checkout with a test
provider registered on the hook. Fixtures and isolation come from
``test_checkout_identity`` (a savepoint, ``frappe.db.commit`` suppressed, rolled back
in tearDown; Shop Settings restored by that rollback).

Each test names the mutation it fails against.
"""

import typing
from unittest.mock import patch

import frappe

from shop.fulfillment import provider as fulfillment_provider
from shop.fulfillment import service as fulfillment_service
from shop.storefront import cart as cart_module
from shop.storefront import checkout, orders
from shop.tests.test_checkout_identity import ADDRESS, PRODUCT_RATE, SHIPPING, CheckoutIdentityTestCase

QUOTES_PATH = "shop.tests.test_shipping_quotes.provide_quotes"
SEARCH_PATH = "shop.tests.test_shipping_quotes.search_points"
COURIER = "test396:courier"
LOCKER = "test396:locker"
RULED = "test396:ruled"
# Quoted by the provider registered as "abroken396", and by an app with no fulfilment provider.
BROKEN_RULED = "abroken396:ruled"
STORE_RULED = "store396:own"
COURIER_AMOUNT = 35
LOCKER_AMOUNT = 28
RULE_AMOUNT = 52

# Set per test, read by the provider below.
_provider = {"options": None, "calls": []}


def provide_quotes(products, order_value, company, currency, price_list, address, phone, pickup_point):
	_provider["calls"].append(
		{
			"products": products,
			"order_value": order_value,
			"address": address,
			"phone": phone,
			"pickup_point": pickup_point,
		}
	)
	if _provider["options"] is not None:
		return _provider["options"]
	return [
		{"key": COURIER, "label": "Test courier to your door", "amount": COURIER_AMOUNT},
		{
			"key": LOCKER,
			"label": "Test locker",
			"amount": LOCKER_AMOUNT,
			"needs_pickup_point": True,
			"pickup_point_label": "Locker",
		},
	]


def search_points(query, lat, lng):
	"""Written before ``company`` was passed: Shop must keep calling it (round 4)."""
	return [{"code": "LK-1", "name": f"Locker near {query}", "address": "1 Test Road", "secret": "x"}]


class _QuotesCase(CheckoutIdentityTestCase):
	def setUp(self):
		super().setUp()
		_provider["options"] = None
		_provider["calls"] = []
		self.gateway_patch = patch(
			"shop.overrides.payment_request.ShopPaymentRequest.get_payment_url", return_value="/pay/396"
		)
		# Error Log lives in SQLite: the savepoint rollback never removes the ones the
		# refusals write, so each test drops its own (STANDARD 5.5, review M1).
		self.log_started = frappe.utils.now()
		self.addCleanup(self._drop_error_logs)
		frappe.cache.delete_keys("shop:no_delivery:")
		frappe.cache.delete_keys("shop:serves_failed:")
		self.addCleanup(frappe.cache.delete_keys, "shop:serves_failed:")
		# serving_providers is cached per request; a test process is one long "request".
		frappe.local.request_cache.clear()
		self.addCleanup(frappe.local.request_cache.clear)
		self.addCleanup(frappe.cache.delete_keys, "shop:no_delivery:")

	LOG_TITLES = (
		cart_module.SHIPPING_QUOTE_REFUSED,
		checkout.SHIPPING_NOT_CHARGED,
		cart_module.NO_DELIVERY_TITLE,
		"Shop fulfilment provider failed to answer claims_order",
		"Shop shipping provider failed to answer serves",
	)

	def _logs(self, title: str) -> list:
		return frappe.get_all(
			"Error Log",
			filters={"method": title, "creation": (">=", self.log_started)},
			fields=["name", "error"],
		)

	def _drop_error_logs(self):
		for title in self.LOG_TITLES:
			for row in self._logs(title):
				frappe.delete_doc("Error Log", row.name, force=True, ignore_permissions=True)

	def _with_provider(self, fulfillment: dict | None = None, quotes: bool = True):
		"""Only this test's provider: a site's own (za_courier_guy on dev) is hidden."""
		real = frappe.get_hooks

		def get_hooks(hook=None, *args, **kwargs):
			if hook == cart_module.SHIPPING_QUOTES_HOOK:
				return [QUOTES_PATH] if quotes else []
			if hook == cart_module.PICKUP_SEARCH_HOOK:
				return {LOCKER: [SEARCH_PATH]} if quotes else {}
			if hook == "shop_fulfillment_providers" and fulfillment:
				return {**real(hook), **fulfillment}
			return real(hook, *args, **kwargs)

		hook_patch = patch("frappe.get_hooks", side_effect=get_hooks)
		hook_patch.start()
		self.addCleanup(hook_patch.stop)

	def _no_flat_rate(self):
		frappe.db.set_single_value("Shop Settings", "flat_shipping_rate", 0)
		frappe.clear_document_cache("Shop Settings", "Shop Settings")

	def _place(self, shopper, **kwargs):
		kwargs.setdefault("payment_method", "cod")
		return checkout.place_order(
			customer={"email": shopper, "full_name": "Shop 396", "phone": "+27821234567"},
			address=ADDRESS,
			**kwargs,
		)

	def _ruled(self, amount):
		"""An ERPNext Shipping Rule that charges RULE_AMOUNT, quoted at ``amount``."""
		rule = frappe.get_doc(
			{
				"doctype": "Shipping Rule",
				"label": f"Shop 396 rule {frappe.generate_hash(length=5)}",
				"shipping_rule_type": "Selling",
				"calculate_based_on": "Fixed",
				"shipping_amount": RULE_AMOUNT,
				"company": self.company,
				# Not Shop's shipping account: ERPNext would merge a second row on the same
				# account into the rule's, hiding a double charge from these tests.
				"account": frappe.db.get_value(
					"Account",
					{
						"company": self.company,
						"is_group": 0,
						"root_type": "Income",
						"disabled": 0,
						"name": ["!=", self.shipping_account],
					},
					"name",
				),
				"cost_center": frappe.db.get_value("Company", self.company, "cost_center"),
			}
		).insert(ignore_permissions=True)
		_provider["options"] = [
			{"key": RULED, "label": "Ruled courier", "amount": amount, "shipping_rule": rule.name}
		]
		return rule.name


class TestNoProvider(_QuotesCase):
	def setUp(self):
		super().setUp()
		self._with_provider(quotes=False)

	def test_with_no_provider_the_flat_rate_is_unchanged(self):
		"""Mutations: offer no flat option without providers; honour a shipping_option
		the page sends on a site with no provider; show a picker (providers true)."""
		shopper = self._website_user()
		cart = self._cart_as(shopper)

		payload = cart_module.cart_payload(cart)
		self.assertEqual(payload["shipping"], SHIPPING)
		self.assertFalse(payload["shipping_pending"])
		quotes = checkout.get_shipping_options(address=ADDRESS)
		self.assertFalse(quotes["providers"])
		self.assertEqual([o["key"] for o in quotes["options"]], [cart_module.FLAT_OPTION])

		result = self._place(shopper, shipping_option=COURIER, shipping_amount=1)

		order = frappe.get_doc("Sales Order", result["sales_order"])
		self.assertEqual(checkout.shipping_charged(order), SHIPPING)
		self.assertEqual(order.grand_total, 2 * PRODUCT_RATE + SHIPPING)
		self.assertFalse(order.shipping_rule)

	def test_with_no_provider_an_unset_flat_rate_is_still_free(self):
		"""Mutations: offer the flat option only when configured (a store with neither a
		flat rate nor a provider could take no order); require a choice there."""
		self._no_flat_rate()
		shopper = self._website_user()
		cart = self._cart_as(shopper)

		self.assertEqual(cart_module.cart_payload(cart)["formatted_shipping"], "Free")
		quotes = checkout.get_shipping_options(address=ADDRESS)
		self.assertEqual([(o["key"], o["amount"]) for o in quotes["options"]], [(cart_module.FLAT_OPTION, 0)])
		order = frappe.get_doc("Sales Order", self._place(shopper)["sales_order"])
		self.assertEqual(checkout.shipping_charged(order), 0)
		self.assertEqual(order.grand_total, 2 * PRODUCT_RATE)


class TestQuotes(_QuotesCase):
	def setUp(self):
		super().setUp()
		self._with_provider()

	def test_a_quote_is_shown(self):
		"""Mutations: do not call the hook; leak shipping_rule/order_fields to the browser;
		pass the provider the products before the coupon or without the address."""
		self._cart_as(self._website_user())

		quotes = checkout.get_shipping_options(address=ADDRESS, phone="+27821234567")

		self.assertTrue(quotes["providers"])
		by_key = {o["key"]: o for o in quotes["options"]}
		self.assertEqual(set(by_key), {cart_module.FLAT_OPTION, COURIER, LOCKER})
		self.assertEqual(by_key[COURIER]["amount"], COURIER_AMOUNT)
		self.assertTrue(by_key[COURIER]["formatted_total"])
		self.assertTrue(by_key[LOCKER]["needs_pickup_point"])
		for option in quotes["options"]:
			self.assertEqual(
				set(option) - {"formatted_amount", "formatted_total"}, set(cart_module.PUBLIC_OPTION_FIELDS)
			)
		[call] = _provider["calls"]
		self.assertEqual(call["order_value"], 2 * PRODUCT_RATE)
		self.assertEqual(call["address"]["city"], ADDRESS["city"])
		self.assertEqual(call["phone"], "+27821234567")

	def test_the_chosen_amount_is_the_order_charge_and_in_the_payment_request(self):
		"""Mutations: charge the flat rate instead of the chosen option; drop the option's
		row from the order; skip the post-insert shipping check (see the rule test)."""
		shopper = self._website_user()
		self._cart_as(shopper)

		with self.gateway_patch:
			result = self._place(
				shopper, payment_method="gateway", shipping_option=COURIER, shipping_amount=COURIER_AMOUNT
			)

		order = frappe.get_doc("Sales Order", result["sales_order"])
		self.assertEqual(checkout.shipping_charged(order), COURIER_AMOUNT)
		self.assertEqual(order.grand_total, 2 * PRODUCT_RATE + COURIER_AMOUNT)
		request_total = frappe.db.get_value(
			"Payment Request", {"reference_name": order.name, "docstatus": 1}, "grand_total"
		)
		self.assertEqual(request_total, 2 * PRODUCT_RATE + COURIER_AMOUNT)
		self.assertNotEqual(orders.shipping_label(order), "Free")

	def test_a_changed_price_is_refused_before_anything_is_written(self):
		"""Mutations: charge the fresh quote without comparing; compare after the Customer
		is created; accept a missing shipping_amount; refuse with a plain ValidationError
		(storefront.js re-quotes only on ShippingPriceChanged, PR-Foundry/framework#396)."""
		shopper = self._website_user()
		self._cart_as(shopper)
		customers = frappe.db.count("Customer")

		for shown in (COURIER_AMOUNT - 5, None):
			with self.assertRaises(checkout.ShippingPriceChanged):
				self._place(shopper, shipping_option=COURIER, shipping_amount=shown)

		self.assertEqual(frappe.db.count("Customer"), customers)
		self.assertFalse(frappe.db.exists("Sales Order", {"customer_name": "Shop 396"}))

	def test_an_option_needing_a_pickup_point_is_refused_without_one(self):
		"""Mutation: drop the needs_pickup_point check in chosen_shipping."""
		shopper = self._website_user()
		self._cart_as(shopper)

		with self.assertRaises(frappe.ValidationError):
			self._place(shopper, shipping_option=LOCKER, shipping_amount=LOCKER_AMOUNT)

		result = self._place(
			shopper, shipping_option=LOCKER, shipping_amount=LOCKER_AMOUNT, pickup_point="LK-1"
		)
		self.assertEqual(_provider["calls"][-1]["pickup_point"], "LK-1")
		order = frappe.get_doc("Sales Order", result["sales_order"])
		self.assertEqual(checkout.shipping_charged(order), LOCKER_AMOUNT)

	def test_an_unknown_or_unpriced_option_is_refused(self):
		"""Mutations: fall back to the flat rate for an unknown key; accept amount None."""
		shopper = self._website_user()
		self._cart_as(shopper)
		with self.assertRaises(frappe.ValidationError):
			self._place(shopper, shipping_option="test396:gone", shipping_amount=1)
		_provider["options"] = [{"key": COURIER, "label": "x", "amount": None, "message": "Too big"}]
		with self.assertRaises(frappe.ValidationError):
			self._place(shopper, shipping_option=COURIER, shipping_amount=0)

	def test_a_choice_is_required_when_no_flat_rate_is_set(self):
		"""Mutations: treat an unset flat rate as free delivery while a provider prices
		it; show the cart's shipping as "Free" there."""
		self._no_flat_rate()
		shopper = self._website_user()
		cart = self._cart_as(shopper)

		payload = cart_module.cart_payload(cart)
		self.assertTrue(payload["shipping_pending"])
		self.assertNotEqual(payload["formatted_shipping"], "Free")
		self.assertNotIn(
			cart_module.FLAT_OPTION,
			[o["key"] for o in checkout.get_shipping_options(address=ADDRESS)["options"]],
		)
		with self.assertRaises(frappe.ValidationError):
			self._place(shopper)
		with self.assertRaises(frappe.ValidationError):
			self._place(shopper, shipping_option=cart_module.FLAT_OPTION)

	def test_a_malformed_option_refuses_the_quote(self):
		"""Mutations: drop _checked_option's type checks; accept a negative amount or a
		boolean; accept a duplicate key."""
		self._cart_as(self._website_user())
		for bad in (
			[{"key": COURIER, "label": "x", "amount": "35"}],
			[{"key": COURIER, "label": "x", "amount": -1}],
			[{"key": COURIER, "label": "x", "amount": True}],
			[{"label": "x", "amount": 1}],
			[{"key": COURIER, "label": "x", "amount": 1}, {"key": COURIER, "label": "y", "amount": 2}],
			["not a dict"],
		):
			_provider["options"] = bad
			with self.assertRaises(frappe.ValidationError, msg=repr(bad)):
				checkout.get_shipping_options(address=ADDRESS)
		frappe.clear_messages()

	def test_a_provider_may_set_only_custom_fields(self):
		"""Review I4. Mutation: apply order_fields without the custom-field check (a provider
		could then set grand_total, customer or discount_amount). The quote equals what the
		rule books, so the custom-field refusal is the only thing that can stop the order."""
		custom = [
			row.fieldname
			for row in frappe.get_all(
				"Custom Field",
				filters={"dt": "Sales Order", "fieldtype": ["in", ["Data", "Small Text", "Text"]]},
				fields=["fieldname", "options"],
			)
			if not row.options  # plain text: no Phone / Email validation
		][:1]
		shopper = self._website_user()
		self._cart_as(shopper)
		rule = self._ruled(RULE_AMOUNT)

		_provider["options"] = [
			{
				"key": RULED,
				"label": "Ruled courier",
				"amount": RULE_AMOUNT,
				"shipping_rule": rule,
				# A standard field that changes no money: without the check the order is
				# simply placed, so the test fails on its assertion, not on a side effect.
				"order_fields": {"po_no": "set by the provider"},
			}
		]
		with self.assertRaises(frappe.ValidationError):
			self._place(shopper, shipping_option=RULED, shipping_amount=RULE_AMOUNT)
		frappe.clear_messages()
		refusals = self._logs(cart_module.SHIPPING_QUOTE_REFUSED)
		self.assertEqual(len(refusals), 1, "refused for the field")
		self.assertIn("po_no", refusals[0].error)
		self.assertFalse(self._logs(checkout.SHIPPING_NOT_CHARGED), "refused for its fields, not its price")

		if not custom:
			# Visible, never a quiet pass (re-review N3). A temporary Custom Field is not
			# made here: it is an ALTER TABLE, which commits this test's writes past the
			# rollback, and Frappe keeps the column after the field is deleted. The unit
			# test below covers the acceptance on any site.
			self.skipTest("no plain-text Sales Order custom field on this site for the placed-order half")
		_provider["options"][0]["order_fields"] = {custom[0]: "set by the provider"}
		order = frappe.get_doc(
			"Sales Order",
			self._place(shopper, shipping_option=RULED, shipping_amount=RULE_AMOUNT)["sales_order"],
		)
		self.assertEqual(order.get(custom[0]), "set by the provider")

	def test_a_custom_field_is_accepted_and_a_standard_one_refused(self):
		"""Re-review N3: the acceptance half runs on every site, with no schema change.
		Mutations: drop custom-field values; accept standard fields."""
		meta = frappe.get_meta("Sales Order")
		probe = frappe._dict(fieldname="shop396_probe", fieldtype="Data", is_custom_field=1)
		real_get_field = type(meta).get_field

		def get_field(self_meta, fieldname):
			return probe if fieldname == probe.fieldname else real_get_field(self_meta, fieldname)

		with patch.object(type(meta), "get_field", get_field):
			fields = checkout._provider_order_fields(
				{"key": COURIER, "order_fields": {"shop396_probe": "kept"}}
			)
			self.assertEqual(fields, {"shop396_probe": "kept"})
			with self.assertRaises(frappe.ValidationError):
				checkout._provider_order_fields({"key": COURIER, "order_fields": {"po_no": "x"}})
		frappe.clear_messages()

	def test_with_nothing_to_offer_the_shopper_is_told_and_the_operator_once(self):
		"""Review I3. Mutations: no unavailable message (the page keeps saying "Enter your
		address"); "Choose a delivery option" at place_order; no Error Log; one per request."""
		self._no_flat_rate()
		_provider["options"] = []
		shopper = self._website_user()
		self._cart_as(shopper)

		for _attempt in range(2):
			quotes = checkout.get_shipping_options(address=ADDRESS)
			self.assertEqual(quotes["options"], [])
			self.assertEqual(quotes["unavailable"], checkout.NO_DELIVERY)
		with self.assertRaises(frappe.ValidationError) as refused:
			self._place(shopper)
		self.assertIn(checkout.NO_DELIVERY, str(refused.exception))
		frappe.clear_messages()
		logs = self._logs(cart_module.NO_DELIVERY_TITLE)
		self.assertEqual(len(logs), 1, "one Error Log per cause, not one per request")
		self.assertIn(QUOTES_PATH, logs[0].error)

	def test_the_flat_rate_is_price_checked_when_the_page_sends_one(self):
		"""Review M9. Mutation: charge shop:flat whatever the page showed."""
		shopper = self._website_user()
		self._cart_as(shopper)
		with self.assertRaises(checkout.ShippingPriceChanged):
			self._place(shopper, shipping_option=cart_module.FLAT_OPTION, shipping_amount=SHIPPING - 1)
		frappe.clear_messages()
		order = self._place(shopper, shipping_option=cart_module.FLAT_OPTION, shipping_amount=SHIPPING)
		self.assertEqual(
			checkout.shipping_charged(frappe.get_doc("Sales Order", order["sales_order"])), SHIPPING
		)

	def test_a_guest_is_quoted_and_checks_out(self):
		"""The allow_guest path (review note). Mutation: drop allow_guest from either endpoint."""
		self._cart_as("Guest")
		quotes = checkout.get_shipping_options(address=ADDRESS)
		self.assertIn(COURIER, [o["key"] for o in quotes["options"]])
		for method in (checkout.get_shipping_options, checkout.place_order):
			self.assertIn(method, frappe.guest_methods)
		email = f"guest-396-{frappe.generate_hash(length=6)}@example.test"
		result = checkout.place_order(
			customer={"email": email, "full_name": "Guest 396"},
			address=ADDRESS,
			shipping_option=COURIER,
			shipping_amount=COURIER_AMOUNT,
		)
		self.assertEqual(frappe.session.user, "Guest")
		order = frappe.get_doc("Sales Order", result["sales_order"])
		self.assertEqual(checkout.shipping_charged(order), COURIER_AMOUNT)


class TestShippingRuleOption(_QuotesCase):
	def setUp(self):
		super().setUp()
		self._with_provider()

	def test_a_rule_option_is_booked_by_erpnext(self):
		"""Mutations: add Shop's own row as well as naming the rule (double charge); do not
		set shipping_rule; shipping_label looks only for the word "Shipping"."""
		shopper = self._website_user()
		self._cart_as(shopper)
		rule = self._ruled(RULE_AMOUNT)

		with self.gateway_patch:
			result = self._place(
				shopper, payment_method="gateway", shipping_option=RULED, shipping_amount=RULE_AMOUNT
			)

		order = frappe.get_doc("Sales Order", result["sales_order"])
		self.assertEqual(order.shipping_rule, rule)
		self.assertEqual(
			[row.tax_amount for row in order.taxes if row.charge_type == "Actual"], [RULE_AMOUNT]
		)
		self.assertEqual(order.grand_total, 2 * PRODUCT_RATE + RULE_AMOUNT)
		self.assertEqual(
			frappe.db.get_value(
				"Payment Request", {"reference_name": order.name, "docstatus": 1}, "grand_total"
			),
			2 * PRODUCT_RATE + RULE_AMOUNT,
		)
		self.assertNotEqual(orders.shipping_label(order), "Free")

	def test_a_rule_that_books_another_amount_refuses_the_order(self):
		"""Mutation: skip check_shipping_charged (the shopper pays 52, was shown 40)."""
		shopper = self._website_user()
		self._cart_as(shopper)
		self._ruled(40)

		with self.assertRaises(frappe.ValidationError):
			self._place(shopper, shipping_option=RULED, shipping_amount=40)
		frappe.clear_messages()
		logs = self._logs(checkout.SHIPPING_NOT_CHARGED)
		self.assertEqual(len(logs), 1)
		self.assertIn("quoted 40", logs[0].error)

	def test_a_charge_moved_at_submit_refuses_the_order(self):
		"""Review M4. Mutation: check the charge only after insert (submit validates again;
		here the rule books 5 more on submit, and the Payment Request would follow it)."""
		from erpnext.accounts.doctype.shipping_rule.shipping_rule import ShippingRule

		shopper = self._website_user()
		self._cart_as(shopper)
		self._ruled(RULE_AMOUNT)
		real = ShippingRule.add_shipping_rule_to_tax_table

		def moves_on_submit(rule, doc, amount):
			return real(rule, doc, amount + (5 if doc.docstatus == 1 else 0))

		with patch.object(ShippingRule, "add_shipping_rule_to_tax_table", moves_on_submit):
			with self.gateway_patch, self.assertRaises(frappe.ValidationError):
				self._place(
					shopper, payment_method="gateway", shipping_option=RULED, shipping_amount=RULE_AMOUNT
				)
		frappe.clear_messages()
		self.assertTrue(self._logs(checkout.SHIPPING_NOT_CHARGED))

	def test_past_orders_keep_their_shipping_figure(self):
		"""Review M8. Mutation: match Shop's row on the current shipping account and the exact
		translated word (a changed account shows a past order as "Free")."""
		shopper = self._website_user()
		self._cart_as(shopper)
		order = frappe.get_doc("Sales Order", self._place(shopper)["sales_order"])
		other = frappe.db.get_value(
			"Account",
			{
				"company": self.company,
				"is_group": 0,
				"root_type": "Income",
				"name": ["!=", self.shipping_account],
			},
			"name",
		)
		frappe.db.set_single_value("Shop Settings", "shipping_account", other)
		frappe.clear_document_cache("Shop Settings", "Shop Settings")
		order.taxes[0].description = "SHIPPING"
		self.assertNotEqual(orders.shipping_label(order), "Free")


class TestProviderServes(_QuotesCase):
	"""framework#396 round 4: a provider may declare which companies it serves.

	A provider that does not serve the Shop company is treated as absent, so a company
	that does not use it behaves exactly like upstream Shop with no provider: the flat
	rate, free when unset, no picker and no Error Log.
	"""

	def setUp(self):
		super().setUp()
		self._with_provider()

	def _serves(self, answer: bool) -> list:
		asked = []

		def serves(company):
			asked.append(company)
			return answer

		serves_patch = patch.object(provide_quotes, "serves", serves, create=True)
		serves_patch.start()
		self.addCleanup(serves_patch.stop)
		frappe.local.request_cache.clear()
		return asked

	def test_a_company_the_provider_does_not_serve_is_upstream_shop(self):
		"""Mutations: count the hook as "a provider prices delivery" whatever serves()
		says (the shop is blocked and logged); still call the provider's quotes; ignore
		serves() in the cart's shipping figure."""
		self._no_flat_rate()
		asked = self._serves(False)
		shopper = self._website_user()
		cart = self._cart_as(shopper)

		payload = cart_module.cart_payload(cart)
		self.assertFalse(payload["shipping_pending"])
		self.assertEqual(payload["formatted_shipping"], "Free")
		quotes = checkout.get_shipping_options(address=ADDRESS)
		self.assertFalse(quotes["providers"], "no picker, as on a site without the provider")
		self.assertEqual([(o["key"], o["amount"]) for o in quotes["options"]], [(cart_module.FLAT_OPTION, 0)])
		self.assertEqual(quotes["unavailable"], "")
		order = frappe.get_doc("Sales Order", self._place(shopper)["sales_order"])
		self.assertEqual(checkout.shipping_charged(order), 0)
		self.assertEqual(order.grand_total, 2 * PRODUCT_RATE)

		self.assertEqual(_provider["calls"], [], "a provider that does not serve is never asked to quote")
		self.assertIn(self.company, asked)
		self.assertEqual(self._logs(cart_module.NO_DELIVERY_TITLE), [])

	SERVES_FAILED = "Shop shipping provider failed to answer serves"

	def test_a_serves_that_raises_counts_as_serving_and_logs_once_an_hour(self):
		"""Round 5 (R4-M3). Mutations: treat a failing serves() as not serving (delivery
		given away); log on every call."""
		self._no_flat_rate()

		def serves(company):
			raise RuntimeError("serves is broken")

		with patch.object(provide_quotes, "serves", serves, create=True):
			self._cart_as(self._website_user())
			for _request in range(3):
				frappe.local.request_cache.clear()  # three separate requests
				quotes = checkout.get_shipping_options(address=ADDRESS)
				self.assertTrue(quotes["providers"])
				self.assertIn(COURIER, [o["key"] for o in quotes["options"]])
		logs = self._logs(self.SERVES_FAILED)
		self.assertEqual(len(logs), 1, "once an hour per provider, not once per call")
		self.assertIn(QUOTES_PATH, logs[0].error)

	def test_a_provider_that_will_not_import_leaves_the_cart_working_and_checkout_closed(self):
		"""Round 5 (R4-M2): a stale hook path must not break every cart page. Mutations:
		import the provider outside the try (the cart page raises); count it as absent
		(free delivery); log on every call."""
		self._no_flat_rate()
		broken = "shop.tests.no_such_provider_module.quotes"
		real = frappe.get_hooks

		def get_hooks(hook=None, *args, **kwargs):
			if hook == cart_module.SHIPPING_QUOTES_HOOK:
				return [broken]
			return real(hook, *args, **kwargs)

		cart = self._cart_as(self._website_user())
		with patch("frappe.get_hooks", side_effect=get_hooks):
			for _request in range(3):
				frappe.local.request_cache.clear()
				try:
					payload = cart_module.cart_payload(cart)  # the cart page renders
				except Exception as broken_page:
					self.fail(f"a provider that will not import broke the cart page: {broken_page!r}")
				self.assertTrue(payload["shipping_pending"], "fails closed: no free delivery")
			with self.assertRaises(frappe.ValidationError):
				checkout.get_shipping_options(address=ADDRESS)
		frappe.clear_messages()
		logs = self._logs(self.SERVES_FAILED)
		self.assertEqual(len(logs), 1)
		self.assertIn(broken, logs[0].error)

	def test_serving_providers_is_asked_once_per_request(self):
		"""Round 5 (R4-M3). Mutation: drop the per-request cache (serves runs for the cart,
		the options and every has_shipping_providers call)."""
		asked = self._serves(True)
		cart = self._cart_as(self._website_user())
		asked.clear()
		frappe.local.request_cache.clear()
		cart_module.cart_payload(cart)
		checkout.get_shipping_options(address=ADDRESS)
		self.assertEqual(asked, [self.company])

	def test_a_serving_provider_with_nothing_to_offer_still_blocks_and_logs_once(self):
		"""The gap is real for a company the provider serves. Mutation: treat a provider
		that serves but returns nothing as absent (free delivery instead of a courier)."""
		self._no_flat_rate()
		self._serves(True)
		_provider["options"] = []
		shopper = self._website_user()
		self._cart_as(shopper)

		quotes = checkout.get_shipping_options(address=ADDRESS)
		self.assertTrue(quotes["providers"])
		self.assertEqual(quotes["unavailable"], checkout.NO_DELIVERY)
		with self.assertRaises(frappe.ValidationError) as refused:
			self._place(shopper)
		self.assertIn(checkout.NO_DELIVERY, str(refused.exception))
		frappe.clear_messages()
		self.assertEqual(len(self._logs(cart_module.NO_DELIVERY_TITLE)), 1)


class TestPickupSearch(_QuotesCase):
	def setUp(self):
		super().setUp()
		self._with_provider()

	def test_search_goes_to_the_options_provider_only(self):
		"""Mutations: call a path the browser names; return the provider's rows unfiltered."""
		rows = checkout.search_pickup_points(option=LOCKER, query="George")
		self.assertEqual(rows, [{"code": "LK-1", "name": "Locker near George", "address": "1 Test Road"}])
		self.assertEqual(checkout.search_pickup_points(option=COURIER, query="George"), [])
		self.assertEqual(checkout.search_pickup_points(option=SEARCH_PATH, query="George"), [])
		# Frappe's type validation refuses it before the body; the isinstance check is the
		# second line for a caller that bypasses it.
		with self.assertRaises((frappe.ValidationError, TypeError)):
			checkout.search_pickup_points(option=["in", [LOCKER]], query="George")
		with self.assertRaises(frappe.ValidationError):
			checkout.search_pickup_points.__wrapped__(option=["in", [LOCKER]], query="George")
		frappe.clear_messages()


class ClaimingProvider(fulfillment_provider.FulfillmentProvider):
	key = "test396"
	label = "Test 396 courier"
	sent: typing.ClassVar[list] = []

	def claims_order(self, order) -> bool:
		return order.get("shipping_rule") is not None and order.shipping_rule.startswith("Shop 396 rule")

	def create_shipment(self, order, items):
		ClaimingProvider.sent.append(order.name)
		return {"status": "Accepted", "carrier": "Test 396", "tracking_number": "T396"}


class DuckProvider:
	"""Duck-typed, as the hook contract allows: no claims_order at all."""

	key = "duck396"
	label = "Duck 396"


class BrokenProvider:
	key = "broken396"
	label = "Broken 396"

	def claims_order(self, order) -> bool:
		raise RuntimeError("provider down")


class TestFulfilmentClaim(_QuotesCase):
	def setUp(self):
		super().setUp()
		self._with_provider(
			{
				"test396": ["shop.tests.test_shipping_quotes.ClaimingProvider"],
				"aaduck396": ["shop.tests.test_shipping_quotes.DuckProvider"],
				"abroken396": ["shop.tests.test_shipping_quotes.BrokenProvider"],
			}
		)
		ClaimingProvider.sent = []

	def test_the_quoting_courier_books_its_own_order(self):
		"""Mutation: send() ignores claims_order (the order goes to the store default)."""
		shopper = self._website_user()
		self._cart_as(shopper)
		self._ruled(RULE_AMOUNT)
		order = self._place(shopper, shipping_option=RULED, shipping_amount=RULE_AMOUNT)["sales_order"]

		try:
			name = fulfillment_service.send(order)
		except AttributeError as missing:
			self.fail(f"a duck-typed provider stopped the send: {missing}")

		# Review M5: a provider with no claims_order, and one that fails, are passed over.
		self.assertEqual(frappe.db.get_value("Shop Fulfillment", name, "provider"), "test396")
		self.assertEqual(len(self._logs("Shop fulfilment provider failed to answer claims_order")), 1)
		self.assertEqual(ClaimingProvider.sent, [order])
		self.assertEqual(orders.shipment_summary(order).tracking_number, "T396")

	def test_a_provider_that_fails_does_not_hand_a_ruled_order_to_another(self):
		"""Mutation: provider_claiming returns None when a provider errored (the order goes
		to the store default, the wrong courier for a shopper who paid for delivery)."""
		# The setUp registry has the claiming courier too: it is the one that is "down" here,
		# so nothing answers for the order but a provider that errors.
		claim_patch = patch.object(ClaimingProvider, "claims_order", return_value=False)
		claim_patch.start()
		self.addCleanup(claim_patch.stop)
		shopper = self._website_user()
		self._cart_as(shopper)
		self._ruled(RULE_AMOUNT)
		# The shopper's delivery was quoted by the provider that is down (framework#415:
		# the option key's namespace is the provider that books it).
		_provider["options"][0]["key"] = BROKEN_RULED
		order = self._place(shopper, shipping_option=BROKEN_RULED, shipping_amount=RULE_AMOUNT)["sales_order"]

		with self.assertRaises(frappe.ValidationError):
			fulfillment_service.send(order)
		frappe.clear_messages()

		self.assertFalse(frappe.db.exists("Shop Fulfillment", {"sales_order": order}))
		self.assertEqual(ClaimingProvider.sent, [])

	def test_a_failing_provider_does_not_block_a_flat_rate_order(self):
		"""framework#415. Mutation: refuse whenever any provider failed."""
		shopper = self._website_user()
		self._cart_as(shopper)
		order = self._place(shopper, shipping_option=cart_module.FLAT_OPTION, shipping_amount=SHIPPING)[
			"sales_order"
		]

		name = fulfillment_service.send(order)

		self.assertEqual(frappe.db.get_value("Shop Fulfillment", name, "provider"), "manual")

	def test_a_failing_provider_does_not_block_a_rule_it_did_not_quote(self):
		"""framework#415 (reopened review M5). The store's own delivery option books an ERPNext
		Shipping Rule and is sent by the store default; a courier that is down must not stop
		it. Mutation: refuse whenever a provider failed and the order has a Shipping Rule."""
		claim_patch = patch.object(ClaimingProvider, "claims_order", return_value=False)
		claim_patch.start()
		self.addCleanup(claim_patch.stop)
		shopper = self._website_user()
		self._cart_as(shopper)
		self._ruled(RULE_AMOUNT)
		_provider["options"][0]["key"] = STORE_RULED
		order = self._place(shopper, shipping_option=STORE_RULED, shipping_amount=RULE_AMOUNT)["sales_order"]

		name = fulfillment_service.send(order)

		self.assertEqual(frappe.db.get_value("Shop Fulfillment", name, "provider"), "manual")
		self.assertEqual(len(self._logs("Shop fulfilment provider failed to answer claims_order")), 1)

	def test_a_failing_provider_blocks_a_ruled_order_with_no_recorded_option(self):
		"""framework#415 review: an order made in Desk with a Shipping Rule records no option,
		so a provider that is down may own it and the store default must not book it.
		Mutation: _may_belong_to returns False when no option is recorded."""
		claim_patch = patch.object(ClaimingProvider, "claims_order", return_value=False)
		claim_patch.start()
		self.addCleanup(claim_patch.stop)
		shopper = self._website_user()
		self._cart_as(shopper)
		self._ruled(RULE_AMOUNT)
		_provider["options"][0]["key"] = STORE_RULED
		order = self._place(shopper, shipping_option=STORE_RULED, shipping_amount=RULE_AMOUNT)["sales_order"]
		# A Desk-made order: no cart records the shopper's choice.
		frappe.db.set_value("Shop Cart", {"sales_order": order}, "shipping_option", None)

		with self.assertRaises(frappe.ValidationError):
			fulfillment_service.send(order)
		frappe.clear_messages()

		self.assertFalse(frappe.db.exists("Shop Fulfillment", {"sales_order": order}))


class TestAddressMatch(_QuotesCase):
	def test_an_address_in_another_country_is_not_reused(self):
		"""Review M6. Mutation: match on line, city and postal code only (a door delivery
		quoted for the typed country lands on an older foreign Address)."""
		party = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "Shop 396 Address",
				"customer_type": "Individual",
			}
		).insert(ignore_permissions=True)
		typed = {"address_line1": "21 Second Road", "city": "Benoni", "pincode": "1514"}
		foreign = checkout.create_address(
			party.name, {"full_name": "Shop 396"}, {**typed, "country": "Namibia"}
		)
		self.assertIsNone(checkout.find_address(party.name, {**typed, "country": "South Africa"}))
		self.assertEqual(checkout.find_address(party.name, {**typed, "country": "Namibia"}), foreign.name)


HOSTILE = '"><img src=x onerror=alert(1)>'


def hostile_points(query, lat, lng, company=None):
	return [{"code": HOSTILE, "name": HOSTILE, "address": HOSTILE}]


def company_points(query, lat, lng, company=None):
	return [{"code": f"LK-{company}", "name": "Company locker", "address": ""}]


class TestSearchCompany(_QuotesCase):
	def test_the_search_is_told_the_company_when_it_asks(self):
		"""Round 4 (R3-M2). Mutations: never pass company; always pass it (a provider
		written before it, test_search_goes_to_the_options_provider_only, then breaks)."""
		real = frappe.get_hooks

		def get_hooks(hook=None, *args, **kwargs):
			if hook == cart_module.PICKUP_SEARCH_HOOK:
				return {LOCKER: ["shop.tests.test_shipping_quotes.company_points"]}
			return real(hook, *args, **kwargs)

		with patch("frappe.get_hooks", side_effect=get_hooks):
			[row] = checkout.search_pickup_points(option=LOCKER, query="x")
		self.assertEqual(row["code"], f"LK-{self.company}")


class TestNoMarkupFromData(_QuotesCase):
	"""Review C1: a locker name broke out of an attribute and ran script on checkout.

	Shop has no JavaScript test harness (e2e/ is Playwright against a live site), so the
	guard is in two parts: the server passes a hostile name through as data, unchanged,
	and the client never turns data into markup. storefront.js builds every node with
	createElement / textContent / properties (``el``); this test fails if any HTML-string
	path comes back. The rendered result was also checked in a browser (report, fix round 1).
	"""

	def test_the_server_passes_names_as_data(self):
		real = frappe.get_hooks

		def get_hooks(hook=None, *args, **kwargs):
			if hook == cart_module.PICKUP_SEARCH_HOOK:
				return {LOCKER: ["shop.tests.test_shipping_quotes.hostile_points"]}
			return real(hook, *args, **kwargs)

		with patch("frappe.get_hooks", side_effect=get_hooks):
			[row] = checkout.search_pickup_points(option=LOCKER, query="x")
		self.assertEqual(row, {"code": HOSTILE, "name": HOSTILE, "address": HOSTILE})

	def test_the_storefront_script_builds_no_markup(self):
		import os
		import re

		path = os.path.join(os.path.dirname(cart_module.__file__), "..", "public", "js", "storefront.js")
		with open(path) as handle:
			source = handle.read()
		for sink in (
			"innerHTML",
			"outerHTML",
			"insertAdjacentHTML",
			"document.write",
			"createContextualFragment",
		):
			self.assertNotIn(sink, source, sink)
		self.assertIsNone(re.search(r"`[^`]*<[a-zA-Z/!]", source), "an HTML template string")
