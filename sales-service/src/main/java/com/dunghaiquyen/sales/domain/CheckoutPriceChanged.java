package com.dunghaiquyen.sales.domain;

import java.util.Map;

public class CheckoutPriceChanged extends RuntimeException {
    private final Map<String,Object> preview;
    CheckoutPriceChanged(CheckoutQuote quote) {
        super("Giá sản phẩm đã thay đổi. Vui lòng kiểm tra lại tổng tiền.");
        this.preview=CheckoutApplicationService.response(quote);
    }
    public Map<String,Object> preview() { return preview; }
}
