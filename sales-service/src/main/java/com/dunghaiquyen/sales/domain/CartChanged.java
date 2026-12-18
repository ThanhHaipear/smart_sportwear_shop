package com.dunghaiquyen.sales.domain;

public class CartChanged extends RuntimeException {
    public CartChanged() { super("Giỏ hàng đã thay đổi. Vui lòng kiểm tra lại giỏ hàng."); }
}
