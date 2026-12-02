"""Opt a test class in to Shop's demo catalogue (framework#393, framework#396).

`before_tests` writes demo data only on an explicit opt-in, so a test run never leaves
demo Items and stock on a real site. A class that needs the catalogue decorates itself
with `@uses_demo_data`: the flag is set for the class's run only, the demo rows are
written inside the test transaction, and class cleanup rolls them back.

The rollback alone is not enough (framework#396): code under test can commit partway
through (a gateway checkout commits inside PayFast's checkout request), and then the
whole demo set (items, prices, products, reviews, collections, stock entries, the
WELCOME10 coupon and its Grand Total Pricing Rule) is permanent. So after the rollback,
if the class created the demo and any of it survived, `shop.demo.teardown()` removes it
and that is committed. A demo the site already had before the class is left alone.
"""

import frappe


def demo_present() -> bool:
	"""Whether a live demo catalogue is on the site (its products or its coupon).

	Disabled SHOP-DEMO Items that teardown could not delete (still linked) do not count:
	they are what a removed demo leaves behind.
	"""
	from shop.demo import COUPON_CODE, COUPON_RULE_TITLE, DEMO_PREFIX

	return bool(
		frappe.db.exists("Shop Product", {"item": ["like", f"{DEMO_PREFIX}%"]})
		or frappe.db.exists("Item", {"item_code": ["like", f"{DEMO_PREFIX}%"], "disabled": 0})
		or frappe.db.exists("Coupon Code", {"coupon_code": COUPON_CODE})
		or frappe.db.exists("Pricing Rule", {"title": COUPON_RULE_TITLE})
	)


def remove_committed_demo(site_had_demo: bool) -> None:
	"""After the class rollback: remove a demo this class created that a commit kept."""
	if site_had_demo or not demo_present():
		return
	from shop.demo import teardown

	teardown()
	frappe.db.commit()


def uses_demo_data(cls):
	original = cls.setUpClass.__func__

	def setUpClass(klass):
		original(klass)
		site_had_demo = demo_present()
		klass.addClassCleanup(frappe.clear_cache)
		# Class cleanups run last in, first out: the flag, the rollback, then this.
		klass.addClassCleanup(remove_committed_demo, site_had_demo)
		klass.addClassCleanup(frappe.db.rollback)
		frappe.flags.shop_demo_data = True
		klass.addClassCleanup(frappe.flags.pop, "shop_demo_data", None)
		from shop.install import before_tests

		before_tests()

	cls.setUpClass = classmethod(setUpClass)
	return cls
