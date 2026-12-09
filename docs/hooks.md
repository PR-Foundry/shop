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

## `shop_shipping_quotes`: delivery options and their prices

PR-Foundry fork addition (PR-Foundry/framework#396). Upstream Shop charges only its flat
rate (`flat_shipping_rate`, free above `free_shipping_above`). A courier app quotes its
own options through this hook, and the shopper chooses one at checkout.

Register a function in your app's `hooks.py`:

```python
shop_shipping_quotes = ["my_app.shop_shipping.quotes"]
# Optional, for an option that needs a pickup point (a parcel locker): the search, keyed
# by the option key. The browser names the option, never a Python path.
shop_pickup_point_search = {"my_app:locker": "my_app.shop_shipping.search_pickup_points"}
```

### Which companies a provider serves (optional `serves`)

Not every company on a site uses every provider. Give the quote function a `serves`
attribute to say which Shop companies it serves:

```python
def serves(company: str) -> bool:
    return company_uses_my_courier(company)

quotes.serves = serves
```

Shop asks `serves(Shop Settings.company)` before anything else. A provider that does not
serve the company is treated as **absent**: it is not asked to quote, it does not count
as "a provider prices delivery", and so a company that does not use it behaves exactly
like upstream Shop with no provider (the flat rate, free when unset, no picker and no
Error Log). A provider without `serves` serves every company, as before. A provider that
will not import, or whose `serves` raises, is counted as serving and logged once an hour
("Shop shipping provider failed to answer serves"): the cart still renders, and checkout
fails closed (the quote is refused) rather than giving delivery away. Shop asks once per
request, so `serves` may read the database.

The pickup-point search function is passed `company=` (Shop's company) when it declares
that parameter, so it can return nothing where its provider does not serve. A search
written without it is called as before.

Shop calls the quote function with keyword arguments:

| Argument | Value |
|---|---|
| `products` | the cart's product lines, `[{"item_code": str, "qty": float, "rate": float}, ...]` (a copy) |
| `order_value` | the products less the coupon: the figure Shop's own free-shipping test uses |
| `company`, `currency`, `price_list` | from Shop Settings |
| `address` | the address typed at checkout (`address_line1`, `address_line2`, `city`, `state`, `country`, `pincode`, all optional strings), or `None` |
| `phone` | the shopper's phone **as typed** (`082 123 4567`, `+27 82…`), or `None`: normalise it yourself |
| `pickup_point` | the pickup point the shopper chose, or `None` |

It returns a list of options, or an empty list:

| Key | Meaning |
|---|---|
| `key` | unique and stable, namespaced by your app (`"courier_guy:door"`); when your app also books the delivery, the namespace is its `shop_fulfillment_providers` key (`courier_guy`) |
| `label` | what the shopper reads |
| `amount` | the charge in the order currency, or `None` when this cart or address cannot use it; never `0` for "unavailable" (that reads as free) |
| `message` | why it is unavailable, or a note on the price |
| `needs_pickup_point`, `pickup_point_label` | the shopper must pick a point through `shop_pickup_point_search` before ordering |
| `shipping_rule` | optional: an ERPNext Shipping Rule (Selling) whose `apply` books this charge |
| `order_fields` | optional: values for **custom fields** of Sales Order, set before it is validated |

A malformed option, a duplicate key, a negative amount or a provider that raises
refuses the quote with a plain `ValidationError`; the Error Log ("Shop shipping quote
refused") names the hook and the cart's products. `shipping_rule` and `order_fields`
never reach the browser.

What Shop does with the options:

- **Checkout** (`get_shipping_options`, called from the address step) lists them,
  with Shop's flat rate as `shop:flat` when it is configured. On a site with no
  provider, the page shows no picker and nothing changes. When a choice is required
  and no option comes back at all, the response carries `unavailable` (a plain
  sentence for the shopper) and Shop writes one Error Log ("Shop: no delivery option
  available") per set of providers per hour, never one per request.
- **Placing the order** (`place_order(..., shipping_option, pickup_point,
  shipping_amount)`) quotes again. An option that is gone, unpriced, missing its
  pickup point, or whose price is not the `shipping_amount` the page showed, is
  refused before anything is written. `shop:flat` is held to the same comparison when
  the page sends a figure.
- **On the Sales Order** Shop adds no money arithmetic. With `shipping_rule`, the
  order names that rule and ERPNext's own `calculate_shipping_charges` adds the row
  (your rule's `apply` must charge exactly the quoted amount; your `order_fields`
  tell it what was quoted). Without one, the amount is an Actual charge on
  `Shop Settings.shipping_account`, as the flat rate is. After the draft is inserted,
  and again after it is submitted (submit validates again), Shop checks the booked
  charge equals the quote and refuses the order if not (Error Log "Shop shipping
  charge mismatch"). An `order_fields` key that is not a custom field refuses the quote. The Payment Request is made from the
  order, so it carries the same charge.
- **The cart** shows the flat rate, as upstream. If a provider that serves the company is installed and no
  flat rate is set, it shows "Calculated at checkout" and a choice is required: an
  unset flat rate no longer means free delivery once a courier prices it.
- The choice is recorded on the Shop Cart (`shipping_option`, `shipping_pickup_point`).

A provider that also books the delivery registers a `shop_fulfillment_providers` entry
whose class answers `claims_order(order)` with `True` for its own orders; Shop's
fulfilment then sends those orders to it whatever the store default is. The method is
optional: a provider without it, or one that raises, is passed over (and logged), so it
cannot stop other orders from being sent. The one exception: when nothing claims an order
whose Shipping Rule may be the failed provider's (its option key carries that provider's
namespace, or the order was made outside checkout), the send is refused and can be retried,
rather than booked with the store default.

The checkout page builds every element from data with `textContent` and properties,
never from an HTML string: a label, message or pickup-point name is shown as text
whatever characters it holds.

The function runs on every quote, as the shopper (often Guest), with no elevation.
Read only; write nothing.
