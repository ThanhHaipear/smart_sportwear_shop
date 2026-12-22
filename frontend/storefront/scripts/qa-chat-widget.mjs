import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium, expect } from "@playwright/test";

const base = process.env.STOREFRONT_URL || "http://127.0.0.1:3000";
const out = path.resolve(process.env.CHAT_QA_OUTPUT || "../../tmp/chatbot-webapp-2026-12-01/browser");
fs.mkdirSync(out, { recursive: true });
const edge = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const browser = await chromium.launch({ headless: true, executablePath: fs.existsSync(edge) ? edge : undefined });
const report = { live: null, frontendSimulations: [], unexpectedPageErrors: [], screenshots: [] };
const write = () => fs.writeFileSync(path.join(out, "report.json"), JSON.stringify(report, null, 2));

async function openChat(page) {
  await page.getByRole("button", { name: "Mở trợ lý chat", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Trợ lý mua sắm" })).toBeVisible();
}
const log = (page) => page.getByRole("log");
async function send(page, text, expected) {
  const started = Date.now();
  await page.getByRole("textbox", { name: "Tin nhắn cho trợ lý" }).fill(text);
  await page.getByRole("button", { name: "Gửi", exact: true }).click();
  await expect(log(page)).toContainText(expected, { timeout: 15_000 });
  await expect(log(page)).toHaveAttribute("aria-busy", "false");
  return { question: text, observedEndToEndMs: Date.now() - started, expectedText: expected };
}

async function liveJourney() {
  const context = await browser.newContext();
  const page = await context.newPage();
  page.on("pageerror", (error) => report.unexpectedPageErrors.push({ stage: "live", message: error.message }));
  const requests = [];
  const responses = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/chat/stream") {
      const body = request.postDataJSON();
      requests.push({ sessionId: body.sessionId, isNewSession: body.isNewSession, message: body.message, hasAccessToken: Boolean(body.accessToken) });
    }
  });
  page.on("response", (response) => {
    if (new URL(response.url()).pathname === "/chat/stream") responses.push({ status: response.status(), contentType: response.headers()["content-type"] });
  });
  try {
    await page.goto(base, { waitUntil: "domcontentloaded" });
    await openChat(page);
    const turns = [];
    turns.push(await send(page, "Mình là nam, cần áo chạy bộ dưới 600 nghìn, shop gợi ý giúp nhé.", "Uni Cloud"));
    turns.push(await send(page, "Ưu tiên màu xanh navy, size M nhé.", "còn 16 sản phẩm"));
    turns.push(await send(page, "Mẫu đầu tiên giá bao nhiêu?", "Giá từ 429,000đ"));
    turns.push(await send(page, "Mẫu đó size M màu xanh navy còn hàng không?", "còn 16 sản phẩm"));
    turns.push(await send(page, "Mẫu đó size M màu đen còn hàng không?", "không có hàng khả dụng"));
    await expect(log(page).locator("strong").first()).toContainText("Aero Navy");
    const card = log(page).getByRole("link").filter({ hasText: "Aero Navy" }).last();
    const cardHref = await card.getAttribute("href");
    await expect(card).toContainText("429.000đ");
    await card.click();
    await page.waitForURL("**/sanpham/**", { timeout: 20_000 });
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Aero Navy");
    await expect(page.locator("main")).toContainText("429.000đ");
    await expect(log(page)).toContainText("không có hàng khả dụng");
    const sessionBefore = await page.evaluate(() => sessionStorage.getItem("sss_chat_session_id:guest"));
    await expect.poll(() => page.evaluate(() => JSON.parse(sessionStorage.getItem("sss_chat_messages:guest") || "[]").filter((x) => x.role === "user").length)).toBe(5);
    await page.screenshot({ path: path.join(out, "live-product-chat.png") });
    report.screenshots.push("live-product-chat.png");
    await page.reload({ waitUntil: "domcontentloaded" });
    await openChat(page);
    await expect(log(page)).toContainText("không có hàng khả dụng");
    assert.equal(await page.evaluate(() => sessionStorage.getItem("sss_chat_session_id:guest")), sessionBefore);
    turns.push(await send(page, "Shop có thể hỗ trợ mình việc gì?", "tìm và lọc sản phẩm"));
    assert.equal(requests.length, 6);
    assert(requests[0].isNewSession);
    assert(requests.slice(1).every((x) => !x.isNewSession && x.sessionId === sessionBefore));
    assert(responses.length === 6 && responses.every((x) => x.status === 200 && x.contentType.includes("text/event-stream")));
    await page.setViewportSize({ width: 390, height: 844 });
    const box = await page.getByRole("dialog").boundingBox();
    assert(box && box.x >= 0 && box.x + box.width <= 390 && box.y >= 0 && box.y + box.height <= 844);
    await page.screenshot({ path: path.join(out, "live-mobile-chat.png") });
    report.screenshots.push("live-mobile-chat.png");
    report.live = { passed: true, realBusinessAPIs: true, mockedChat: false, turns, requests, responses,
      productCardHref: cardHref, productPageMatched: true, reloadPreservedConversation: true,
      followupAfterReloadSucceeded: true, mobileViewport: { width: 390, height: 844, panelFits: true },
      authenticatedCheckoutTested: false, cloudInferenceTested: false };
  } finally { await context.close(); }
}

