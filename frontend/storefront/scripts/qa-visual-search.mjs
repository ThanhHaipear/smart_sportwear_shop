import { chromium, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";

const storefrontUrl = process.env.STOREFRONT_URL ?? "http://localhost:3000";
const imageBuffer = await readFile(resolve(
  process.cwd(),
  process.env.VISUAL_SEARCH_QA_IMAGE ?? "../../catalog/pilot-v1/assets/PILOT-TOP-001-01.png",
));
const productImage = "/images/ivymoda/products/23b930813fdb472c25dd09fe6f6fdf66.jpg";
const results = [
  result("backend-first", 0.51),
  result("backend-second", 0.99),
  result("backend-third", 0.75),
  result("backend-fourth", 0.60),
];
const report = {
  desktop: [],
  mobile: [],
  requests: { aborted: 0, completed: 0 },
};

const browser = await chromium.launch({
  headless: process.env.PLAYWRIGHT_HEADLESS !== "false",
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE
    ?? "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
});

try {
  await verifyUnavailableState();
  await verifyUploadCropAndOrder();
  await verifySelectedRegionMatchesUpload();
  await verifyLoadingCancellationAndClose();
  await verifyErrorRetryAndEmpty();
  await verifyCameraAndMobile();
  console.log(JSON.stringify({ passed: true, ...report }));
} finally {
  await browser.close();
}

async function newPage({ mobile = false, available = true, autoRegion = false, searchHandler } = {}) {
  const context = await browser.newContext({
    viewport: mobile ? { width: 390, height: 844 } : { width: 1440, height: 1000 },
    isMobile: mobile,
    hasTouch: mobile,
    permissions: ["camera"],
  });
  const page = await context.newPage();
  await page.addInitScript(() => {
    window.__visualSearchAbortCount = 0;
    const originalFetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.includes("/api/v1/products/search-by-image") && init?.signal) {
        init.signal.addEventListener("abort", () => { window.__visualSearchAbortCount += 1; }, { once: true });
      }
      return originalFetch(input, init);
    };
  });
  await page.route("**/api/v1/visual-search/status", (route) => fulfillJson(route, 200, {
    success: true,
    data: { enabled: available, available, autoRegion },
  }));
  await page.route("**/api/v1/products/search-by-image*", async (route) => {
    try {
      if (searchHandler) await searchHandler(route);
      else await fulfillJson(route, 200, { success: true, data: results });
      report.requests.completed += 1;
    } catch (error) {
      if (String(error).includes("Target page, context or browser has been closed")
          || String(error).includes("Route is already handled")) {
        report.requests.aborted += 1;
        return;
      }
      throw error;
    }
  });
  await page.goto(storefrontUrl, { waitUntil: "domcontentloaded", timeout: 60_000 });
  await page.waitForTimeout(1_000);
  return { context, page };
}

async function openDialog(page) {
  const cameraButtons = page.locator("button:has(svg.lucide-camera)");
  for (let index = 0; index < await cameraButtons.count(); index += 1) {
    const candidate = cameraButtons.nth(index);
    if (await candidate.isVisible()) {
      await candidate.click();
      const dialog = page.locator('[role="dialog"]');
      await expect(dialog).toBeVisible();
      return dialog;
    }
  }
  throw new Error("No visible visual-search trigger was found");
}

async function upload(dialog, name, mimeType) {
  await dialog.locator('input[accept="image/jpeg,image/png,image/webp"]').setInputFiles({
    name,
    mimeType,
    buffer: imageBuffer,
  });
  await expect(dialog.locator('[data-crop-region="true"]')).toBeVisible();
  await expect(dialog.getByRole("slider")).toHaveCount(0);
}

async function dragBy(page, target, dx, dy) {
  const box = await target.boundingBox();
  expect(box).not.toBeNull();
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + dx, y + dy, { steps: 5 });
  await page.mouse.up();
}

async function submit(dialog) {
  await dialog.locator("button.bg-ivy-dark").click();
}

