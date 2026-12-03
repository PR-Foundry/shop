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
			if name == CAN_MANAGE:
				return lambda: True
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
		self.assertEqual(status, {**reported, "can_configure": True})

	def test_can_configure_is_agent_commerces_settings_gate(self):
		"""The page links to Settings → AI assistant only when agent_commerce would let the
		caller save there; with the app absent there is nothing to configure."""
		without = [app for app in frappe.get_installed_apps() if app != "agent_commerce"]
		with patch("frappe.get_installed_apps", return_value=without):
			self.assertFalse(get_agent_status()["can_configure"])

		# Both reasons a shop manager fixes under Settings → AI assistant: a fresh install is
		# "disabled" (enabled starts at 0), so that card needs the link as much as "no_key".
		with_ac = [*frappe.get_installed_apps(), "agent_commerce"]
		real_get_attr = frappe.get_attr
		for reason in ("disabled", "no_key"):
			for allowed in (True, False):

				def get_attr(name, *args, allowed=allowed, reason=reason, **kwargs):
					if name == "agent_commerce.api.status":
						return lambda: {"installed": True, "ready": False, "reason": reason}
					if name == CAN_MANAGE:
						return lambda: allowed
					return real_get_attr(name, *args, **kwargs)

				with (
					patch("frappe.get_installed_apps", return_value=with_ac),
					patch("shop.agent.setup.frappe.get_attr", side_effect=get_attr),
				):
					status = get_agent_status()
				self.assertEqual((status["reason"], status["can_configure"]), (reason, allowed))

	def test_an_agent_commerce_without_the_settings_gate_still_gives_a_reason(self):
		"""Shop ahead of agent_commerce: no desk_permission module means can't configure, and the
		status call still answers with agent_commerce's reason (Task 10 review M3)."""
		with_ac = [*frappe.get_installed_apps(), "agent_commerce"]
		real_get_attr = frappe.get_attr

		def get_attr(name, *args, **kwargs):
			if name == "agent_commerce.api.status":
				return lambda: {"installed": True, "ready": False, "reason": "disabled"}
			if name == CAN_MANAGE:
				raise ModuleNotFoundError("No module named 'agent_commerce.desk_permission'")
			return real_get_attr(name, *args, **kwargs)

		with (
			patch("frappe.get_installed_apps", return_value=with_ac),
			patch("shop.agent.setup.frappe.get_attr", side_effect=get_attr),
		):
			status = get_agent_status()
		self.assertEqual((status["reason"], status["can_configure"]), ("disabled", False))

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
		self.assertTrue(status["can_configure"], "a Shop Manager sets up the shop's AI account")


CAN_MANAGE = "agent_commerce.desk_permission.can_manage_settings"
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
