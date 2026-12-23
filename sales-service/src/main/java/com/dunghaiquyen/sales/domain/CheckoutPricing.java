package com.dunghaiquyen.sales.domain;

import java.math.BigDecimal;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/** One server-owned policy shared by checkout preview and order creation. */
@Component
public class CheckoutPricing {
    private final BigDecimal shippingFee;
    public CheckoutPricing(@Value("${SALES_SHIPPING_FEE:0}") BigDecimal shippingFee) {
        if(shippingFee.signum()<0 || shippingFee.scale()>2) throw new IllegalArgumentException("Invalid server shipping fee");
        this.shippingFee=shippingFee;
    }
    public BigDecimal shippingFee() { return shippingFee; }
}
