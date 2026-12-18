// The requestId of a clicked recommendation must survive until the product is actually added to the cart.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { addToCartAndTrack, ATTRIBUTION_TTL_MS, clickedRequestId, rememberClick } from "../../src/modules/recommendation/attribution.ts";

function memoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)) };
}

function deps(storage, { fail = false } = {}) {
  const events = [];
  return {
    events,
    storage,
    add: async () => {
      if (fail) throw new Error("out of stock");
    },
    track: (event) => events.push(event),
  };
}

const input = { productId: "shoe", variantId: "shoe-42", quantity: 2 };

describe("recommendation attribution", () => {
  test("a clicked recommendation is attributed to the add-to-cart once", async () => {
    const storage = memoryStorage();
    rememberClick(storage, "shoe", "request-1");
    const d = deps(storage);
    await addToCartAndTrack(input, d);
    await addToCartAndTrack(input, d);
    assert.deepEqual(d.events.map((e) => e.requestId), ["request-1", undefined]);
    assert.deepEqual(d.events[0].metadata, { quantity: 2 });
  });

  test("a failed add records nothing and keeps the click for a retry", async () => {
    const storage = memoryStorage();
    rememberClick(storage, "shoe", "request-1");
    const failing = deps(storage, { fail: true });
    await assert.rejects(addToCartAndTrack(input, failing), /out of stock/);
    assert.deepEqual(failing.events, []);
    assert.equal(clickedRequestId(storage, "shoe"), "request-1");
  });

  test("other products and expired clicks are not attributed", async () => {
    const storage = memoryStorage();
    rememberClick(storage, "sock", "request-2");
    rememberClick(storage, "shoe", "request-1", Date.now() - ATTRIBUTION_TTL_MS - 1);
    const d = deps(storage);
    await addToCartAndTrack(input, d);
    assert.equal(d.events[0].requestId, undefined);
    assert.equal(clickedRequestId(storage, "sock"), "request-2");
  });

  test("broken or missing storage never blocks the cart", async () => {
    for (const storage of [null, memoryStorage({ sss_reco_clicks: "not json" })]) {
      const d = deps(storage);
      await addToCartAndTrack(input, d);
      assert.equal(d.events.length, 1);
    }
  });
});
