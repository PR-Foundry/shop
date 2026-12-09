import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page, type Route } from "@playwright/test";

// PR-Foundry/framework#396. Self-contained: no live site. The checkout page is a stub,
// storefront.js is the real file, and the two checkout endpoints are answered here, so
// this runs anywhere Playwright's Chromium does:
//   cd e2e && npx playwright test tests/checkout-shipping-refresh.spec.ts

const ORIGIN = "http://shop.test";
const SCRIPT = readFileSync(join(__dirname, "..", "..", "shop", "public", "js", "storefront.js"), "utf8");

const PAGE = `<!doctype html><html><body>
<form data-shop="checkout-form">
	<input name="email" value="ada@example.test">
	<input name="full_name" value="Ada Buyer">
	<input name="phone" value="0820000000">
	<input name="address_line1" value="42 Test Lane">
	<input name="city" value="Cape Town">
	<input name="state" value="Western Cape">
	<input name="country" value="South Africa">
	<input name="pincode" value="8001">
	<div><input type="radio" name="payment_method" value="cod" checked></div>
	<div><p>Shipping</p><p>-</p></div>
	<div><p>Total</p><p>-</p></div>
	<button type="submit">Place order</button>
</form>
<p data-shop="error" style="display:none"></p>
<script src="/assets/shop/js/storefront.js"></script>
</body></html>`;

function option(key: string, amount: number) {
	return {
		key,
		label: key,
		amount,
		formatted_amount: `R ${amount.toFixed(2)}`,
		formatted_total: `R ${(100 + amount).toFixed(2)}`,
	};
}

function quote(options: object[]) {
	return { message: { providers: true, options, unavailable: "" } };
}

async function json(route: Route, body: object, status = 200) {
	await route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
}

async function stubPage(page: Page) {
	await page.route(`${ORIGIN}/checkout`, (route) =>
		route.fulfill({ contentType: "text/html", body: PAGE })
	);
	await page.route(`${ORIGIN}/assets/shop/js/storefront.js`, (route) =>
		route.fulfill({ contentType: "application/javascript", body: SCRIPT })
	);
	await page.route(`${ORIGIN}/order-confirmation/**`, (route) =>
		route.fulfill({ contentType: "text/html", body: "<p>confirmed</p>" })
	);
}

function priceChangedRefusal(from: number, to: number) {
	const message = `The delivery price changed from R ${from.toFixed(2)} to R ${to.toFixed(2)}.`;
	return {
		exc_type: "ShippingPriceChanged",
		_server_messages: JSON.stringify([JSON.stringify({ message })]),
	};
}