async function simulatedPage(mode) {
  const context = await browser.newContext();
  // Only frontend edge cases below are simulated. No identity/cart/order writes.
  await context.route("**/api/v1/**", (route) => route.fulfill({ json: { data: { id: "synthetic-browser-user", items: [], unreadCount: 0 } } }));
  await context.addInitScript(({ mode }) => {
    const original = window.fetch.bind(window);
    const state = { requests: [], release: null, aborted: false };
    window.__chatQA = state;
    window.fetch = async (input, init = {}) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (!url.includes("/chat/stream")) return original(input, init);
      const body = JSON.parse(init.body);
      state.requests.push({ isNewSession: body.isNewSession, sessionId: body.sessionId });
      if (mode === "network-first" && state.requests.length === 1) throw new TypeError("synthetic network failure");
      const hold = mode === "hold" && state.requests.length === 1;
      const encoder = new TextEncoder();
      let cancelled = false;
      return new Response(new ReadableStream({
        start(controller) {
          const emit = (data) => { if (!cancelled) controller.enqueue(encoder.encode("data: " + JSON.stringify(data) + "\n\n")); };
          const abort = () => { if (!cancelled) { cancelled = true; state.aborted = true; controller.error(new DOMException("Aborted", "AbortError")); } };
          if (init.signal?.aborted) return abort();
          init.signal?.addEventListener("abort", abort, { once: true });
          if (mode === "incomplete") {
            emit({ delta: "Bản nháp chưa xác minh" }); controller.close(); return;
          }
          if (hold) {
            emit({ delta: "Bản nháp chờ xác nhận" });
            state.release = () => {
              emit({ done: true, reply: "Phản hồi cuối đã xác nhận", products: [] });
              if (!cancelled) controller.close();
            };
          } else {
            emit({ done: true, reply: "Phản hồi thứ hai đã hoàn tất", products: [] }); controller.close();
          }
        },
        cancel() { cancelled = true; },
      }), { headers: { "content-type": "text/event-stream" } });
    };
  }, { mode });
  const page = await context.newPage();
  page.on("pageerror", (error) => report.unexpectedPageErrors.push({ stage: mode, message: error.message }));
  await page.goto(base + "/lien-he", { waitUntil: "domcontentloaded" });
  await openChat(page);
  return { context, page };
}

