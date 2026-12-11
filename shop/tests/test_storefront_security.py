"""Guest storefront endpoints refuse typed-wrong input and unpublished data (framework#424)."""

import frappe
from frappe.tests import IntegrationTestCase

from shop.storefront import cart, catalog, checkout, orders, page_data, returns, reviews
from shop.tests.demo_data import uses_demo_data
from shop.tests.own_delivery import own_delivery

BUYER = {"email": "sec-buyer@example.com", "full_name": "Sec Buyer"}
ADDRESS = {
	"address_line1": "9 Secure Road",
	"city": "Bengaluru",
	"state": "Karnataka",
	"country": "India",
	"pincode": "560001",
}


@uses_demo_data
class TestStorefrontSecurity(IntegrationTestCase):
	def setUp(self):
		own_delivery(self)
		frappe.db.delete("Shop Cart")
		if hasattr(frappe.local, "request"):
			del frappe.local.request
		self.addCleanup(frappe.set_user, "Administrator")

	def placed_order(self):
		cart.add_item("SHOP-DEMO-003")
		order = checkout.place_order(customer=BUYER, address=ADDRESS)["sales_order"]
		token = frappe.db.get_value("Shop Cart", {"sales_order": order}, "token")
		return order, token

	def test_can_view_refuses_a_list_token(self):
		order, _token = self.placed_order()
		frappe.set_user("Guest")
		self.assertFalse(orders.can_view(order, ["like", "%"]))
		self.assertFalse(orders.can_view(order, {"like": "%"}))

	def test_can_view_refuses_a_list_name(self):
		order, token = self.placed_order()
		frappe.set_user("Guest")
		self.assertFalse(orders.can_view([order], token))

	def test_can_view_accepts_the_real_token(self):
		order, token = self.placed_order()
		frappe.set_user("Guest")
		self.assertTrue(orders.can_view(order, token))

	def test_order_confirmation_with_a_list_token_is_refused(self):
		order, _token = self.placed_order()
		frappe.set_user("Guest")
		frappe.form_dict.update({"order_id": order, "token": ["like", "%"]})
		self.addCleanup(frappe.form_dict.pop, "order_id", None)
		self.addCleanup(frappe.form_dict.pop, "token", None)
		with self.assertRaises(frappe.PermissionError):
			page_data.order_confirmation()

	def test_list_page_args_do_not_break_the_listing(self):
		for key in ("search", "collection", "sort", "price", "page"):
			frappe.form_dict[key] = ["x"]
			self.addCleanup(frappe.form_dict.pop, key, None)
		self.assertIn("products", page_data.listing())

	def test_get_reviews_refuses_an_unpublished_product(self):
		name = frappe.db.get_value("Shop Product", {"slug": "ceramic-mug"})
		frappe.db.set_value("Shop Product", name, "published", 0)  # rolled back with the test
		with self.assertRaises(frappe.DoesNotExistError):
			reviews.get_reviews(name)

	def test_return_quantity_must_be_positive(self):
		order, _token = self.placed_order()
		for qty in (0, -1):
			with self.assertRaises(frappe.ValidationError):
				returns.validate_item(frappe.get_doc("Sales Order", order), "SHOP-DEMO-003", qty)

	def test_return_request_refuses_zero_and_negative_qty(self):
		from shop.api import fulfillment as fulfillment_api
		from shop.fulfillment import service

		order, token = self.placed_order()
		name = service.send(order, "manual")
		fulfillment_api.mark_shipped(name, carrier="Delhivery", tracking_number="SEC-1")
		for qty in (0, -1):
			with self.assertRaises(frappe.ValidationError):
				returns.create_request(
					order=order,
					item_code="SHOP-DEMO-003",
					request_type="Return",
					reason="x",
					qty=qty,
					token=token,
				)
		self.assertFalse(frappe.db.exists("Shop Return Request", {"sales_order": order}))

	def test_find_address_ignores_list_values(self):
		order, _token = self.placed_order()
		party = frappe.db.get_value("Sales Order", order, "customer")
		self.assertTrue(checkout.find_address(party, ADDRESS))
		hostile = {key: ["like", "%"] for key in ADDRESS}
		self.assertIsNone(checkout.find_address(party, hostile))
		self.assertIsNone(checkout.find_address(party, {**ADDRESS, "city": ["like", "%"]}))

	def test_get_products_decorates_only_the_page(self):
		seen = []
		original = catalog.decorate
		catalog.decorate = lambda products: (seen.append(len(products)), original(products))[1]
		self.addCleanup(setattr, catalog, "decorate", original)
		catalog.query_products(limit=1)
		self.assertEqual(seen, [1])

	def test_guest_endpoints_are_rate_limited(self):
		from types import SimpleNamespace

		from shop.storefront import product

		# A request object makes the limiter act; a per-run address keeps counters from colliding.
		frappe.local.request = SimpleNamespace(method="POST", cookies={})
		self.addCleanup(lambda: hasattr(frappe.local, "request") and delattr(frappe.local, "request"))
		previous_ip = getattr(frappe.local, "request_ip", None)
		self.addCleanup(setattr, frappe.local, "request_ip", previous_ip)
		frappe.local.request_ip = f"198.51.100.{frappe.generate_hash(length=12)}"
		calls = {
			"clear": (cart.clear, 60, {}),
			"remove_coupon": (cart.remove_coupon, 60, {}),
			"get_products": (catalog.get_products, 120, {}),
			"home": (page_data.home, 60, {}),
			"listing": (page_data.listing, 60, {}),
			"collection_page": (page_data.collection_page, 60, {}),
			"product_page": (page_data.product_page, 60, {}),
			"get_product": (product.get_product, 120, {"slug": "ceramic-mug"}),
			"create_request": (
				returns.create_request,
				10,
				{"order": "none", "item_code": "x", "request_type": "Return", "reason": "x"},
			),
		}
		for label, (fn, limit, kwargs) in calls.items():
			with self.subTest(label):
				for _attempt in range(limit):
					try:
						fn(**kwargs)
					except frappe.RateLimitExceededError:
						self.fail(f"{label} limited before {limit} calls")
					except (frappe.ValidationError, frappe.DoesNotExistError, frappe.PermissionError):
						pass  # the call's own business outcome is not under test
				with self.assertRaises(frappe.RateLimitExceededError):
					fn(**kwargs)
