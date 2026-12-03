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
		server_time = status.pop("server_time")
		self.assertTrue(server_time)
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

	def test_a_system_manager_without_shop_manager_is_told_why(self):
		"""Shop lets a System Manager in; agent_commerce refuses them with a 403 (final review M1)."""
		if "agent_commerce" not in frappe.get_installed_apps():
			self.skipTest("agent_commerce is not installed")
		frappe.set_user("Administrator")
		user = _make_user(SYSTEM_ONLY, ["System Manager"])
		self.addCleanup(_delete_user, SYSTEM_ONLY)
		self.assertNotIn("Shop Manager", frappe.get_roles(user))

		frappe.set_user(SYSTEM_ONLY)
		try:
			frappe.local.message_log = []
			status = get_agent_status()
			messages = list(frappe.local.message_log)
		finally:
			frappe.set_user("Administrator")

		self.assertEqual(
			{k: status[k] for k in ("installed", "ready", "reason", "can_configure")},
			{"installed": True, "ready": False, "reason": "not_store_manager", "can_configure": True},
		)
		self.assertEqual(messages, [], "the refusal must not reach the page as an error message")

	def test_a_shop_manager_gets_agent_commerces_own_status(self):
		if "agent_commerce" not in frappe.get_installed_apps():
			self.skipTest("agent_commerce is not installed")
		frappe.set_user("Administrator")
		_make_user(SHOP_ONLY, ["Shop Manager"])
		self.addCleanup(_delete_user, SHOP_ONLY)
		frappe.set_user(SHOP_ONLY)
		try:
			status = get_agent_status()
		finally:
			frappe.set_user("Administrator")
		self.assertNotEqual(status["reason"], "not_store_manager")
		self.assertFalse(status["can_configure"])


SYSTEM_ONLY = "agent-status-sysman@example.test"
SHOP_ONLY = "agent-status-shopman@example.test"


def _make_user(email, roles):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Agent Status",
				"send_welcome_email": 0,
				"roles": [{"role": r} for r in roles],
			}
		).insert(ignore_permissions=True)
	return email


def _delete_user(email):
	frappe.set_user("Administrator")
	frappe.db.rollback()
	for contact in frappe.get_all("Contact", filters={"email_id": email}, pluck="name"):
		frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
	if frappe.db.exists("User", email):
		frappe.delete_doc("User", email, force=True, ignore_permissions=True)
	for doctype in ("Drive Settings", "Notification Settings"):
		if frappe.db.table_exists(doctype) and frappe.db.exists(doctype, email):
			frappe.delete_doc(doctype, email, force=True, ignore_permissions=True)
