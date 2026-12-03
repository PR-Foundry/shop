import re
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from shop.agent import chat, tools
from shop.agent import setup as agent_setup
from shop.tests.demo_data import uses_demo_data

SHOP_ROOT = Path(__file__).resolve().parents[1]
MUST_WRITE = {
	"add_product",
	"update_product",
	"add_product_with_options",
	"update_variant",
	"set_stock",
	"mark_order_paid",
	"fulfill_order",
	"cancel_order",
	"delete_review",
	"create_discount",
	"set_discount_enabled",
	"update_store_settings",
	"load_sample_catalog",
	"send_to_fulfillment",
	"record_shipment",
}


def tool_source() -> str:
	return (SHOP_ROOT / "agent" / "tools.py").read_text()


def decorator_calls() -> dict[str, str]:
	"""Each tool's decorator line, by function name, read from the source."""
	found = {}
	lines = tool_source().splitlines()
	for index, line in enumerate(lines):
		if line.startswith("@agent_tool("):
			found[re.match(r"def (\w+)", lines[index + 1]).group(1)] = line
	return found


def tool_names() -> list[str]:
	return re.findall(r"^def ([a-z]\w*)", tool_source(), re.M)


@uses_demo_data
class TestAgentTools(IntegrationTestCase):
	def test_no_flow_import_anywhere(self):
		hits = [
			f"{path}: {line.strip()}"
			for path in SHOP_ROOT.rglob("*.py")
			if path != Path(__file__)
			for line in path.read_text().splitlines()
			if re.match(r"\s*(from flow\b|import flow\b)", line)
		]
		self.assertEqual(hits, [])

	def test_tools_register_with_agent_commerce(self):
		if "agent_commerce" not in frappe.get_installed_apps():
			self.skipTest("agent_commerce is not installed")
		from agent_commerce import registry

		registry.load_tools()
		ours = {
			name: spec for name, spec in registry.REGISTRY.items() if spec.fn.__module__ == "shop.agent.tools"
		}
		self.assertEqual(len(ours), 32)
		self.assertEqual(set(ours), set(tool_names()))

	def test_every_write_tool_is_staff_only_and_titled(self):
		decorators = decorator_calls()
		self.assertEqual(set(decorators), set(tool_names()))
		writes = {name for name, call in decorators.items() if "writes=True" in call}
		self.assertEqual(writes, MUST_WRITE)
		for name, call in decorators.items():
			self.assertIn('audiences={"staff"}', call, f"{name} must be for staff only")
			if name in writes:
				self.assertRegex(call, r'title="[^"]{3,}"', f"{name} needs a plain title")

	def test_tools_call_shop_api_only(self):
		source = (SHOP_ROOT / "agent" / "tools.py").read_text()
		for forbidden in (".save(", ".insert(", "frappe.db.set_value", "frappe.db.sql"):
			self.assertNotIn(forbidden, source)

	def test_status_when_agent_commerce_absent(self):
		without = [app for app in frappe.get_installed_apps() if app != "agent_commerce"]
		with patch("frappe.get_installed_apps", return_value=without):
			status = agent_setup.get_agent_status()
		self.assertEqual(status, {"installed": False, "ready": False, "reason": "not_installed"})

	def test_chat_endpoints_say_so_when_agent_commerce_absent(self):
		without = [app for app in frappe.get_installed_apps() if app != "agent_commerce"]
		calls = {
			"send": ("hello",),
			"approve": ("A",),
			"reject": ("A",),
			"approve_all": ("B",),
			"get_session": ("C",),
			"list_sessions": (),
		}
		with patch("frappe.get_installed_apps", return_value=without):
			for name, args in calls.items():
				with self.assertRaises(frappe.ValidationError, msg=name) as caught:
					getattr(chat, name)(*args)
				self.assertIn("isn't installed", str(caught.exception))

	def test_chat_endpoints_check_manager_first(self):
		calls = {
			"send": ("hello",),
			"approve": ("A",),
			"reject": ("A",),
			"approve_all": ("B",),
			"get_session": ("C",),
			"list_sessions": (),
		}
		with (
			patch("shop.agent.chat.only_managers", side_effect=frappe.PermissionError),
			patch("shop.agent.chat.delegate") as delegate,
		):
			for name, args in calls.items():
				with self.assertRaises(frappe.PermissionError, msg=name):
					getattr(chat, name)(*args)
		delegate.assert_not_called()

	def test_chat_endpoints_delegate_with_the_pages_names(self):
		expected = {
			"send": ("send", {"message": "hi", "conversation": "S"}),
			"approve": ("approve", {"action": "A"}),
			"reject": ("reject", {"action": "A"}),
			"approve_all": ("approve_all", {"batch": "B"}),
			"get_session": ("get_conversation", {"conversation": "S"}),
			"list_sessions": ("list_conversations", {}),
		}
		args = {
			"send": ("hi", "S"),
			"approve": ("A",),
			"reject": ("A",),
			"approve_all": ("B",),
			"get_session": ("S",),
			"list_sessions": (),
		}
		for name, (target, kwargs) in expected.items():
			with patch("shop.agent.chat.only_managers"), patch("shop.agent.chat.delegate") as delegate:
				getattr(chat, name)(*args[name])
			delegate.assert_called_once_with(target, **kwargs)
		self.assertFalse(hasattr(chat, "answer"))
		self.assertFalse(hasattr(chat, "stop"))

	def test_read_tools_return_live_data(self):
		overview = tools.store_overview()
		self.assertIn("performance", overview)
		self.assertIn("today", overview)
		listing = tools.list_products(search="mug")
		self.assertTrue(listing["products"])
		detail = tools.product_details(product=listing["products"][0]["name"])
		self.assertTrue(detail["product_name"])
		self.assertTrue(tools.stock_levels(low_only=True)["total"] >= 0)
		self.assertIsInstance(tools.list_discounts(), list)
		self.assertIn("enable_cod", tools.store_settings())
		self.assertTrue(tools.setup_progress())

	def test_tool_arguments_are_validated(self):
		with self.assertRaises(Exception):
			tools.set_stock(item_code="SHOP-DEMO-003", qty="not a number")

	def test_update_product_preserves_untouched_fields(self):
		before = tools.product_details(product="ceramic-mug")
		tools.update_product(product="ceramic-mug", short_description="Temporary copy for tests")
		after = tools.product_details(product="ceramic-mug")
		self.assertEqual(after["short_description"], "Temporary copy for tests")
		self.assertEqual(after["price"], before["price"])
		self.assertEqual(after["compare_at_price"], before["compare_at_price"])
		self.assertEqual(len(after["images"]), len(before["images"]))
		tools.update_product(product="ceramic-mug", short_description=before["short_description"])
