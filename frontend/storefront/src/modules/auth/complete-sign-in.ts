import { emitSessionChange, setSession } from "@/lib/session";
import { claimGuestCart } from "@/modules/cart/api";
import { loadGuestCheckoutVariants, saveCheckoutSelection } from "@/modules/checkout/selection";
import { toast } from "@/lib/toast";

const PENDING_CART_CLAIM = "guest-cart-claim-pending";

export function checkoutReturnPath(next: string | string[] | undefined, fallback: string) {
  return next === "/thanh-toan" || next === "/gio-hang" || next === "/tra-cuu-don-hang" ? next : fallback;
}

export function hasPendingGuestCartClaim() {
  return typeof window !== "undefined" && sessionStorage.getItem(PENDING_CART_CLAIM) === "true";
}

export async function finishGuestCartClaim() {
  const cart = await claimGuestCart();
  const selectedVariants = loadGuestCheckoutVariants();
  if (selectedVariants.length) {
    const selectedItems = cart.items.filter((item) => selectedVariants.includes(item.variantId));
    if (selectedItems.length !== selectedVariants.length) {
      toast.error("Một số sản phẩm đã chọn không còn trong giỏ hàng. Vui lòng kiểm tra lại.");
      saveCheckoutSelection([]);
      sessionStorage.removeItem(PENDING_CART_CLAIM);
      return { cart, selectionRestored: false };
    }
    saveCheckoutSelection(selectedItems.map((item) => item.id));
  }
  sessionStorage.removeItem(PENDING_CART_CLAIM);
  emitSessionChange();
  return { cart, selectionRestored: true };
}

export async function completeCustomerSignIn(tokens: { accessToken: string; refreshToken: string }, nextPath: string) {
  setSession(tokens);
  sessionStorage.setItem(PENDING_CART_CLAIM, "true");
  try {
    const { selectionRestored } = await finishGuestCartClaim();
    return selectionRestored ? nextPath : "/gio-hang";
  } catch {
    toast.error("Bạn đã đăng nhập. Chưa thể đồng bộ giỏ hàng, vui lòng mở giỏ hàng để thử lại.");
    return nextPath === "/thanh-toan" ? "/gio-hang" : nextPath;
  }
}