async function verifyUnavailableState() {
  const { context, page } = await newPage({ available: false });
  try {
    await page.waitForTimeout(300);
    const buttons = page.locator("button:has(svg.lucide-camera)");
    for (let index = 0; index < await buttons.count(); index += 1) {
      await expect(buttons.nth(index)).toBeHidden();
    }
    report.desktop.push("unavailable-hidden");
  } finally {
    await context.close();
  }
}

async function verifyUploadCropAndOrder() {
  for (const [name, mimeType] of [
    ["query.jpg", "image/jpeg"],
    ["query.png", "image/png"],
    ["query.webp", "image/webp"],
  ]) {
    const { context, page } = await newPage();
    try {
      const dialog = await openDialog(page);
      await upload(dialog, name, mimeType);
      const frame = dialog.locator('[data-crop-region="true"]');
      const before = await frame.boundingBox();
      await dragBy(page, frame.locator('[data-crop-handle="se"]'), -before.width * 0.25, -before.height * 0.1);
      await expect.poll(async () => (await frame.boundingBox()).width).toBeLessThan(before.width);
      await submit(dialog);
      await expect(dialog.locator('a[href*="/sanpham/backend-first"]').first()).toBeVisible();
      const hrefs = await dialog.locator('a[href*="/sanpham/"]').evaluateAll((anchors) =>
        [...new Set(anchors.map((anchor) => anchor.getAttribute("href")).filter(Boolean))],
      );
      expect(hrefs).toEqual([
        "/sanpham/backend-first",
        "/sanpham/backend-second",
        "/sanpham/backend-third",
        "/sanpham/backend-fourth",
      ]);
      report.desktop.push(`upload-${mimeType}`, `crop-${mimeType}`, `backend-order-${mimeType}`);
    } finally {
      await context.close();
    }
  }
}

