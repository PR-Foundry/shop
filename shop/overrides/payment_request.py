import frappe
from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

# ERPNext's settlement set (PR-Foundry/framework#387). Upstream Shop also settled
# on "Verified", which razorpay/paypal send for a subscription verification: that
# is not money received, and ERPNext does not settle on it.
SETTLED_STATUSES = ("Authorized", "Completed")


class ShopPaymentRequest(PaymentRequest):
	def on_payment_authorized(self, status: str | None = None) -> str | None:
		"""Settle through ERPNext, then add Shop's fulfilment and redirect for a Shop order.

		PR-Foundry fork patch (PR-Foundry/framework#387, part of framework#386).
		Upstream Shop replaced this method without calling the parent, so on any
		site with Shop installed ERPNext's settlement (framework#107) was
		re-implemented and its "already paid: second settlement ignored" Error Log
		for a likely double charge (framework#148) was lost. Settlement stays
		ERPNext's; Shop only layers on top of it, and only for an order that came
		from a Shop Cart.
		"""
		# Read before super(): ERPNext's branch on an already-Paid request is the
		# double-charge path, and fulfilment must not be sent a second time on it.
		was_paid = self.status == "Paid"
		self.flags.ignore_permissions = True  # kept from upstream Shop
		redirect_to = super().on_payment_authorized(status)
		if status not in SETTLED_STATUSES or not self._is_shop_order():
			return redirect_to
		if not was_paid:
			from shop.fulfillment.service import auto_send

			auto_send(self.reference_name)
		return self.confirmation_url() or redirect_to

	def _is_shop_order(self) -> bool:
		"""True only for a Sales Order placed through a Shop Cart (not Desk or portal Pay)."""
		return self.reference_doctype == "Sales Order" and bool(
			frappe.db.exists("Shop Cart", {"sales_order": self.reference_name})
		)

	def confirmation_url(self) -> str | None:
		if self.reference_doctype != "Sales Order":
			return None
		token = frappe.db.get_value("Shop Cart", {"sales_order": self.reference_name}, "token")
		if token:
			return f"/order-confirmation/{self.reference_name}?token={token}"
		return "/account/orders"
