import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from shop.agent.setup import get_agent_status


class TestAgentStatus(IntegrationTestCase):
	def test_status_without_flow_offers_no_model_link(self):
		# Arrange: a site where the flow app is not installed
		real = frappe.get_installed_apps()
		without_flow = [app for app in real if app != "flow"]

		# Act
		with patch("frappe.get_installed_apps", return_value=without_flow):
			status = get_agent_status()

		# Assert: not ready for the reason "not_installed", and no link to a flow page
		self.assertFalse(status["ready"])
		self.assertEqual(status["reason"], "not_installed")
		self.assertNotIn("/app/flow-model", json.dumps(status))
