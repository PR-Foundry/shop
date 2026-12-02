import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, flt, nowdate

from shop.storefront import pricing

CART_COOKIE = "shop_cart_token"
MAX_CART_ITEMS = 50
ABANDON_AFTER_DAYS = 30
DELETE_AFTER_DAYS = 90


@frappe.whitelist(allow_guest=True)
def get_cart() -> dict:
	return cart_payload(resolve_cart())


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=60, seconds=60)
def add_item(item_code: str, qty: float = 1) -> dict:
	shop_product = validate_purchasable(item_code)
	cart = resolve_cart(create=True)
	row = find_row(cart, item_code)
	if row:
		row.qty += max(flt(qty), 1)
	elif len(cart.items) >= MAX_CART_ITEMS:
		frappe.throw(_("Cart is full"))
	else:
		cart.append("items", {"item_code": item_code, "shop_product": shop_product, "qty": max(flt(qty), 1)})
	save_cart(cart)
	return cart_payload(cart)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=60, seconds=60)
def set_qty(item_code: str, qty: float) -> dict:
	cart = resolve_cart()
	if not cart:
		return cart_payload(None)
	row = find_row(cart, item_code)
	if row:
		if flt(qty) > 0:
			row.qty = flt(qty)
		else:
			cart.remove(row)
		save_cart(cart)
	return cart_payload(cart)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=60)
def apply_coupon(code: str) -> dict:
	from shop.storefront import coupons

	cart = resolve_cart()
	if not cart or not cart.items:
		frappe.throw(_("Your cart is empty"))
	refresh_rates(cart)
	coupon = coupons.resolve(code)
	coupons.discount_for(coupon, sum(flt(row.rate) * flt(row.qty) for row in cart.items))
	cart.coupon_code = coupon.name
	cart.save(ignore_permissions=True)
	return cart_payload(cart)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def remove_coupon() -> dict:
	cart = resolve_cart()
	if cart and cart.coupon_code:
		cart.coupon_code = None
		cart.save(ignore_permissions=True)
	return cart_payload(cart)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def clear() -> dict:
	cart = resolve_cart()
	if cart:
		cart.items = []
		save_cart(cart)
	return cart_payload(cart)


def resolve_cart(create: bool = False):
	cart = find_cart()
	if cart or not create:
		return cart
	cart = frappe.new_doc("Shop Cart")
	if not is_guest():
		cart.user = frappe.session.user
	cart.insert(ignore_permissions=True)
	set_cart_cookie(cart)
	return cart


def find_cart():
	token = request_token()
	if token:
		name = frappe.db.get_value("Shop Cart", {"token": token, "status": "Active"})
		if name:
			return frappe.get_doc("Shop Cart", name)
	if not is_guest():
		name = frappe.db.get_value(
			"Shop Cart", {"user": frappe.session.user, "status": "Active"}
		)
		if name:
			return frappe.get_doc("Shop Cart", name)
	return None


def save_cart(cart):
	refresh_rates(cart)
	cart.save(ignore_permissions=True)
	set_cart_cookie(cart)


def refresh_rates(cart):
	prices = pricing.get_prices([row.item_code for row in cart.items])
	for row in cart.items:
		row.rate = prices.get(row.item_code, {}).get("rate", 0)


