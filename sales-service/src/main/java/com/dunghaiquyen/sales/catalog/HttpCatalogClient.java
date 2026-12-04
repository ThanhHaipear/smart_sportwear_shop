package com.dunghaiquyen.sales.catalog;

import com.dunghaiquyen.sales.config.SalesProperties;
import com.dunghaiquyen.sales.domain.SalesModels.*;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.*;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.RestClient;

@Component
public class HttpCatalogClient implements CatalogClient {
    private final RestClient client;
    public HttpCatalogClient(RestClient.Builder builder, SalesProperties properties) {
        this.client=builder.baseUrl(properties.catalogBaseUrl()).defaultHeader("X-Internal-Service-Token",properties.catalogToken()).build();
    }
    @Override public VariantSnapshot snapshot(UUID id) {
        @SuppressWarnings("unchecked") Map<String,Object> r=client.get().uri("/internal/v1/variants/{id}/sale-snapshot",id).retrieve().body(Map.class);
        return fromSnapshot(id,data(r));
    }
    private VariantSnapshot fromSnapshot(UUID id,Map<String,Object> d) {
        BigDecimal price = new BigDecimal(String.valueOf(d.get("unitPrice")));
        UUID promotionId=d.get("promotionId")==null?null:uuid(d,"promotionId");
        List<UUID> promotionIds=d.get("promotionIds") instanceof List<?> ids
                ? ids.stream().map(Object::toString).map(UUID::fromString).toList()
                : promotionId==null?List.of():List.of(promotionId);
        return new VariantSnapshot(id,uuid(d,"productId"),str(d,"sku"),str(d,"productName"),
                str(d,"size"),str(d,"color"),price,
                "ACTIVE".equalsIgnoreCase(str(d,"productStatus")) && "ACTIVE".equalsIgnoreCase(str(d,"variantStatus")),
                Integer.parseInt(String.valueOf(d.getOrDefault("availableQuantity",0))),
                d.get("thumbnail") instanceof String thumbnail && !thumbnail.isBlank() ? thumbnail : null,
                d.get("basePrice")==null?price:new BigDecimal(String.valueOf(d.get("basePrice"))),
                promotionId,d.get("promotionName")==null?null:str(d,"promotionName"),promotionIds);
    }
    @Override public Map<UUID,VariantSnapshot> snapshots(List<UUID> ids) {
        if (ids.isEmpty()) return Map.of();
        record Batch(List<Map<String,Object>> data) {}
        Batch batch = client.post().uri("/internal/v1/variants/sale-snapshots").contentType(MediaType.APPLICATION_JSON)
                .body(Map.of("variantIds",ids.stream().distinct().toList())).retrieve().body(Batch.class);
        if (batch==null || batch.data()==null) throw new IllegalStateException("Catalog did not return a price quote");
        Map<UUID,VariantSnapshot> snapshots = new LinkedHashMap<>();
        for (Map<String,Object> entry : batch.data()) {
            VariantSnapshot snapshot = fromSnapshot(uuid(entry,"variantId"),entry);
            snapshots.put(snapshot.variantId(),snapshot);
        }
        return snapshots;
    }
    @Override public Reservation reserve(UUID orderId,List<OrderLineRequest> items) {
        Map<String,Object> body=Map.of("orderId",orderId,"idempotencyKey","sales-order:"+orderId,
                "items",items.stream().map(i->Map.of("variantId",i.variantId(),"quantity",i.quantity())).toList());
        try {
            @SuppressWarnings("unchecked") Map<String,Object> r=client.post().uri("/internal/v1/inventory/reservations")
                    .contentType(MediaType.APPLICATION_JSON).body(body).retrieve().body(Map.class);
            Map<String,Object> d=data(r);
            return new Reservation(uuid(d,"reservationId"),Instant.parse(str(d,"expiresAt")));
        } catch (HttpClientErrorException.Conflict conflict) {
            throw new IllegalArgumentException("Sản phẩm không còn đủ số lượng khả dụng", conflict);
        }
    }
    @Override public void confirm(UUID id, UUID actor) {
        client.post().uri("/internal/v1/inventory/reservations/{id}/confirm",id)
                .contentType(MediaType.APPLICATION_JSON).body(Map.of("actor", actor)).retrieve().toBodilessEntity();
    }
    @Override public void release(UUID id) { client.delete().uri("/internal/v1/inventory/reservations/{id}",id).retrieve().toBodilessEntity(); }

    public void restore(UUID orderId, UUID returnId, List<OrderLineRequest> lines) {
        record RestoreRequest(UUID orderId, UUID returnId, List<OrderLineRequest> lines) {}
        client.post().uri("/internal/v1/inventory/restorations").contentType(MediaType.APPLICATION_JSON)
                .body(new RestoreRequest(orderId, returnId, lines)).retrieve().toBodilessEntity();
    }
    @SuppressWarnings("unchecked") private Map<String,Object> data(Map<String,Object> r){Object d=r==null?null:r.get("data");return d instanceof Map? (Map<String,Object>)d:r;}
    private String str(Map<String,Object> m,String k){return Objects.toString(m.get(k),"");}
    private UUID uuid(Map<String,Object> m,String k){return UUID.fromString(str(m,k));}
}