async function verifySelectedRegionMatchesUpload() {
  const uploads = [];
  let finishScan;
  const scanning = new Promise((resolve) => { finishScan = resolve; });
  const queryRegion = [0.55, 0.2, 0.92, 0.8];
  const queryRegions = [
    { kind: "tops", box: queryRegion, products: results },
    { kind: "bottoms", box: [0.1, 0.2, 0.5, 0.8], products: [result("shorts", 0.82)] },
    { kind: "uniforms", box: [0.1, 0.1, 0.8, 0.8], products: [] },
    { kind: "accessory-socks", box: [0.6, 0.5, 0.9, 0.9], products: [result("socks", 0.78)] },
    { kind: "accessory-guards", box: [0.6, 0.5, 0.9, 0.9], products: [result("guard", 0.76)] },
  ];
  const { context, page } = await newPage({
    autoRegion: true,
    searchHandler: async (route) => {
      const request = route.request();
      const form = await new Response(request.postDataBuffer(), {
        headers: { "content-type": request.headers()["content-type"] },
      }).formData();
      uploads.push({
        autoRegion: new URL(request.url()).searchParams.get("autoRegion"),
        image: Buffer.from(await form.get("image").arrayBuffer()).toString("base64"),
      });
      const automatic = uploads.at(-1).autoRegion === "true";
      if (automatic) await scanning;
      await fulfillJson(route, 200, {
        success: true,
        data: automatic ? results : [],
        ...(automatic ? { meta: { queryRegion, queryRegions } } : {}),
      });
    },
  });
  try {
    const dialog = await openDialog(page);
    const png = await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 480;
      canvas.height = 240;
      const drawing = canvas.getContext("2d");
      drawing.fillStyle = "#ff0000";
      drawing.fillRect(0, 0, 240, 240);
      drawing.fillStyle = "#0000ff";
      drawing.fillRect(240, 0, 240, 240);
      return canvas.toDataURL().split(",")[1];
    });
    await dialog.locator('input[accept="image/jpeg,image/png,image/webp"]').setInputFiles({
      name: "regions.png",
      mimeType: "image/png",
      buffer: Buffer.from(png, "base64"),
    });
    const automatic = dialog.getByRole("checkbox", { name: "Tự động chọn vùng sản phẩm" });
    await expect(automatic).toBeChecked();
    await automatic.uncheck();
    await expect(dialog.getByText("Bước 2/3 · Khoanh vùng sản phẩm")).toBeVisible();
    const preview = dialog.getByRole("img", { name: "Ảnh xem trước để tìm kiếm" });
    const frame = dialog.locator('[data-crop-region="true"]');
    await expect(frame).toBeVisible();
    await expect(dialog.getByRole("slider")).toHaveCount(0);
    const imageBox = await preview.boundingBox();
    const initialFrame = await frame.boundingBox();
    const targetWidth = imageBox.width * 0.25;
    const targetHeight = imageBox.height * 0.65;
    const corner = frame.locator('[data-crop-handle="se"]');
    expect(await corner.evaluate((element) => getComputedStyle(element).cursor)).toBe("nwse-resize");
    await dragBy(page, corner, targetWidth - initialFrame.width, targetHeight - initialFrame.height);
    await expect.poll(async () => Math.abs((await frame.boundingBox()).width - targetWidth)).toBeLessThan(2);
    await expect.poll(async () => Math.abs((await frame.boundingBox()).height - targetHeight)).toBeLessThan(2);
    const resized = await frame.boundingBox();
    await dragBy(page, frame, imageBox.x + imageBox.width - resized.x - resized.width + 10,
      imageBox.y + imageBox.height - resized.y - resized.height + 10);
    await expect.poll(async () => Math.abs((await frame.boundingBox()).x + (await frame.boundingBox()).width - imageBox.x - imageBox.width)).toBeLessThan(2);
    await expect.poll(async () => Math.abs((await frame.boundingBox()).y + (await frame.boundingBox()).height - imageBox.y - imageBox.height)).toBeLessThan(2);
    const frameBox = await frame.boundingBox();
    expect(Math.abs(frameBox.width - targetWidth)).toBeLessThan(2);
    expect(Math.abs(frameBox.height - targetHeight)).toBeLessThan(2);
    expect(frameBox.width).not.toBeCloseTo(frameBox.height);
    expect(await frame.evaluate((element) => getComputedStyle(element).boxShadow)).not.toBe("none");

    expect(uploads).toHaveLength(0);
    await dialog.getByRole("button", { name: "Tìm trong vùng đã chọn" }).click();
    await expect(dialog.getByText("Bước 3/3 · Kết quả tìm kiếm")).toBeVisible();
    await dialog.getByRole("button", { name: "Chỉnh vùng tìm kiếm" }).click();
    await expect(frame).toBeVisible();
    expect(await frame.boundingBox()).toEqual(frameBox);
    await automatic.check();
    await expect(frame).toHaveCount(0);
    await dialog.getByRole("button", { name: "Quét và tìm sản phẩm" }).click();
    await expect(dialog.getByText("Bước 2/3 · Đang xác định vùng sản phẩm…")).toBeVisible();
    const scanAnimation = preview.locator("..").locator('[aria-hidden="true"] > div');
    await expect(scanAnimation).toBeVisible();
    expect(await scanAnimation.evaluate((element) => getComputedStyle(element).animationName)).toBe("visual-search-scan");
    finishScan();
    await expect(dialog.getByRole("button", { name: "Chỉnh vùng tìm kiếm" })).toBeVisible();
    await expect(dialog.getByText("Vùng sản phẩm hệ thống đã chọn")).toBeVisible();
    const focusedPreview = await preview.boundingBox();
    const focusedRegion = await frame.boundingBox();
    expect(focusedRegion.x - focusedPreview.x).toBeCloseTo(focusedPreview.width * queryRegion[0], 1);
    await expect(dialog.locator('a[href*="/sanpham/backend-first"]').first()).toBeVisible();
    const options = dialog.getByRole("group", { name: "Tìm theo vùng" });
    await options.getByRole("button", { name: "2. Quần", exact: true }).click();
    await expect(dialog.locator('a[href*="/sanpham/shorts"]').first()).toBeVisible();
    await options.getByRole("button", { name: "3. Vớ", exact: true }).click();
    await expect(dialog.locator('a[href*="/sanpham/socks"]').first()).toBeVisible();
    await dialog.getByRole("button", { name: "Chọn vùng Miếng bảo vệ ống đồng" }).click();
    await expect(dialog.locator('a[href*="/sanpham/guard"]').first()).toBeVisible();
    await expect(options.getByRole("button", { name: /Cả bộ/ })).toHaveCount(0);
    expect(uploads.map((upload) => upload.autoRegion)).toEqual([null, "true"]);

    const [manual, auto] = await page.evaluate(async (images) => Promise.all(images.map(async ({ image }) => {
      const query = new Image();
      query.src = `data:image/jpeg;base64,${image}`;
      await query.decode();
      const canvas = document.createElement("canvas");
      canvas.width = query.naturalWidth;
      canvas.height = query.naturalHeight;
      const drawing = canvas.getContext("2d");
      drawing.drawImage(query, 0, 0);
      return {
        size: [canvas.width, canvas.height],
        leftPixel: [...drawing.getImageData(0, 0, 1, 1).data],
        rightPixel: [...drawing.getImageData(canvas.width - 1, 0, 1, 1).data],
      };
    })), uploads);
    expect(Math.max(...manual.size)).toBe(768);
    expect(Math.abs(manual.size[0] / manual.size[1] - frameBox.width / frameBox.height)).toBeLessThan(0.01);
    expect(manual.leftPixel[2]).toBeGreaterThan(245);
    expect(manual.rightPixel[2]).toBeGreaterThan(245);
    expect(auto.size).toEqual([480, 240]);
    expect(auto.leftPixel[0]).toBeGreaterThan(245);
    expect(auto.rightPixel[2]).toBeGreaterThan(245);
    await dialog.getByRole("button", { name: "Chỉnh vùng tìm kiếm" }).click();
    const adjustedImage = await preview.boundingBox();
    const adjustedFrame = await frame.boundingBox();
    expect(Math.abs(adjustedFrame.width / adjustedImage.width - 0.3)).toBeLessThan(0.01);
    expect(Math.abs(adjustedFrame.height / adjustedImage.height - 0.4)).toBeLessThan(0.01);
    await dialog.getByRole("button", { name: "Đóng", exact: true }).click();
    const reopened = await openDialog(page);
    await expect(reopened.getByText("Bước 1/3 · Chọn hoặc chụp ảnh")).toBeVisible();
    expect(uploads).toHaveLength(2);
    report.desktop.push("selection-before-search", "reopen-at-image-picker");
    report.desktop.push("visible-crop-matches-upload", "automatic-full-image");
    report.desktop.push("switch-search-regions");
  } finally {
    finishScan();
    await context.close();
  }
}

