"""Builder page scripts may `frappe.call` only methods the apps register (framework#411)."""

import frappe
from builder.utils import execute_script
from frappe.tests import IntegrationTestCase
from frappe.utils.safe_exec import is_safe_exec_enabled


class TestBuilderPageCall(IntegrationTestCase):
	def setUp(self):
		if is_safe_exec_enabled():
			self.skipTest("server scripts enabled: the full safe_exec path is used instead")

	def _run(self, method: str) -> dict:
		data = frappe._dict()
		execute_script(f'result = frappe.call("{method}")\ndata.update(result)', {"data": data}, "page_test")
		return data

	def test_registered_method_returns_data(self):
		data = self._run("shop.storefront.page_data.basic")
		self.assertIn("store", data)

	def test_unregistered_whitelisted_method_is_refused(self):
		with self.assertRaises(frappe.PermissionError):
			self._run("frappe.auth.get_logged_user")

	def test_registered_but_not_whitelisted_is_refused(self):
		hooks = frappe.get_hooks

		def patched(name=None, *a, **kw):
			if name == "builder_page_data_methods":
				return ["shop.storefront.page_data.store_details"]
			return hooks(name, *a, **kw)

		frappe.get_hooks = patched
		try:
			with self.assertRaises(frappe.PermissionError):
				self._run("shop.storefront.page_data.store_details")
		finally:
			frappe.get_hooks = hooks
