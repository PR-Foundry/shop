"""Shop never overrides a site's own choices on install or migrate (framework#393)."""

import json
import os
import tempfile
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from shop import install


class SiteDefaultsCase(IntegrationTestCase):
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
		frappe.clear_cache()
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

class TestSiteDefaults(SiteDefaultsCase):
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
		frappe.conf.pop("shop_demo_data", None)
		with mock.patch.dict("os.environ", {}, clear=False):
			import os

			os.environ.pop("SHOP_DEMO_DATA", None)
			install.before_tests()

		self.assertEqual(frappe.db.count("Item"), count)
		self.assertFalse(frappe.db.exists("Item", "SHOP-DEMO-001"))

	def test_site_config_key_is_not_an_opt_in(self):
		# A key left in site_config would write demo rows on every later test run.
		with (
			mock.patch.dict(frappe.local.conf, {"shop_demo_data": 1}),
			mock.patch.dict("os.environ", {}, clear=False),
			mock.patch("shop.demo.setup") as demo_setup,
		):
			os.environ.pop("SHOP_DEMO_DATA", None)
			install.before_tests()

		demo_setup.assert_not_called()

	def test_per_run_flag_is_an_opt_in(self):
		with mock.patch("shop.demo.setup") as demo_setup:
			frappe.flags.shop_demo_data = True
			try:
				install.before_tests()
			finally:
				frappe.flags.pop("shop_demo_data", None)

		demo_setup.assert_called_once()

	def test_before_tests_with_opt_in_runs_demo_setup(self):
		with (
			mock.patch.dict("os.environ", {"SHOP_DEMO_DATA": "1"}),
			mock.patch("shop.demo.setup") as demo_setup,
		):
			install.before_tests()

		demo_setup.assert_called_once()


class TestHomePage(SiteDefaultsCase):
	"""set_home_page leaves every site-chosen home page alone (I1)."""

	def settings_with_home(self, published):
		page = frappe.get_doc(
			{"doctype": "Builder Page", "page_title": "Shop home", "route": "shop-home-x", "published": published}
		).insert(ignore_permissions=True)
		self.created.append(page.name)
		settings = frappe.get_doc("Shop Settings")
		settings.append(
			"theme_pages",
			{"template_group": "frappe", "source_page": "x", "page": page.name, "route": "home"},
		)
		return settings

	def clear_homes(self):
		frappe.db.set_single_value("Builder Settings", "home_page", "")
		frappe.db.set_single_value("Website Settings", "home_page", "")
		frappe.db.set_value("Role", {"home_page": ["is", "set"]}, "home_page", "", update_modified=False)

	def test_fills_an_empty_home_page_with_a_published_shop_home(self):
		from shop.themes import set_home_page

		self.clear_homes()
		set_home_page(self.settings_with_home(published=1))
		self.assertEqual(frappe.db.get_single_value("Builder Settings", "home_page"), "home")

	def test_builder_settings_home_page_blocks_it(self):
		from shop.themes import set_home_page

		self.clear_homes()
		frappe.db.set_single_value("Builder Settings", "home_page", "landing")
		set_home_page(self.settings_with_home(published=1))
		self.assertEqual(frappe.db.get_single_value("Builder Settings", "home_page"), "landing")

	def test_website_settings_home_page_blocks_it(self):
		from shop.themes import set_home_page

		self.clear_homes()
		frappe.db.set_single_value("Website Settings", "home_page", "landing")
		set_home_page(self.settings_with_home(published=1))
		self.assertFalse(frappe.db.get_single_value("Builder Settings", "home_page"))

	def test_a_role_home_page_blocks_it(self):
		from shop.themes import set_home_page

		self.clear_homes()
		frappe.db.set_value("Role", "Shop Manager", "home_page", "/app", update_modified=False)
		set_home_page(self.settings_with_home(published=1))
		self.assertFalse(frappe.db.get_single_value("Builder Settings", "home_page"))

	def test_never_points_at_an_unpublished_home(self):
		from shop.themes import set_home_page

		self.clear_homes()
		set_home_page(self.settings_with_home(published=0))
		self.assertFalse(frappe.db.get_single_value("Builder Settings", "home_page"))


