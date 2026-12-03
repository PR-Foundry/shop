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

		with (
			patch("frappe.get_installed_apps", return_value=with_ac),
			patch("frappe.get_attr", return_value=lambda: reported) as get_attr,
		):
			status = get_agent_status()

		get_attr.assert_called_once_with("agent_commerce.api.status")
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