def cart_payload(cart) -> dict:
	if not cart or not cart.items:
		return {
			"items": [],
			"item_count": 0,
			"is_empty": True,
			"subtotal": 0,
			"formatted_subtotal": pricing.format_amount(0),
			"extra_lines": [],
			"extra_total": 0,
			"formatted_extra_total": pricing.format_amount(0),
			"coupon": None,
			"discount": 0,
			"total": 0,
			"formatted_total": pricing.format_amount(0),
		}
	products = product_details(cart)
	items = []
	subtotal = 0.0
	for row in cart.items:
		amount = flt(row.rate) * flt(row.qty)
		subtotal += amount
		items.append(
			{
				"item_code": row.item_code,
				"qty": display_qty(row.qty),
				"rate": row.rate,
				"formatted_rate": pricing.format_amount(row.rate),
				"amount": amount,
				"formatted_amount": pricing.format_amount(amount),
				**products.get(row.shop_product, {}),
			}
		)
	coupon, discount = applied_discount(cart, subtotal)
	shipping = shipping_charge(subtotal - discount)
	extras = []
	extra_total = 0.0
	for line in extra_lines(cart):
		amount = flt(line["rate"]) * flt(line["qty"])
		extra_total += amount
		extras.append(
			{
				**line,
				"qty": display_qty(line["qty"]),
				"formatted_rate": pricing.format_amount(line["rate"]),
				"amount": amount,
				"formatted_amount": pricing.format_amount(amount),
			}
		)
	# Extra lines (deposits) are left out of the coupon and the free-shipping test,
	# as on the order: ERPNext leaves rows registered with erpnext_discount_exempt_items
	# out of the coupon spread and its Pricing Rules (framework#394, docs/hooks.md).
	total = subtotal + extra_total - discount + shipping
	return {
		"items": items,
		"item_count": display_qty(sum(flt(row.qty) for row in cart.items)),
		"is_empty": False,
		"subtotal": subtotal,
		"formatted_subtotal": pricing.format_amount(subtotal),
		"extra_lines": extras,
		"extra_total": extra_total,
		"formatted_extra_total": pricing.format_amount(extra_total),
		"coupon": coupon,
		"discount": discount,
		"formatted_discount": pricing.format_amount(discount),
		"shipping": shipping,
		"formatted_shipping": pricing.format_amount(shipping) if shipping else "Free",
		"total": total,
		"formatted_total": pricing.format_amount(total),
	}


EXTRA_LINES_HOOK = "shop_cart_extra_lines"
EXTRA_LINE_REFUSED = "Shop extra cart line refused"


def extra_lines(cart) -> list[dict]:
	"""Lines other apps charge with the cart's products, such as container deposits.

	PR-Foundry fork patch (PR-Foundry/framework#388); the hook is documented in
	``docs/hooks.md``. Each ``shop_cart_extra_lines`` hook is called with the cart's
	product lines and the Shop company and price list, and returns the lines its
	app will charge on the Sales Order. The cart shows them and counts them in its
	total, and ``create_sales_order`` books them as given, so the shopper pays what
	the cart showed. Shop prices nothing here: each rate is the provider's own.
	"""
	if not cart or not cart.items:
		return []
	settings = frappe.get_cached_doc("Shop Settings")
	products = [{"item_code": row.item_code, "qty": flt(row.qty)} for row in cart.items]
	lines = []
	for path in frappe.get_hooks(EXTRA_LINES_HOOK):
		try:
			provided = frappe.get_attr(path)(
				products=[dict(p) for p in products],
				company=settings.company,
				price_list=settings.price_list,
			)
		except Exception:
			_refuse_extra_lines(f"{path} failed", products, frappe.get_traceback())
		for line in provided or []:
			lines.append(_checked_extra_line(path, line, products))
	return lines


def _checked_extra_line(path: str, line: dict, products: list[dict]) -> dict:
	"""Refuse a malformed line loudly: a silent zero would undercharge the order."""
	item_code = line.get("item_code") if isinstance(line, dict) else None
	qty = flt(line.get("qty")) if item_code else 0
	rate = line.get("rate") if item_code else None
	if not isinstance(item_code, str) or qty <= 0 or rate is None:
		_refuse_extra_lines(f"{path} returned a malformed extra cart line: {line!r}", products)
	return {
		"item_code": item_code,
		"item_name": frappe.get_cached_value("Item", item_code, "item_name") or item_code,
		"qty": qty,
		"rate": flt(rate),
	}


def _refuse_extra_lines(what: str, products: list[dict], traceback: str = ""):
	"""Log for the operator, refuse the shopper plainly.

	A cart whose extra lines cannot be priced cannot show a true total, so it is
	refused rather than shown short. The Error Log names the cart's products, so
	an operator can unpublish the one that triggers it without a deploy; the
	shopper, who may be a guest, sees no internal names.
	"""
	codes = ", ".join(p["item_code"] for p in products)
	# ``message`` replaces frappe.log_error's own traceback, so carry the provider's here.
	message = f"{what}. Cart products: {codes}"
	if traceback:
		message += f"\n\n{traceback}"
	frappe.log_error(title=EXTRA_LINE_REFUSED, message=message)
	frappe.throw(_("Your cart could not be priced. Please try again later."), title=_("Cart unavailable"))


def forget_coupon(cart) -> None:
	"""Drop a coupon that no longer applies. Page renders are read-only requests,
	so the write has to be committed explicitly or the cart keeps a dead code."""
	cart.db_set("coupon_code", None, update_modified=False)
	cart.coupon_code = None
	if frappe.request and frappe.request.method == "GET":
		frappe.db.commit()