class TestRouteOwner(SiteDefaultsCase):
	"""route_owner knows every source that can serve a route (I2, I3)."""

	def free(self, *routes):
		frappe.db.set_value(
			"Builder Page", {"route": ["in", routes], "is_template": 0}, "published", 0, update_modified=False
		)

	def fake_app_www(self, *files):
		root = tempfile.TemporaryDirectory()
		self.addCleanup(root.cleanup)
		for name in files:
			path = os.path.join(root.name, "www", *name.split("/"))
			os.makedirs(os.path.dirname(path), exist_ok=True)
			open(path, "w").close()
		real_path = frappe.get_app_path
		apps = frappe.get_installed_apps()
		patches = (
			mock.patch("frappe.get_installed_apps", return_value=[*apps, "fakeapp"]),
			mock.patch(
				"frappe.get_app_path",
				side_effect=lambda app, *p: os.path.join(root.name, *p) if app == "fakeapp" else real_path(app, *p),
			),
		)
		for patch in patches:
			patch.start()
			self.addCleanup(patch.stop)

	def test_published_builder_page_under_a_dynamic_prefix_blocks_it(self):
		from shop.themes import route_owner

		self.free("product/:slug")
		self.site_page("product/:id")
		self.assertEqual(route_owner("product/:slug"), "a published Builder page")

	def test_dynamic_site_page_blocks_a_literal_route_it_serves(self):
		from shop.themes import route_owner

		self.free("collection/sale")
		self.site_page("collection/:name")
		self.assertEqual(route_owner("collection/sale"), "a published Builder page")

	def test_web_page_under_a_dynamic_prefix_blocks_it(self):
		from shop.themes import route_owner

		self.free("product/:slug")
		frappe.get_doc(
			{"doctype": "Web Page", "title": "Special", "route": "product/special", "published": 1}
		).insert(ignore_permissions=True)
		self.assertEqual(route_owner("product/:slug"), "a Web Page")

	def test_www_folder_of_another_app_blocks_a_dynamic_route(self):
		from shop.themes import route_owner

		self.free("collection/:slug")
		self.fake_app_www("collection/sale.html")
		self.assertEqual(route_owner("collection/:slug"), "a www file in fakeapp")

	def test_website_route_rule_blocks_a_dynamic_route(self):
		from shop.themes import route_owner

		self.free("order-confirmation/:order_id")
		real = frappe.get_hooks

		def hooks(hook=None, *args, **kwargs):
			if hook == "website_route_rules":
				return [{"from_route": "/order-confirmation/<name>", "to_route": "x"}]
			return real(hook, *args, **kwargs)

		with mock.patch("frappe.get_hooks", side_effect=hooks):
			self.assertEqual(route_owner("order-confirmation/:order_id"), "a website route rule")

	def test_fresh_site_does_not_count_frappe_core_about_and_contact(self):
		from shop.themes import route_owner

		self.free("about", "contact")
		with (
			mock.patch("frappe.get_installed_apps", return_value=["frappe", "shop"]),
			mock.patch("frappe.get_hooks", return_value=[]),
		):
			self.assertIsNone(route_owner("about"))
			self.assertIsNone(route_owner("contact"))

	def test_another_apps_www_about_blocks_it(self):
		from shop.themes import route_owner

		self.free("about")
		self.fake_app_www("about.html")
		self.assertEqual(route_owner("about"), "a www file in fakeapp")


class TestSkippedPages(SiteDefaultsCase):
	"""A skipped page is recorded, retried on the next apply and publishable anyway (I3)."""

	def published(self, route):
		return frappe.get_all(
			"Builder Page", filters={"route": route, "published": 1, "is_template": 0}, pluck="name"
		)

	def setUp(self):
		super().setUp()
		frappe.db.set_value(
			"Builder Page", {"route": "about", "is_template": 0}, "published", 0, update_modified=False
		)
		self.owner = self.site_page("about")

	def test_record_skips_replaces_only_its_own_group(self):
		from shop.themes import get_skipped_pages, record_skips, set_skipped_pages

		set_skipped_pages(
			[{"group": "frappe", "route": "old"}, {"group": "other", "route": "keep"}]
		)

		record_skips("frappe", [{"group": "frappe", "route": "new", "reason": "r"}])

		self.assertEqual(sorted(e["route"] for e in get_skipped_pages()), ["keep", "new"])

	def test_taken_route_is_recorded_not_published(self):
		from shop.themes import apply_theme, get_skipped_pages

		apply_theme("frappe")

		self.assertEqual(self.published("about"), [self.owner])
		self.assertIn("about", [entry["route"] for entry in get_skipped_pages()])

	def test_skip_is_retried_once_the_route_is_free(self):
		from shop.themes import apply_theme, get_skipped_pages

		apply_theme("frappe")
		frappe.db.set_value("Builder Page", self.owner, "published", 0)

		apply_theme("frappe")

		self.assertEqual(len(self.published("about")), 1)
		self.assertNotEqual(self.published("about"), [self.owner])
		self.assertNotIn("about", [entry["route"] for entry in get_skipped_pages()])

	def test_publish_anyway_publishes_and_clears_the_skip(self):
		from shop.themes import apply_theme, get_skipped_pages, publish_skipped_page

		apply_theme("frappe")
		publish_skipped_page("about")

		self.assertEqual(len(self.published("about")), 2)
		self.assertNotIn("about", [entry["route"] for entry in get_skipped_pages()])

	def test_publish_anyway_needs_a_shop_manager(self):
		from shop.themes import apply_theme, publish_skipped_page

		apply_theme("frappe")
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			publish_skipped_page("about")

	def test_installer_is_told_which_pages_were_skipped(self):
		from shop.themes import apply_theme

		apply_theme("frappe")
		with mock.patch("shop.install.click.secho") as secho:
			install.report_skipped_pages()

		self.assertTrue(any("/about" in call.args[0] for call in secho.call_args_list))

	def test_after_install_reports_skipped_pages(self):
		with (
			mock.patch.object(install, "sync_templates"),
			mock.patch.object(install, "sync_agent"),
			mock.patch.object(install, "apply_default_theme"),
			mock.patch.object(install, "report_skipped_pages") as report,
		):
			install.after_install()

		report.assert_called_once()

	def test_republish_of_a_tracked_page_checks_the_route_too(self):
		from shop.themes import apply_theme, get_skipped_pages

		frappe.db.set_value("Builder Page", self.owner, "published", 0)
		apply_theme("frappe")
		tracked = frappe.get_doc("Shop Settings").theme_pages
		about_page = next(row.page for row in tracked if row.route == "about")
		frappe.db.set_value("Builder Page", about_page, "published", 0)
		self.owner = self.site_page("about")

		apply_theme("frappe")

		self.assertEqual(self.published("about"), [self.owner])
		self.assertIn("about", [entry["route"] for entry in get_skipped_pages()])
