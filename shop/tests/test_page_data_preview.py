"""Product and collection page data render in Builder's editor, where no :slug is set (framework#411).

The live route always carries a slug; the editor renders the page before one is chosen on its
``:slug`` chip, so ``frappe.form_dict.slug`` is missing. The data function must still return a
page (a published record stands in) rather than failing the whole editor preview.
"""

import frappe
from frappe.tests import IntegrationTestCase

from shop.storefront import page_data
from shop.tests.demo_data import uses_demo_data


@uses_demo_data
class TestPageDataPreview(IntegrationTestCase):
	def setUp(self):
		self.saved_form_dict = frappe.local.form_dict
		frappe.local.form_dict = frappe._dict()

	def tearDown(self):
		frappe.local.form_dict = self.saved_form_dict

	def test_product_page_without_a_slug_previews_a_published_product(self):
		data = page_data.product_page()
		self.assertTrue(
			frappe.db.get_value("Shop Product", {"slug": data["product"]["slug"], "published": 1})
		)

	def test_collection_page_without_a_slug_previews_a_published_collection(self):
		data = page_data.collection_page()
		self.assertTrue(
			frappe.db.get_value("Shop Collection", {"slug": data["collection"]["slug"], "published": 1})
		)

	def test_a_slug_on_the_route_is_still_the_one_rendered(self):
		frappe.local.form_dict.slug = "ceramic-mug"
		self.assertEqual(page_data.product_page()["product"]["slug"], "ceramic-mug")

	def test_an_unknown_slug_is_still_not_found(self):
		frappe.local.form_dict.slug = "no-such-product"
		with self.assertRaises(frappe.DoesNotExistError):
			page_data.product_page()
