// Remembers which recommendation list the customer picked a product from, so a later add-to-cart can carry
// that requestId. Pure functions (storage is passed in) so they can be unit tested with `node --test`.
//
// localStorage rather than component state: the click navigates to another page, possibly in a new tab.

export type ClickStorage = Pick<Storage, "getItem" | "setItem">;

const KEY = "sss_reco_clicks";
export const ATTRIBUTION_TTL_MS = 30 * 60 * 1000;

type Clicks = Record<string, { requestId: string; at: number }>;

function read(storage: ClickStorage, now: number): Clicks {
  try {
    const stored = JSON.parse(storage.getItem(KEY) || "{}") as Clicks;
    return Object.fromEntries(
      Object.entries(stored).filter(([, click]) => click?.requestId && now - click.at < ATTRIBUTION_TTL_MS),
    );
  } catch {
    return {};
  }
}

function write(storage: ClickStorage, clicks: Clicks): void {
  try {
    storage.setItem(KEY, JSON.stringify(clicks));
  } catch {
    // Quota or private mode: the add-to-cart is then simply not attributed.
  }
}

export function rememberClick(storage: ClickStorage, productId: string, requestId: string, now = Date.now()): void {
  write(storage, { ...read(storage, now), [productId]: { requestId, at: now } });
}

export function clickedRequestId(storage: ClickStorage, productId: string, now = Date.now()): string | undefined {
  return read(storage, now)[productId]?.requestId;
}

// One click leads to at most one attributed add-to-cart.
export function forgetClick(storage: ClickStorage, productId: string, now = Date.now()): void {
  const clicks = read(storage, now);
  delete clicks[productId];
  write(storage, clicks);
}

// The add-to-cart step of a recommendation: the event is recorded only after the cart accepted the product,
// and carries the requestId of the list the customer picked it from. Dependencies are injected for testing.
export interface AddedToCart {
  eventType: "ADD_TO_CART";
  productId: string;
  variantId: string;
  requestId?: string;
  source: "PRODUCT_DETAIL";
  metadata: { quantity: number };
}

export async function addToCartAndTrack(
  input: { productId: string; variantId: string; quantity: number },
  deps: {
    add: (variantId: string, quantity: number) => Promise<unknown>;
    track: (event: AddedToCart) => void;
    storage: ClickStorage | null;
  },
): Promise<void> {
  const requestId = deps.storage ? clickedRequestId(deps.storage, input.productId) : undefined;
  await deps.add(input.variantId, input.quantity); // throws -> nothing is recorded, the click is kept
  deps.track({
    eventType: "ADD_TO_CART",
    productId: input.productId,
    variantId: input.variantId,
    requestId,
    source: "PRODUCT_DETAIL",
    metadata: { quantity: input.quantity },
  });
  if (requestId && deps.storage) forgetClick(deps.storage, input.productId);
}
