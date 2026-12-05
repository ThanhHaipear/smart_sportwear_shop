package com.dunghaiquyen.catalog.api;

import com.dunghaiquyen.catalog.persistence.InventoryDocuments;
import com.dunghaiquyen.catalog.persistence.InventoryReports;
import com.dunghaiquyen.catalog.persistence.InventoryUnits;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Positive;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1/admin/inventory")
public class AdminInventoryApi {
    private static final int PAGE_SIZE = 25;
    private final InventoryDocuments documents;
    private final InventoryReports reports;
    private final InventoryUnits units;

    public AdminInventoryApi(InventoryDocuments documents, InventoryReports reports, InventoryUnits units) {
        this.documents = documents;
        this.reports = reports;
        this.units = units;
    }

    @GetMapping("/quantity-units/{variantId}")
    ApiResponse<InventoryUnits.Settings> quantityUnits(@PathVariable UUID variantId) {
        return ApiResponse.ok(units.get(variantId));
    }

    @PatchMapping("/quantity-units/{variantId}")
    ApiResponse<InventoryUnits.Settings> updateQuantityUnits(@PathVariable UUID variantId,
            @Valid @RequestBody InventoryUnits.Update input) {
        return ApiResponse.ok(units.update(variantId, input));
    }

    @GetMapping("/documents")
    ApiResponse<List<InventoryDocuments.Header>> documents(@RequestParam(defaultValue="1") int page) {
        int current = page(page);
        return ApiResponse.ok(documents.list(PAGE_SIZE, offset(current)), meta(current, documents.count()));
    }

    @GetMapping("/document-register")
    ApiResponse<List<InventoryDocuments.RegisterEntry>> documentRegister(@RequestParam(defaultValue="1") int page) {
        int current = page(page);
        return ApiResponse.ok(documents.register(PAGE_SIZE, offset(current)), meta(current, documents.registerCount()));
    }

    @GetMapping("/documents/{id}")
    ApiResponse<InventoryDocuments.Document> document(@PathVariable UUID id) {
        return ApiResponse.ok(documents.get(id));
    }

    @PostMapping("/documents")
    ApiResponse<InventoryDocuments.Document> create(@RequestHeader("X-User-Id") UUID actor,
                                                     @Valid @RequestBody InventoryDocuments.Draft draft) {
        return ApiResponse.ok(documents.create(draft, actor));
    }

    @PatchMapping("/documents/{id}")
    ApiResponse<InventoryDocuments.Document> edit(@PathVariable UUID id, @Valid @RequestBody InventoryDocuments.Edit edit) {
        return ApiResponse.ok(documents.edit(id, edit));
    }

    public record PostDocument(@Positive int revision) {}

    @PostMapping("/documents/{id}/post")
    ApiResponse<InventoryDocuments.Document> post(@PathVariable UUID id, @RequestHeader("X-User-Id") UUID actor,
                                                   @Valid @RequestBody PostDocument input) {
        return ApiResponse.ok(documents.post(id, input.revision(), actor));
    }

    @GetMapping("/ledger")
    ApiResponse<List<InventoryReports.Entry>> ledger(@RequestParam(defaultValue="1") int page,
            @RequestParam(required=false) LocalDate from, @RequestParam(required=false) LocalDate through,
            @RequestParam(required=false) UUID variant, @RequestParam(required=false) String kind,
            @RequestParam(required=false) String keyword) {
        int current = page(page);
        var filter = new InventoryReports.Filter(from, through, variant, kind, keyword);
        return ApiResponse.ok(reports.entries(filter, PAGE_SIZE, offset(current)), meta(current, reports.count(filter)));
    }

    @GetMapping("/balance-report")
    ApiResponse<InventoryReports.Summary> summary(@RequestParam(required=false) UUID variant,
            @RequestParam(required=false) LocalDate from, @RequestParam(required=false) LocalDate through) {
        return ApiResponse.ok(reports.summary(new InventoryReports.Filter(from, through, variant, null, null)));
    }

    @GetMapping("/batches")
    ApiResponse<List<InventoryReports.Batch>> batches(@RequestParam(defaultValue="1") int page,
            @RequestParam(required=false) UUID variant, @RequestParam(required=false) String keyword) {
        int current = page(page);
        var filter = new InventoryReports.Filter(null, null, variant, null, keyword);
        return ApiResponse.ok(reports.batches(filter, PAGE_SIZE, offset(current)), meta(current, reports.batchCount(filter)));
    }

    @GetMapping("/adjustment-batches")
    ApiResponse<List<InventoryReports.AdjustmentBatch>> adjustmentBatches(@RequestParam UUID variant) {
        return ApiResponse.ok(reports.adjustmentBatches(variant));
    }

    @GetMapping("/online-sales/{id}")
    ApiResponse<Map<String, Object>> onlineSale(@PathVariable UUID id) {
        var recordedAt = reports.onlineSaleRecordedAt(id);
        if (recordedAt == null) throw new NotFoundException("Đơn chưa có ghi nhận xuất kho");
        return ApiResponse.ok(Map.of("recordedAt", recordedAt));
    }

    private static int page(int page) { return Math.max(1, Math.min(page, Integer.MAX_VALUE / PAGE_SIZE)); }
    private static int offset(int page) { return (page - 1) * PAGE_SIZE; }
    private static Map<String, Object> meta(int page, long total) {
        return Map.of("page", page, "limit", PAGE_SIZE, "total", total, "totalPages", (total + PAGE_SIZE - 1) / PAGE_SIZE);
    }
}
