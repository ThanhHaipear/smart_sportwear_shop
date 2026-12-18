package com.dunghaiquyen.sales.domain;

import com.dunghaiquyen.sales.catalog.CatalogClient;
import com.dunghaiquyen.sales.domain.SalesModels.OrderLineRequest;
import com.dunghaiquyen.sales.domain.SalesModels.VariantSnapshot;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.stereotype.Service;

@Service
public class CheckoutApplicationService {
    private final CartApplicationService carts; private final CatalogClient catalog;
    public CheckoutApplicationService(CartApplicationService carts,CatalogClient catalog){this.carts=carts;this.catalog=catalog;}
    public List<OrderLineRequest> lines(UUID user,List<UUID> cartItemIds,UUID buyNowVariantId,Integer buyNowQuantity){
        if(buyNowVariantId!=null)return List.of(new OrderLineRequest(buyNowVariantId,buyNowQuantity==null?1:buyNowQuantity));
        return carts.orderLines(user,cartItemIds);
    }
    /** Cart rows behind an order; empty for "buy now", which must leave the cart alone. */
    public List<SalesModels.CartLine> cartLines(UUID user,List<UUID> cartItemIds,UUID buyNowVariantId){
        return buyNowVariantId!=null?List.of():carts.cartLines(user,cartItemIds);
    }
    public Map<String,Object> preview(UUID user,List<UUID> cartItemIds,UUID buyNowVariantId,Integer buyNowQuantity){
        return response(CheckoutQuote.read(catalog,lines(user,cartItemIds,buyNowVariantId,buyNowQuantity),BigDecimal.ZERO));
    }

    static Map<String,Object> response(CheckoutQuote quote){
        List<Map<String,Object>> items=new ArrayList<>();
        for(CheckoutQuote.Line line:quote.lines()){
            VariantSnapshot snapshot=line.variant();
            Map<String,Object> item=new LinkedHashMap<>();item.put("variantId",snapshot.variantId());item.put("productId",snapshot.productId());
            item.put("productName",snapshot.productName());item.put("sku",snapshot.sku());item.put("quantity",line.request().quantity());
            item.put("unitPrice",snapshot.price());item.put("lineTotal",line.total());item.put("valid",line.available());
            item.put("baseUnitPrice",snapshot.basePrice());item.put("discountAmount",line.discount());
            item.put("promotionName",snapshot.promotionName());
            item.put("promotionIds",snapshot.promotionIds());
            item.put("errorMessage",line.available()?null:"Sản phẩm không còn đủ tồn kho");items.add(item);
        }
        Map<String,Object> response=new LinkedHashMap<>();response.put("items",items);response.put("subtotal",quote.subtotal());
        response.put("discountAmount",quote.discount());response.put("shippingFee",quote.shipping());response.put("totalAmount",quote.total());
        response.put("quoteVersion",quote.version());response.put("canCheckout",quote.available());return response;
    }
}
