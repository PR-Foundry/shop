"""Shop never overrides a site's own choices on install or migrate (framework#393)."""

import json
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from shop import install


class TestSiteDefaults(IntegrationTestCase):
	def setUp(self):
		self.created = []
		self.saved_home = frappe.db.get_single_value("Builder Settings", "home_page")
		self.saved_signup = frappe.db.get_single_value("Website Settings", "disable_signup")
		self.saved_theme = frappe.db.get_single_value("Shop Settings", "active_theme")
		# Start as a site that Shop has not themed yet. Existing live pages stay in place,
		# so they count as the site's own; everything is rolled back in tearDown.
		settings = frappe.get_doc("Shop Settings")
		settings.theme_pages = []
		settings.active_theme = None
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.db.rollback()
		# Belt and braces for anything the code under test committed.
		for name in self.created:
			if frappe.db.exists("Builder Page", name):
				frappe.delete_doc("Builder Page", name, force=True, ignore_permissions=True)
		frappe.db.set_single_value("Builder Settings", "home_page", self.saved_home)
		frappe.db.set_single_value("Website Settings", "disable_signup", self.saved_signup)
		frappe.db.commit()

	def site_page(self, route):
		page = frappe.get_doc(
			{"doctype": "Builder Page", "page_title": f"Site {route}", "route": route, "published": 1}
		).insert(ignore_permissions=True)
		self.created.append(page.name)
		return page.name

	def published_by_route(self):
		routes = {}
		for page in frappe.get_all(
			"Builder Page", filters={"published": 1, "is_template": 0}, fields=["name", "route"]
		):
			routes.setdefault(page.route, set()).add(page.name)
		return routes

	def run_install_and_migrate(self):
		# The template sync and agent sync are unrelated to what is under test and write
		# elsewhere; the theme, home page and sign-up steps run for real.
		with (
			mock.patch.object(install, "sync_templates"),
			mock.patch.object(install, "sync_agent"),
		):
			install.after_install()
			install.after_migrate()

	def test_install_and_migrate_leave_existing_home_page_and_routes_alone(self):
		frappe.db.set_single_value("Builder Settings", "home_page", "landing")
		self.site_page("about")
		self.site_page("home")
		before = self.published_by_route()

		self.run_install_and_migrate()

		self.assertEqual(frappe.db.get_single_value("Builder Settings", "home_page"), "landing")
		after = self.published_by_route()
		self.assertEqual(after["about"], before["about"], "/about was taken over")
		self.assertEqual(after["home"], before["home"], "/home was taken over")

	def test_migrate_never_applies_a_theme(self):
		with (
			mock.patch.object(install, "sync_templates"),
			mock.patch.object(install, "sync_agent"),
		):
			install.after_migrate()

		self.assertFalse(frappe.db.get_single_value("Shop Settings", "active_theme"))
		self.assertEqual(frappe.get_doc("Shop Settings").theme_pages, [])

	def test_empty_home_page_is_filled_only_when_shop_published_home(self):
		from shop.themes import ensure_default_theme, route_owner

		frappe.db.set_single_value("Builder Settings", "home_page", "")
		taken = bool(route_owner("home"))

		ensure_default_theme()

		expected = "" if taken else "home"
		self.assertEqual(frappe.db.get_single_value("Builder Settings", "home_page") or "", expected)

	def test_theme_apply_keeps_a_home_page_the_site_already_set(self):
		from shop.themes import ensure_default_theme

		# Free the /home route (rolled back in tearDown) so Shop does publish its own home
		# page and the only thing protecting "landing" is the home_page guard.
		frappe.db.set_value(
			"Builder Page", {"route": "home", "is_template": 0}, "published", 0, update_modified=False
		)
		frappe.db.set_single_value("Builder Settings", "home_page", "landing")

		ensure_default_theme()

		self.assertTrue(
			any(row.route == "home" for row in frappe.get_doc("Shop Settings").theme_pages),
			"precondition: Shop published its home page",
		)
		self.assertEqual(frappe.db.get_single_value("Builder Settings", "home_page"), "landing")

	def test_migrate_keeps_signup_disabled(self):
		frappe.db.set_single_value("Website Settings", "disable_signup", 1)
		with (
			mock.patch.object(install, "sync_templates"),
			mock.patch.object(install, "sync_agent"),
		):
			install.after_migrate()

		self.assertEqual(int(frappe.db.get_single_value("Website Settings", "disable_signup")), 1)

	def test_install_keeps_signup_disabled(self):
		frappe.db.set_single_value("Website Settings", "disable_signup", 1)
		self.run_install_and_migrate()
		self.assertEqual(int(frappe.db.get_single_value("Website Settings", "disable_signup")), 1)

	def test_cash_on_delivery_defaults_off(self):
		# Read the shipped DocType definition: a site only picks up a changed default on
		# its next migrate, and the definition is what every fresh install gets.
		path = frappe.get_app_path("shop", "shop", "doctype", "shop_settings", "shop_settings.json")
		with open(path) as handle:
			fields = {field["fieldname"]: field for field in json.load(handle)["fields"]}

		self.assertEqual(str(fields["enable_cod"].get("default", "0")), "0")

	def test_before_tests_without_opt_in_writes_no_item(self):
		count = frappe.db.count("Item")
		conf = frappe.conf.pop("shop_demo_data", None)
		with mock.patch.dict("os.environ", {}, clear=False):
			import os

			os.environ.pop("SHOP_DEMO_DATA", None)
			install.before_tests()
		if conf is not None:
			frappe.conf.shop_demo_data = conf

		self.assertEqual(frappe.db.count("Item"), count)
		self.assertFalse(frappe.db.exists("Item", "SHOP-DEMO-001"))

	def test_before_tests_with_opt_in_runs_demo_setup(self):
		with (
			mock.patch.dict("os.environ", {"SHOP_DEMO_DATA": "1"}),
			mock.patch("shop.demo.setup") as demo_setup,
		):
			install.before_tests()

		demo_setup.assert_called_once()
