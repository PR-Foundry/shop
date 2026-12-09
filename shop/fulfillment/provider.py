"""Contract every fulfillment provider implements.

A provider turns an order into a shipment somebody else picks, packs and ships:
a marketplace fulfillment service, a courier aggregator, or a warehouse. Apps
register their own by adding to the `shop_fulfillment_providers` hook.
"""

import frappe
from frappe import _

STATUSES = ("Pending", "Accepted", "Shipped", "Delivered", "Cancelled", "Failed")


class FulfillmentProvider:
	key = ""
	label = ""

	def is_configured(self) -> bool:
		"""Whether credentials are present, so the panel can explain what is missing."""
		return True

	def setup_hint(self) -> str:
		return ""

	def create_shipment(self, order, items: list[dict]) -> dict:
		"""Ask the provider to ship these items.

		Returns at least {"status": one of STATUSES}, plus any of external_id,
		carrier, tracking_number, tracking_url, raw.
		"""
		raise NotImplementedError

	def fetch_status(self, fulfillment) -> dict:
		"""Current state of a shipment, in the same shape as create_shipment."""
		raise NotImplementedError

	def cancel(self, fulfillment) -> dict:
		raise NotImplementedError

	def claims_order(self, order) -> bool:
		"""Whether this order must go to this provider, whatever the store default is.

		PR-Foundry fork patch (PR-Foundry/framework#396): a courier that quoted the
		order at checkout (its Shipping Rule is on the order) books it too.
		"""
		return False


def registry() -> dict:
	"""Every provider available on this site, keyed by its slug.

	Frappe merges dict hooks into {key: [path, ...]}, later apps last."""
	hooks = frappe.get_hooks("shop_fulfillment_providers") or {}
	return {key: paths[-1] if isinstance(paths, list) else paths for key, paths in hooks.items()}


def get_provider(key: str) -> FulfillmentProvider:
	paths = registry()
	if key not in paths:
		frappe.throw(frappe._("Fulfillment provider {0} is not available").format(key))
	return frappe.get_attr(paths[key])()


def available() -> list[dict]:
	entries = []
	for key in sorted(registry()):
		provider = get_provider(key)
		entries.append(
			{
				"key": provider.key or key,
				"label": provider.label or key.title(),
				"configured": provider.is_configured(),
				"hint": provider.setup_hint(),
			}
		)
	return entries


def provider_claiming(order) -> str | None:
	"""The one provider that claims this order, if any (PR-Foundry/framework#396).

	A provider that fails while deciding is passed over so it cannot stop other orders being
	sent (review M5), unless the shopper chose a delivery for this order (a Shipping Rule is on
	it) and no other provider claimed it: then the failed provider may be the one the shopper
	paid, and handing the order to the store default would book the wrong courier. The send
	fails instead and stays unsent, so it can be retried once the provider is back.
	"""
	failed = []
	for key in sorted(registry()):
		# Providers are duck-typed by contract: one without claims_order must not stop the rest.
		try:
			claims = getattr(get_provider(key), "claims_order", None)
			if claims and claims(order):
				return key
		except Exception:
			failed.append(key)
			frappe.log_error(title="Shop fulfilment provider failed to answer claims_order", message=key)
	if failed and order.get("shipping_rule"):
		frappe.throw(
			_(
				"Could not tell which courier this delivery belongs to ({0} did not answer). Try again shortly."
			).format(", ".join(failed))
		)
	return None