try {
  await liveJourney(); write(); console.log("Live browser journey passed");
  {
    const { context, page } = await simulatedPage("hold");
    try {
      const input = page.getByRole("textbox", { name: "Tin nhắn cho trợ lý" });
      const button = page.getByRole("button", { name: "Gửi", exact: true });
      await input.fill("Câu thứ nhất"); await button.click();
      await expect(log(page)).toContainText("Bản nháp chờ xác nhận");
      await input.fill("Câu thứ hai"); await input.press("Enter");
      await expect(button).toBeDisabled();
      assert.equal(await page.evaluate(() => window.__chatQA.requests.length), 1);
      const stored = await page.evaluate(() => sessionStorage.getItem("sss_chat_messages:guest"));
      assert(!stored?.includes("Bản nháp chờ xác nhận"));
      await page.evaluate(() => window.__chatQA.release());
      await expect(log(page)).toContainText("Phản hồi cuối đã xác nhận");
      await expect(log(page)).not.toContainText("Bản nháp chờ xác nhận");
      await expect(button).toBeEnabled(); await button.click();
      await expect(log(page)).toContainText("Phản hồi thứ hai đã hoàn tất");
      assert.deepEqual(await page.evaluate(() => window.__chatQA.requests.map((r) => r.isNewSession)), [true, false]);
      report.frontendSimulations.push({ case: "overlap and final reply", passed: true, oneInflightUntilDone: true, finalReplacedDraft: true, draftNotPersisted: true });
    } finally { await context.close(); }
  }
  {
    const { context, page } = await simulatedPage("incomplete");
    try {
      await page.getByRole("textbox", { name: "Tin nhắn cho trợ lý" }).fill("Test stream bị ngắt");
      await page.getByRole("button", { name: "Gửi", exact: true }).click();
      await expect(log(page)).toContainText("Phản hồi vừa bị gián đoạn");
      await expect(log(page)).not.toContainText("Bản nháp chưa xác minh");
      report.frontendSimulations.push({ case: "incomplete stream", passed: true, partialReplyDiscarded: true });
    } finally { await context.close(); }
  }
  {
    const { context, page } = await simulatedPage("network-first");
    try {
      await send(page, "Test lỗi mạng", "chưa kết nối được với trợ lý");
      await send(page, "Thử lại bằng thao tác của khách", "Phản hồi thứ hai đã hoàn tất");
      assert.deepEqual(await page.evaluate(() => window.__chatQA.requests.map((r) => r.isNewSession)), [true, true]);
      report.frontendSimulations.push({ case: "network retry", passed: true, firstSessionNotConsumedByFailedSend: true, automaticRetries: 0 });
    } finally { await context.close(); }
  }
  {
    const { context, page } = await simulatedPage("hold");
    try {
      await page.getByRole("textbox", { name: "Tin nhắn cho trợ lý" }).fill("Hội thoại khách cũ");
      await page.getByRole("button", { name: "Gửi", exact: true }).click();
      await expect(log(page)).toContainText("Bản nháp chờ xác nhận");
      await page.evaluate(() => {
        const payload = btoa(JSON.stringify({ sub: "synthetic-ui-scope-only" }));
        localStorage.setItem("sss_access_token", "synthetic." + payload + ".not-a-valid-token");
        window.dispatchEvent(new Event("sss:session-changed"));
      });
      await expect(log(page)).not.toContainText("Hội thoại khách cũ");
      await expect.poll(() => page.evaluate(() => window.__chatQA.aborted)).toBe(true);
      await page.evaluate(() => window.__chatQA.release());
      await expect(log(page)).not.toContainText("Phản hồi cuối đã xác nhận");
      report.frontendSimulations.push({ case: "scope change midstream", passed: true, oldRequestAborted: true, oldReplyNotShownInNewScope: true, realAuthenticationTested: false });
    } finally { await context.close(); }
  }
  {
    const { context, page } = await simulatedPage("guest-reopen");
    try {
      const oldQuestion = "Guest chat before closing tab";
      await page.getByRole("dialog").getByRole("textbox").fill(oldQuestion);
      await page.getByRole("dialog").getByRole("textbox").press("Enter");
      await expect(log(page)).toHaveAttribute("aria-busy", "false");
      await expect.poll(() => page.evaluate(() => sessionStorage.getItem("sss_chat_messages:guest"))).toContain(oldQuestion);
      const oldSessionId = await page.evaluate(() => sessionStorage.getItem("sss_chat_session_id:guest"));
      assert(oldSessionId);
      // Simulate guest data left in localStorage by a previous version.
      await page.evaluate(({ oldSessionId, oldQuestion }) => {
        localStorage.setItem("sss_chat_session_id", oldSessionId);
        localStorage.setItem("sss_chat_session_id:guest", oldSessionId);
        localStorage.setItem("sss_chat_messages:guest", JSON.stringify([{ role: "user", text: oldQuestion }]));
      }, { oldSessionId, oldQuestion });
      await page.close();

      const reopened = await context.newPage();
      await reopened.goto(base + "/lien-he", { waitUntil: "domcontentloaded" });
      await openChat(reopened);
      await expect(log(reopened)).not.toContainText(oldQuestion);
      await reopened.getByRole("dialog").getByRole("textbox").fill("Guest chat in new tab");
      await reopened.getByRole("dialog").getByRole("textbox").press("Enter");
      await expect.poll(() => reopened.evaluate(() => window.__chatQA.requests.length)).toBe(1);
      const [request] = await reopened.evaluate(() => window.__chatQA.requests);
      assert(request.isNewSession);
      assert.notEqual(request.sessionId, oldSessionId);
      assert.equal(await reopened.evaluate(() => localStorage.getItem("sss_chat_messages:guest")), null);
      report.frontendSimulations.push({ case: "guest tab reopened", passed: true, newSession: true, oldHistoryDiscarded: true });
    } finally { await context.close(); }
  }
  assert.deepEqual(report.unexpectedPageErrors, []);
  report.status = "passed"; write(); console.log(JSON.stringify({ status: report.status, liveTurns: report.live.turns.length, simulatedCases: report.frontendSimulations.length }));
} catch (error) {
  report.status = "failed"; report.error = String(error); write(); throw error;
} finally { await browser.close(); }
