"""Shop's gateway-account lists read only columns Payment Gateway Account has (framework#409).

Payments made Payment Gateway Account a child table of Payment Gateway: its own
``payment_gateway`` field is gone and the gateway is the row's ``parent``. A site
migrated from before keeps the old column, so a query naming it still runs there and
breaks only on a fresh site. Checking each requested column against the DocType's
meta catches that on any site.
"""

from unittest import mock

import frappe
from frappe.model import default_fields
from frappe.tests import IntegrationTestCase

from shop.api import onboarding, settings

DOCTYPE = "Payment Gateway Account"


def _columns_requested(call) -> list[str]:
	"""The real column of each requested field, dropping any ``as`` alias."""
	fields = call.kwargs.get("fields") or []
	return [field.split(" as ")[0].strip() for field in fields]


class GatewayAccountColumnsCase(IntegrationTestCase):
	def _assert_known_columns(self, run):
		meta = frappe.get_meta(DOCTYPE)
		known = {df.fieldname for df in meta.fields} | set(default_fields) | {"parent"}
		real_get_all = frappe.get_all
		with mock.patch("frappe.get_all", side_effect=real_get_all) as spy:
			rows = run()
		calls = [c for c in spy.call_args_list if c.args and c.args[0] == DOCTYPE]
		self.assertTrue(calls, f"no {DOCTYPE} query was made")
		for call in calls:
			unknown = [c for c in _columns_requested(call) if c not in known]
			self.assertEqual(unknown, [], f"{DOCTYPE} has no column(s) {unknown}")
		return rows

	def test_onboarding_gateway_accounts_names_the_gateway_from_parent(self):
		rows = self._assert_known_columns(onboarding.gateway_accounts)
		for row in rows:
			self.assertEqual(row.payment_gateway, frappe.db.get_value(DOCTYPE, row.name, "parent"))

	def test_settings_payload_reads_only_real_columns(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		with mock.patch.object(frappe, "only_for"):
			self._assert_known_columns(settings.get_settings)