def shipping_charge(order_value: float) -> float:
	settings = frappe.get_cached_doc("Shop Settings")
	rate = flt(settings.get("flat_shipping_rate"))
	if not rate or not settings.get("shipping_account"):
		return 0.0
	threshold = flt(settings.get("free_shipping_above"))
	if threshold and order_value >= threshold:
		return 0.0
	return rate


def applied_discount(cart, subtotal: float):
	if not cart.coupon_code:
		return None, 0.0
	from shop.storefront import coupons

	try:
		code = frappe.db.get_value("Coupon Code", cart.coupon_code, "coupon_code")
		coupon = coupons.resolve(code)
		discount = coupons.discount_for(coupon, subtotal)
	except Exception:
		forget_coupon(cart)
		return None, 0.0
	return {"code": coupon.code, "formatted_discount": pricing.format_amount(discount)}, discount


def display_qty(qty: float) -> float | int:
	return int(qty) if qty == int(qty) else qty


def product_details(cart) -> dict:
	names = [row.shop_product for row in cart.items if row.shop_product]
	if not names:
		return {}
	details = {}
	for product in frappe.get_all(
		"Shop Product", filters={"name": ["in", names]}, fields=["name", "product_name", "slug"]
	):
		details[product.name] = {
			"product_name": product.product_name,
			"slug": product.slug,
			"image": first_image(product.name),
		}
	return details


def first_image(shop_product: str) -> str | None:
	return frappe.db.get_value(
		"Shop Product Image", {"parent": shop_product}, "image", order_by="idx asc"
	)


def validate_purchasable(item_code: str) -> str:
	item = frappe.db.get_value(
		"Item", item_code, ["has_variants", "variant_of", "disabled"], as_dict=True
	)
	if not item or item.disabled or item.has_variants:
		frappe.throw(_("Item {0} is not available").format(item_code))
	published_item = item.variant_of or item_code
	shop_product = frappe.db.get_value(
		"Shop Product", {"item": published_item, "published": 1}
	)
	if not shop_product:
		frappe.throw(_("Item {0} is not available").format(item_code))
	return shop_product


def find_row(cart, item_code: str):
	for row in cart.items:
		if row.item_code == item_code:
			return row
	return None


def set_cart_cookie(cart):
	if hasattr(frappe.local, "cookie_manager"):
		frappe.local.cookie_manager.set_cookie(
			CART_COOKIE, cart.token, httponly=True, samesite="Lax"
		)


def request_token() -> str | None:
	if not hasattr(frappe.local, "request") or not frappe.local.request:
		return None
	return frappe.local.request.cookies.get(CART_COOKIE)


def is_guest() -> bool:
	return frappe.session.user in ("Guest", None)


def merge_guest_cart(login_manager=None):
	token = request_token()
	if not token or is_guest():
		return
	name = frappe.db.get_value("Shop Cart", {"token": token, "status": "Active"})
	if not name:
		return
	guest_cart = frappe.get_doc("Shop Cart", name)
	user_cart_name = frappe.db.get_value(
		"Shop Cart",
		{"user": frappe.session.user, "status": "Active", "name": ["!=", name]},
	)
	if not user_cart_name:
		guest_cart.user = frappe.session.user
		guest_cart.save(ignore_permissions=True)
		return
	user_cart = frappe.get_doc("Shop Cart", user_cart_name)
	for row in guest_cart.items:
		existing = find_row(user_cart, row.item_code)
		if existing:
			existing.qty += row.qty
		else:
			user_cart.append(
				"items", {"item_code": row.item_code, "shop_product": row.shop_product, "qty": row.qty}
			)
	save_cart(user_cart)
	guest_cart.delete(ignore_permissions=True)


def cleanup_carts():
	frappe.db.set_value(
		"Shop Cart",
		{"status": "Active", "last_active": ["<", add_days(nowdate(), -ABANDON_AFTER_DAYS)]},
		"status",
		"Abandoned",
		update_modified=False,
	)
	for name in frappe.get_all(
		"Shop Cart",
		filters={"status": "Abandoned", "modified": ["<", add_days(nowdate(), -DELETE_AFTER_DAYS)]},
		pluck="name",
	):
		frappe.delete_doc("Shop Cart", name, ignore_permissions=True, delete_permanently=True)
