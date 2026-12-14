package com.dunghaiquyen.sales.domain;

import static com.dunghaiquyen.sales.domain.SalesModels.*;

import com.dunghaiquyen.sales.catalog.CatalogClient;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;

record CheckoutQuote(List<Line> lines, BigDecimal shipping) {
    record Line(OrderLineRequest request, VariantSnapshot variant, boolean available) {
        BigDecimal subtotal() { return variant.basePrice().multiply(BigDecimal.valueOf(request.quantity())); }
        BigDecimal total() { return variant.price().multiply(BigDecimal.valueOf(request.quantity())); }
        BigDecimal discount() { return subtotal().subtract(total()); }
        OrderLine toOrderLine() {
            return new OrderLine(UUID.randomUUID(),variant.productId(),variant.variantId(),variant.sku(),
                    variant.productName(),variant.size(),variant.color(),variant.basePrice(),request.quantity(),
                    variant.price(),variant.promotionId(),variant.promotionName(),variant.promotionIds(),
                    variant.thumbnail());
        }
    }

    static CheckoutQuote read(CatalogClient catalog,List<OrderLineRequest> requested,BigDecimal shipping) {
        if (requested.size()>500 || requested.stream().anyMatch(i->i==null || i.variantId()==null || i.quantity()<1)) {
            throw new IllegalArgumentException("Invalid checkout items");
        }
        Map<UUID,Long> quantities = requested.stream().collect(Collectors.groupingBy(OrderLineRequest::variantId,
                Collectors.summingLong(OrderLineRequest::quantity)));
        Map<UUID,VariantSnapshot> variants = catalog.snapshots(requested.stream().map(OrderLineRequest::variantId).distinct().toList());
        var lines = requested.stream().map(item-> {
            VariantSnapshot variant=variants.get(item.variantId());
            if (variant==null) throw new IllegalArgumentException("Variant not found: "+item.variantId());
            return new Line(item,variant,variant.active()&&variant.availableQuantity()>=quantities.get(item.variantId()));
        }).toList();
        return new CheckoutQuote(lines,shipping==null?BigDecimal.ZERO:shipping);
    }

    boolean available() { return !lines.isEmpty() && lines.stream().allMatch(Line::available); }
    BigDecimal subtotal() { return lines.stream().map(Line::subtotal).reduce(BigDecimal.ZERO,BigDecimal::add); }
    BigDecimal discount() { return lines.stream().map(Line::discount).reduce(BigDecimal.ZERO,BigDecimal::add); }
    BigDecimal total() { return subtotal().subtract(discount()).add(shipping); }

    String version() {
        String payload = lines.stream().map(line->String.join(":",line.request().variantId().toString(),
                Integer.toString(line.request().quantity()),money(line.variant().basePrice()),
                money(line.variant().price()),line.variant().promotionIds().stream()
                        .map(UUID::toString).collect(Collectors.joining(","))))
                .sorted(Comparator.naturalOrder()).collect(Collectors.joining("|"))+"#"+money(shipping);
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(payload.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    private String money(BigDecimal amount) { return amount.stripTrailingZeros().toPlainString(); }
}
