"""Opt a test class in to Shop's demo catalogue (framework#393).

`before_tests` writes demo data only on an explicit opt-in, so a test run never leaves
demo Items and stock on a real site. A class that needs the catalogue decorates itself
with `@uses_demo_data`: the flag is set for the class's run only, the demo rows are
written inside the test transaction, and class cleanup rolls them back.
"""

import frappe


def uses_demo_data(cls):
	original = cls.setUpClass.__func__

	def setUpClass(klass):
		original(klass)
		klass.addClassCleanup(frappe.clear_cache)
		klass.addClassCleanup(frappe.db.rollback)
		frappe.flags.shop_demo_data = True
		klass.addClassCleanup(frappe.flags.pop, "shop_demo_data", None)
		from shop.install import before_tests

		before_tests()

	cls.setUpClass = classmethod(setUpClass)
	return cls
