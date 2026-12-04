package com.dunghaiquyen.sales.catalog;

import com.dunghaiquyen.sales.domain.SalesModels.*;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.function.Function;
import java.util.stream.Collectors;

public interface CatalogClient {
    VariantSnapshot snapshot(UUID variantId);
    default Map<UUID,VariantSnapshot> snapshots(List<UUID> ids) {
        return ids.stream().distinct().map(this::snapshot)
                .collect(Collectors.toMap(VariantSnapshot::variantId,Function.identity()));
    }
    Reservation reserve(UUID orderId, List<OrderLineRequest> items);
    void confirm(UUID reservationId, UUID actor);
    void release(UUID reservationId);
}