async function verifyLoadingCancellationAndClose() {
  let release;
  const pending = new Promise((resolvePromise) => { release = resolvePromise; });
  const delayed = async (route) => {
    await pending;
    await fulfillJson(route, 200, { success: true, data: results });
  };
  const first = await newPage({ searchHandler: delayed });
  try {
    const dialog = await openDialog(first.page);
    await upload(dialog, "query.png", "image/png");
    await submit(dialog);
    await expect(dialog.locator('section[aria-busy="true"]')).toBeVisible();
    const cancel = dialog.locator("button", { hasText: "Hủy tìm kiếm" });
    await expect(cancel).toBeVisible();
    await cancel.click();
    await expect(dialog.locator('section[aria-busy="false"]')).toBeVisible();
    const abortCount = await first.page.evaluate(() => window.__visualSearchAbortCount);
    expect(abortCount).toBeGreaterThan(0);
    report.requests.aborted += abortCount;
    release();
    await first.page.waitForTimeout(200);
    await expect(dialog.locator('a[href*="/sanpham/"]')).toHaveCount(0);
    report.desktop.push("loading", "cancel-request");
  } finally {
    release?.();
    await first.context.close();
  }

  let releaseClose;
  const pendingClose = new Promise((resolvePromise) => { releaseClose = resolvePromise; });
  const second = await newPage({
    searchHandler: async (route) => {
      await pendingClose;
      await fulfillJson(route, 200, { success: true, data: results });
    },
  });
  try {
    const dialog = await openDialog(second.page);
    await upload(dialog, "query.png", "image/png");
    await submit(dialog);
    await expect(dialog.locator('section[aria-busy="true"]')).toBeVisible();
    await dialog.locator('button[aria-label="Đóng"]').click();
    await expect(dialog).toBeHidden();
    const abortCount = await second.page.evaluate(() => window.__visualSearchAbortCount);
    expect(abortCount).toBeGreaterThan(0);
    report.requests.aborted += abortCount;
    releaseClose();
    report.desktop.push("close-during-request");
  } finally {
    releaseClose?.();
    await second.context.close();
  }
}

