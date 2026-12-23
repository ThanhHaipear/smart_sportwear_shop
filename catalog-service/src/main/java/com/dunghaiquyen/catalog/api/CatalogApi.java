package com.dunghaiquyen.catalog.api;

import com.dunghaiquyen.catalog.domain.InventoryReservationService;
import com.dunghaiquyen.catalog.domain.InventoryReservationService.ReservationRequest;
import com.dunghaiquyen.catalog.domain.InventoryReservationService.ReservationResponse;
import com.dunghaiquyen.catalog.domain.InventoryReservationService.ReservationLine;
import com.dunghaiquyen.catalog.persistence.CatalogRepository;
import jakarta.validation.Valid;
import java.util.Map;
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
    public CatalogRepository.SaleSnapshot saleSnapshot(@PathVariable UUID id) {
        return repository.findSaleSnapshot(id).orElseThrow(() -> new NotFoundException("Variant not found"));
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
    public ReservationResponse confirm(@PathVariable UUID id) { return reservations.confirm(id); }

    @PostMapping("/inventory/orders/{id}/restore")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void restoreCancelledOrder(@PathVariable UUID id,@Valid @RequestBody(required=false) RestoreOrderRequest body) {
        reservations.restoreCancelledOrder(id,body==null?java.util.List.of():body.items());
    }

    public record RestoreOrderRequest(@jakarta.validation.constraints.NotEmpty java.util.List<@Valid ReservationLine> items) {}

    public record RestockReturnRequest(@jakarta.validation.constraints.NotNull UUID orderId,
            @jakarta.validation.constraints.NotNull UUID returnId,@jakarta.validation.constraints.NotNull UUID variantId,
            @jakarta.validation.constraints.Positive int quantity) {}
    @PostMapping("/inventory/returns/{id}/restock")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void restockReturn(@PathVariable UUID id,@Valid @RequestBody RestockReturnRequest body){
        reservations.restockReturn(id,body.orderId(),body.returnId(),body.variantId(),body.quantity());
    }

    @DeleteMapping("/inventory/reservations/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void release(@PathVariable UUID id) { reservations.release(id); }
}
