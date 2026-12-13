package com.dunghaiquyen.catalog.api;

import com.dunghaiquyen.catalog.domain.InventoryReservationService;
import com.dunghaiquyen.catalog.domain.InventoryReservationService.ReservationRequest;
import com.dunghaiquyen.catalog.domain.InventoryReservationService.ReservationResponse;
import com.dunghaiquyen.catalog.persistence.CatalogRepository;
import com.dunghaiquyen.catalog.persistence.InventoryLedger.ReturnLine;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import java.util.Map;
import java.util.List;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/internal/v1")
public class CatalogApi {
    private final CatalogRepository repository;
    private final InventoryReservationService reservations;

    public CatalogApi(CatalogRepository repository, InventoryReservationService reservations) {
        this.repository = repository;
        this.reservations = reservations;
    }

    @GetMapping("/variants/{id}/sale-snapshot")
    public CatalogRepository.PromotionSnapshot saleSnapshot(@PathVariable UUID id) {
        return repository.promotionSnapshots(List.of(id)).stream().findFirst()
                .orElseThrow(() -> new NotFoundException("Variant not found"));
    }

    public record SaleSnapshotsRequest(List<UUID> variantIds) {}

    @PostMapping("/variants/sale-snapshots")
    public ApiResponse<List<CatalogRepository.PromotionSnapshot>> saleSnapshots(@RequestBody SaleSnapshotsRequest request) {
        if (request.variantIds()==null || request.variantIds().size()>500
                || request.variantIds().stream().anyMatch(java.util.Objects::isNull)) {
            throw new org.springframework.web.server.ResponseStatusException(HttpStatus.BAD_REQUEST,"Invalid variant IDs");
        }
        return ApiResponse.ok(repository.promotionSnapshots(request.variantIds()));
    }

    @GetMapping("/products/{id}/index-document")
    public Map<String, Object> indexDocument(@PathVariable UUID id) {
        return repository.findIndexDocument(id).orElseThrow(() -> new NotFoundException("Product not found"));
    }

    public record BatchIndexRequest(@jakarta.validation.constraints.NotEmpty
            @jakarta.validation.constraints.Size(max=20)
            java.util.List<@jakarta.validation.constraints.NotNull UUID> productIds) {}

    @PostMapping("/products/index-documents")
    public java.util.List<Map<String,Object>> indexDocuments(@Valid @RequestBody BatchIndexRequest request){
        return repository.findIndexDocuments(request.productIds());
    }

    @PostMapping("/inventory/reservations")
    @ResponseStatus(HttpStatus.CREATED)
    public ReservationResponse reserve(@Valid @RequestBody ReservationRequest request) {
        return reservations.reserve(request);
    }

    @PostMapping("/inventory/reservations/{id}/confirm")
    public ReservationResponse confirm(@PathVariable UUID id, @RequestBody(required=false) ReservationConfirmation input) {
        return reservations.confirm(id, input == null ? null : input.actor());
    }

    public record ReservationConfirmation(UUID actor) {}

    @DeleteMapping("/inventory/reservations/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void release(@PathVariable UUID id) { reservations.release(id); }

    public record StockReturnRequest(@NotNull UUID orderId, UUID returnId,
                                     @NotNull List<@NotNull @Valid ReturnLine> lines) {}

    @PostMapping("/inventory/restorations")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void restore(@Valid @RequestBody StockReturnRequest request) {
        reservations.restore(request.orderId(), request.returnId(), request.lines());
    }
}