async function verifyErrorRetryAndEmpty() {
  let attempts = 0;
  const retryCase = await newPage({
    searchHandler: async (route) => {
      attempts += 1;
      if (attempts === 1) {
        await fulfillJson(route, 503, { success: false, message: "internal detail" });
      } else {
        await fulfillJson(route, 200, { success: true, data: results });
      }
    },
  });
  try {
    const dialog = await openDialog(retryCase.page);
    await upload(dialog, "query.png", "image/png");
    await submit(dialog);
    await expect(dialog.locator('[role="alert"]')).toBeVisible();
    await dialog.locator('[role="alert"] button').click();
    await expect(dialog.locator('a[href*="/sanpham/backend-first"]').first()).toBeVisible();
    expect(attempts).toBe(2);
    report.desktop.push("error", "retry");
  } finally {
    await retryCase.context.close();
  }

  const emptyCase = await newPage({
    searchHandler: (route) => fulfillJson(route, 200, { success: true, data: [] }),
  });
  try {
    const dialog = await openDialog(emptyCase.page);
    await upload(dialog, "query.png", "image/png");
    await submit(dialog);
    await expect(dialog.locator("strong")).toHaveText("0");
    await expect(dialog.locator('a[href*="/sanpham/"]')).toHaveCount(0);
    report.desktop.push("empty");
  } finally {
    await emptyCase.context.close();
  }
}

async function verifyCameraAndMobile() {
  const { context, page } = await newPage({ mobile: true });
  try {
    const dialog = await openDialog(page);
    const openCamera = dialog.locator("button", { hasText: "Mở camera" });
    await openCamera.click();
    const video = dialog.locator("video");
    await expect(video).toBeVisible();
    await expect.poll(() => video.evaluate((element) => element.videoWidth)).toBeGreaterThan(0);
    await dialog.locator("button", { hasText: "Chụp ảnh" }).click();
    await expect(dialog.getByText("Bước 2/3 · Khoanh vùng sản phẩm")).toBeVisible();
    await expect(dialog.locator('[data-crop-region="true"]')).toBeVisible();
    await expect(dialog.getByRole("slider")).toHaveCount(0);
    await submit(dialog);
    await expect(dialog.locator('a[href*="/sanpham/backend-first"]').first()).toBeVisible();
    const box = await dialog.boundingBox();
    expect(box?.width).toBeLessThanOrEqual(390);
    report.mobile.push("camera-capture", "responsive-layout", "result-rendering");
  } finally {
    await context.close();
  }
}

async function fulfillJson(route, status, payload) {
  await route.fulfill({
    status,
    contentType: "application/json",
    headers: {
      "access-control-allow-origin": new URL(storefrontUrl).origin,
      "access-control-allow-credentials": "true",
    },
    body: JSON.stringify(payload),
  });
}

function result(slug, similarity) {
  return {
    product: {
      id: slug,
      name: slug,
      slug,
      thumbnail: productImage,
      minPrice: 100_000,
      maxPrice: 100_000,
      availableQuantity: 3,
      status: "ACTIVE",
      productType: "SPORTS_TOP",
    },
    matchedImageId: `image-${slug}`,
    matchedImageUrl: productImage,
    similarity,
  };
}
