# Hooks and contracts other apps can use

PR-Foundry fork additions (PR-Foundry/framework#388). Upstream Shop has neither.

## `shop_cart_extra_lines`: lines charged with the cart's products

Some apps charge a line of their own whenever a product is sold. returnables, for
example, adds a container deposit to every sales document that sells a product in a
returnable jar. Without this hook the deposit appeared only on the Sales Order, so the
shopper paid more than the cart showed.

Register a function in your app's `hooks.py`:

```python
shop_cart_extra_lines = ["my_app.shop_cart.cart_extra_lines"]
```

Shop calls it with keyword arguments:

| Argument | Value |
|---|---|
| `products` | the cart's product lines, `[{"item_code": str, "qty": float}, ...]` (a copy) |
| `company` | `Shop Settings.company` |
| `price_list` | `Shop Settings.price_list` |

It returns a list of `{"item_code": str, "qty": float > 0, "rate": number}`, or an
empty list. A line missing `item_code` or `rate`, or with `qty <= 0`, or a provider
that raises, refuses the cart with a plain `ValidationError`: a silent zero would
undercharge the order. The Error Log (title "Shop extra cart line refused") names the
hook and the cart's products, so an operator can unpublish the product that triggers
it.

What Shop does with the lines:

- `cart_payload` lists them under `extra_lines` (with `item_name`, `amount` and the
  formatted figures), reports their sum as `extra_total`, and adds it to `total`.
  `subtotal` stays the products alone.
- `create_sales_order` appends them to the Sales Order exactly as returned (item, qty,
  rate). Shop prices nothing itself.
- They never count towards free shipping, on the cart or the order.
- A coupon is computed on the products alone in the cart. On the order it is booked as
  a Grand Total `discount_amount`, and ERPNext spreads it over the other rows only when
  the extra line's item is registered with ERPNext's `erpnext_discount_exempt_items`
  hook (PR-Foundry erpnext fork patch, framework#394). The same hook keeps ERPNext
  Pricing Rules off that row. returnables registers its deposit items, so a deposit is
  never discounted on the cart or the order. **An extra line whose item is not
  registered is discounted on the order**: register it, or the cart and the order
  disagree on where the discount lands.

Your app must compute the lines with the same code that charges them on the Sales
Order, so the cart total equals the order total. If your app also reconciles its lines
in a `doc_events` handler, that handler must leave a line that is already right alone.
returnables' `returnables.shop_cart.cart_extra_lines` does both: it runs its own
`sync_deposit_lines` on an unsaved Sales Order built from the cart.

The function runs on every cart read, as the shopper (often Guest), with no
elevation. Read with `frappe.db` or `frappe.get_all`, and write nothing.

## `frappe.flags.shop_shopper`: who is really checking out

Checkout runs as the shopper. Only two writes run as Administrator inside
`shop.storefront.checkout.elevated()`: the Sales Order insert and submit, and the
Payment Request. ERPNext checks Account, Item and Payment Request permissions there
that no shopper role holds.

Inside that block `frappe.session.user` is `Administrator`. So that an app's rules
still see the real person, Shop sets:

- `frappe.flags.shop_shopper`: the shopper's user id, or `"Guest"`. It is unset
  outside an elevation. `shop.storefront.checkout.shopper()` reads it.
- `frappe.session.data`: a copy of the shopper's, so `user_type` is kept for a
  signed-in shopper. A guest session has no `user_type`, so read the flag first.

A rule that asks "is this person staff?" must check the flag before the session user.
returnables' `_is_staff_session` does.
