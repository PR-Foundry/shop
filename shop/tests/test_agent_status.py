from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from shop.agent.setup import get_agent_status


class TestAgentStatus(IntegrationTestCase):
	def test_status_reports_not_installed_without_agent_commerce(self):
		without = [app for app in frappe.get_installed_apps() if app != "agent_commerce"]

		with patch("frappe.get_installed_apps", return_value=without):
			status = get_agent_status()

		self.assertEqual(
			{k: status[k] for k in ("installed", "ready", "reason")},
			{"installed": False, "ready": False, "reason": "not_installed"},
		)

	def test_status_merges_what_agent_commerce_reports(self):
		with_ac = [*frappe.get_installed_apps(), "agent_commerce"]
		reported = {"installed": True, "ready": False, "reason": "no_model"}
		real_get_attr = frappe.get_attr

		def get_attr(name, *args, **kwargs):
			# frappe.get_attr is process-wide and Frappe resolves hooks through it during the
			# call, so stub only the lookup Shop makes and let every other name through.
			if name == "agent_commerce.api.status":
				return lambda: reported
			return real_get_attr(name, *args, **kwargs)

		with (
			patch("frappe.get_installed_apps", return_value=with_ac),
			patch("shop.agent.setup.frappe.get_attr", side_effect=get_attr) as spy,
		):
			status = get_agent_status()

		status_lookups = [c for c in spy.call_args_list if c.args[:1] == ("agent_commerce.api.status",)]
		self.assertEqual(len(status_lookups), 1)
		self.assertEqual(status, {**reported, "can_configure": "System Manager" in frappe.get_roles()})

	def test_status_says_who_may_open_support_bot_settings(self):
		without = [app for app in frappe.get_installed_apps() if app != "agent_commerce"]

		with patch("frappe.get_installed_apps", return_value=without):
			with patch("frappe.get_roles", return_value=["Shop Manager"]):
				manager = get_agent_status()
			with patch("frappe.get_roles", return_value=["Shop Manager", "System Manager"]):
				admin = get_agent_status()

		self.assertFalse(manager["can_configure"])
		self.assertTrue(admin["can_configure"])
