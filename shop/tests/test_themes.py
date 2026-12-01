import frappe
from frappe.tests import IntegrationTestCase

from shop.themes import ensure_default_theme


class TestThemes(IntegrationTestCase):
	def setUp(self):
		# Start as a site Shop has not themed. Pages already live stay where they are and
		# count as the site's own; tearDown rolls everything back so the site is left as found.
		settings = frappe.get_doc("Shop Settings")
		settings.theme_pages = []
		settings.active_theme = None
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_cache()

	def test_ensure_default_theme_publishes_lowest_order_theme(self):
		from shop.themes import route_owner, template_pages

		templates = {
			frappe.db.get_value("Builder Page", name, "route"): name for name in template_pages("frappe")
		}
		# Unpublish the site's pages on these routes (rolled back in tearDown) so the theme
		# has room, then expect exactly the routes nothing else serves.
		frappe.db.set_value(
			"Builder Page", {"route": ["in", list(templates)], "is_template": 0}, "published", 0
		)
		free = {route for route in templates if not route_owner(route)}
		self.assertTrue(free, "precondition: at least one theme route is free")

		ensure_default_theme()

		settings = frappe.get_doc("Shop Settings")
		self.assertEqual(settings.active_theme, "frappe")
		live = {row.route for row in settings.theme_pages if frappe.db.get_value("Builder Page", row.page, "published")}
		self.assertEqual(live, free)

	def test_ensure_default_theme_is_a_noop_once_a_theme_is_active(self):
		ensure_default_theme()
		live_pages_before = frappe.get_all("Builder Page", filters={"is_template": 0}, pluck="name")

		ensure_default_theme()

		live_pages_after = frappe.get_all("Builder Page", filters={"is_template": 0}, pluck="name")
		self.assertEqual(sorted(live_pages_before), sorted(live_pages_after))
