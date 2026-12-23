import assert from "node:assert/strict";
import fs from "node:fs";
import { chromium, expect } from "@playwright/test";

const edge = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const executablePath = process.env.BROWSER_EXECUTABLE || (fs.existsSync(edge) ? edge : undefined);
const browser = await chromium.launch({ headless: true, executablePath });
try {
  const context = await browser.newContext();
  await context.addInitScript(() => localStorage.setItem("sss_access_token", "browser-only-test-token"));
  const addressId = "10000000-0000-0000-0000-000000000001";
  const variantId = "20000000-0000-0000-0000-000000000001";
  const orderId = "30000000-0000-0000-0000-000000000001";
  const attempts = [];
  let cartEmpty = false;
  let cartReads = 0;
  let failFirst = true;
  const item = { id: variantId, variantId, productId: variantId, productName: "Checkout regression", sku: "QA-1", quantity: 1, price: 100000, unitPrice: 100000, lineTotal: 100000, valid: true };
  await context.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const envelope = (data, status = 200) => route.fulfill({ status, json: { success: true, data } });
    if (url.pathname === "/api/v1/orders" && request.method() === "POST") {
      attempts.push(request.postDataJSON());
      if (failFirst) { failFirst = false; return route.abort("failed"); }
      cartEmpty = true;
      return envelope({ id: orderId, orderCode: "QA-ORDER", orderStatus: "PENDING_CONFIRMATION", paymentStatus: "UNPAID", paymentMethod: "COD", total: 100000 }, 201);
    }
    if (url.pathname === "/api/v1/checkout/preview") return envelope({ items: [item], subtotal: 100000, discountAmount: 0, shippingFee: 0, totalAmount: 100000, canCheckout: true });
    // Every other mutation is blocked: this test must never write shop data.
    if (!["GET", "HEAD", "OPTIONS"].includes(request.method())) return route.abort("blockedbyclient");
    if (url.pathname.endsWith("/addresses")) return envelope([{ id: addressId, receiverName: "Browser Test", phone: "0900000000", province: "HCM", ward: "Test", addressLine: "Test only", isDefault: true }]);
    if (url.pathname === "/api/v1/users/me" || url.pathname === "/api/v1/me") return envelope({ id: addressId, fullName: "Browser Test", email: "test@example.invalid", role: "CUSTOMER", status: "ACTIVE" });
    if (url.pathname === "/api/v1/cart") { cartReads++; return envelope({ id: addressId, items: cartEmpty ? [] : [item], subtotal: cartEmpty ? 0 : 100000 }); }
    if (url.pathname === "/api/v1/wishlist") return envelope({ items: [] });
    if (url.pathname === "/api/v1/visual-search/status") return envelope({ enabled: false, available: false, status: "DISABLED" });
    if (url.pathname.endsWith("/unread-count")) return envelope({ unreadCount: 0 });
    return envelope([]);
  });
  const page = await context.newPage();
  const base = process.env.STOREFRONT_URL || "http://localhost:3000";
  await page.goto(base + "/thanh-toan");
  const submit = page.getByRole("button", { name: "Hoàn tất đặt hàng COD", exact: true });
  await expect(submit).toBeEnabled();
  await submit.click();
  await expect.poll(() => attempts.length).toBe(1);
  await expect(submit).toBeEnabled();
  const previousReads = cartReads;
  await submit.click();
  await page.waitForURL("**/tai-khoan/don-hang/" + orderId);
  assert.equal(attempts.length, 2);
  assert.ok(attempts[0].requestId);
  assert.equal(attempts[0].requestId, attempts[1].requestId);
  await expect.poll(() => cartReads).toBeGreaterThan(previousReads);
  await page.goto(base);
  await expect(page.getByText("Chụp ảnh, ra sản phẩm", { exact: true })).toHaveCount(0);
  console.log("PASS: checkout retry keeps requestId, success refreshes cart, disabled image search is not advertised. All mutations were mocked.");
} finally {
  await browser.close();
}