test.describe("checkout delivery price", () => {
	test("a changed delivery price is re-quoted, the choice kept, so the next attempt goes through", async ({ page }) => {
		await stubPage(page);
		let price = 50;
		await page.route(`${ORIGIN}/api/method/shop.storefront.checkout.get_shipping_options`, (route) =>
			json(route, quote([option("courier", 40), option("economy", price)]))
		);
		const sent: number[] = [];
		await page.route(`${ORIGIN}/api/method/shop.storefront.checkout.place_order`, (route) => {
			const args = route.request().postDataJSON();
			sent.push(args.shipping_amount);
			if (args.shipping_option !== "economy") return json(route, { message: "wrong option" }, 417);
			if (args.shipping_amount !== price) return json(route, priceChangedRefusal(args.shipping_amount, price), 417);
			return json(route, { message: { confirmation_url: "/order-confirmation/SO-1?token=t" } });
		});

		await page.goto(`${ORIGIN}/checkout`);
		await expect(page.locator(".shop-shipping-price").nth(1)).toHaveText("R 50.00");
		await page.locator('input[value="economy"]').check();
		price = 70; // the courier re-prices between the quote and the order

		await page.locator('[type="submit"]').click();
		await expect(page.locator('[data-shop="error"]')).toContainText("R 70.00");
		await expect(page.locator(".shop-shipping-price").nth(1)).toHaveText("R 70.00");
		// the shopper's choice survives the re-quote; it is not reset to the first option
		await expect(page.locator('input[value="economy"]')).toBeChecked();
		await expect(page.locator('[type="submit"]')).toBeEnabled();

		await page.locator('[type="submit"]').click();
		await expect(page).toHaveURL(/order-confirmation/);
		expect(sent).toEqual([50, 70]);
	});

	test("a failed re-quote keeps its own error rather than the price-changed message", async ({ page }) => {
		await stubPage(page);
		let quotes = 0;
		await page.route(`${ORIGIN}/api/method/shop.storefront.checkout.get_shipping_options`, (route) => {
			quotes += 1;
			if (quotes === 1) return json(route, quote([option("courier", 40)]));
			return json(route, { _server_messages: JSON.stringify([JSON.stringify({ message: "The courier did not answer." })]) }, 417);
		});
		await page.route(`${ORIGIN}/api/method/shop.storefront.checkout.place_order`, (route) =>
			json(route, priceChangedRefusal(40, 70), 417)
		);

		await page.goto(`${ORIGIN}/checkout`);
		await expect(page.locator(".shop-shipping-price").first()).toHaveText("R 40.00");
		await page.locator('[type="submit"]').click();
		await expect.poll(() => quotes).toBe(2);
		await expect(page.locator('[data-shop="error"]')).toContainText("The courier did not answer.");
		await expect(page.locator('[data-shop="error"]')).not.toContainText("R 70.00");
	});

	test("a re-quote that fails after the shopper typed again still says the price changed", async ({ page }) => {
		// framework#415: the failed re-quote is stale (a newer quote is running), so it shows
		// nothing of its own; the refusal must still be explained rather than left silent.
		await stubPage(page);
		const pending: Array<() => Promise<void>> = [];
		await page.route(`${ORIGIN}/api/method/shop.storefront.checkout.get_shipping_options`, (route) => {
			if (pending.length === 0) {
				pending.push(async () => undefined);
				return json(route, quote([option("courier", 40)]));
			}
			const failing = pending.length === 1; // the re-quote after the refusal fails
			pending.push(() =>
				failing
					? json(route, { _server_messages: JSON.stringify([JSON.stringify({ message: "The courier did not answer." })]) }, 417)
					: json(route, quote([option("courier", 70)]))
			);
		});
		await page.route(`${ORIGIN}/api/method/shop.storefront.checkout.place_order`, (route) =>
			json(route, priceChangedRefusal(40, 70), 417)
		);

		await page.goto(`${ORIGIN}/checkout`);
		await expect(page.locator(".shop-shipping-price").first()).toHaveText("R 40.00");
		await page.locator('[type="submit"]').click();
		await expect.poll(() => pending.length).toBe(2); // the re-quote after the refusal, held
		await page.locator('[name="pincode"]').fill("7700");
		await page.locator('[name="pincode"]').dispatchEvent("change");
		await expect.poll(() => pending.length).toBe(3); // the shopper's newer quote, held

		await pending[1](); // the re-quote fails, now stale
		await expect(page.locator('[data-shop="error"]')).toContainText("R 70.00");
		await expect(page.locator('[data-shop="error"]')).not.toContainText("The courier did not answer.");
		await pending[2]();
		await expect(page.locator(".shop-shipping-price").first()).toHaveText("R 70.00");
	});

	test("an older quote that answers last does not overwrite a newer one", async ({ page }) => {
		await stubPage(page);
		const pending: Array<() => Promise<void>> = [];
		let calls = 0;
		await page.route(`${ORIGIN}/api/method/shop.storefront.checkout.get_shipping_options`, (route) => {
			calls += 1;
			const amount = calls === 1 ? 50 : 90; // the first (older) quote is held back
			pending.push(() => json(route, quote([option("courier", amount)])));
		});

		await page.goto(`${ORIGIN}/checkout`);
		await expect.poll(() => pending.length).toBe(1);
		await page.locator('[name="pincode"]').fill("7700");
		await page.locator('[name="pincode"]').dispatchEvent("change");
		await expect.poll(() => pending.length).toBe(2);

		await pending[1]();
		await expect(page.locator(".shop-shipping-price").first()).toHaveText("R 90.00");
		await pending[0]();
		await page.waitForTimeout(200);
		await expect(page.locator(".shop-shipping-price").first()).toHaveText("R 90.00");
	});
});
