import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from shop.agent.setup import AGENT_TITLE, get_agent_status


class TestAgentStatus(IntegrationTestCase):
	def test_status_reports_not_installed_without_flow(self):
		without_flow = [app for app in frappe.get_installed_apps() if app != "flow"]

		with patch("frappe.get_installed_apps", return_value=without_flow):
			status = get_agent_status()

		self.assertFalse(status["ready"])
		self.assertEqual(status["reason"], "not_installed")
		self.assertNotIn("/app/flow-model", json.dumps(status))

	def test_status_reports_disabled_when_agent_is_off(self):
		# Flow's doctypes do not exist on every site, so the agent row is stubbed at the
		# two lookups get_agent_status makes; nothing is written to the database.
		with_flow = [*frappe.get_installed_apps(), "flow"]
		agent = frappe._dict(enabled=0, model="Test Model")

		with (
			patch("frappe.get_installed_apps", return_value=with_flow),
			patch("frappe.db.exists", return_value=True) as exists,
			patch("frappe.db.get_value", return_value=agent),
		):
			status = get_agent_status()

		exists.assert_called_with("Flow Agent", AGENT_TITLE)
		self.assertFalse(status["ready"])
		self.assertEqual(status["reason"], "disabled")
