"""Give a checkout test its own delivery setup and its own Shop Settings (framework#396).

A test that places an order must not depend on how the site delivers. With a shipping-quote
provider that serves the Shop company (za_courier_guy on a South African site) and no flat
rate, Shop requires a delivery choice, so a test written for upstream Shop fails with
"Choose a delivery option." With a flat rate set on the site, totals move. Either way the
result depended on the site.

``own_delivery(case)`` makes the test independent of both:

- no shipping-quote provider serves the Shop company for the test (upstream Shop);
- the flat rate is the one the test asks for (none by default: free delivery);
- nothing commits during the test, and its writes roll back to a savepoint;
- every Shop Settings field these tests touch is snapshotted and restored (STANDARD 5.5).
  A ``set_single_value`` on Shop Settings once leaked into the dev site; the restore is the
  second line of defence after the rollback.

Call it first in ``setUp``, before any write (``frappe.db.delete("Shop Cart")`` included).
"""

from unittest.mock import patch

import frappe

SAVEPOINT = "shop_own_delivery"

# Every Shop Settings field a Shop test writes, directly or through demo.setup().
SHOP_SETTINGS_FIELDS = (
	"company",
	"currency",
	"price_list",
	"default_warehouse",
	"payment_gateway_account",
	"flat_shipping_rate",
	"shipping_account",
	"free_shipping_above",
	"enable_cod",
	"allow_out_of_stock",
	"tax_template",
	"prices_include_tax",
	"auto_send_to_fulfillment",
	"fulfillment_provider",
)


def isolate_shop_settings(case, fields=SHOP_SETTINGS_FIELDS) -> dict:
	"""Snapshot the fields now and restore them when the test ends (after its rollback)."""
	snapshot = {field: frappe.db.get_single_value("Shop Settings", field) for field in fields}

	def restore():
		changed = {
			field: value
			for field, value in snapshot.items()
			if frappe.db.get_single_value("Shop Settings", field) != value
		}
		if changed:
			frappe.db.set_single_value("Shop Settings", changed)
		frappe.clear_document_cache("Shop Settings", "Shop Settings")

	case.addCleanup(restore)
	return snapshot


def own_delivery(case, flat_rate: float = 0, shipping_account: str | None = None, free_above: float = 0) -> None:
	"""This test's delivery: no provider, and the flat rate given (none by default)."""
	# Cleanups run last in, first out: the rollback, then the restore, then the commit patch.
	commit = patch("frappe.db.commit")
	commit.start()
	case.addCleanup(commit.stop)
	isolate_shop_settings(case)
	frappe.db.savepoint(SAVEPOINT)
	case.addCleanup(frappe.db.rollback, save_point=SAVEPOINT)

	providers = patch("shop.storefront.cart.serving_providers", return_value=[])
	providers.start()
	case.addCleanup(providers.stop)

	frappe.db.set_single_value(
		"Shop Settings",
		{
			"flat_shipping_rate": flat_rate,
			"shipping_account": shipping_account,
			"free_shipping_above": free_above,
		},
	)
	frappe.clear_document_cache("Shop Settings", "Shop Settings")
