package com.dunghaiquyen.catalog.api;

import com.dunghaiquyen.catalog.persistence.SalesPriorities;
import jakarta.validation.Valid;
import java.time.LocalDate;
import java.util.Comparator;
import java.util.List;
import java.util.UUID;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.web.bind.annotation.*;

@RestController
public class SalesPriorityApi {
    private final SalesPriorities priorities;

    public SalesPriorityApi(SalesPriorities priorities) {
        this.priorities = priorities;
    }

    @GetMapping("/api/v1/admin/inventory/sales-priorities")
    ApiResponse<SalesPriorities.Configuration> configuration() {
        return ApiResponse.ok(priorities.configuration());
    }

    @PatchMapping("/api/v1/admin/inventory/sales-priorities")
    ApiResponse<SalesPriorities.Configuration> update(@Valid @RequestBody SalesPriorities.Update input) {
        return ApiResponse.ok(priorities.update(input));
    }

    @GetMapping("/api/v1/admin/inventory/sales-priorities/candidates")
    ApiResponse<SalesPriorities.Candidates> candidates(@RequestParam(required=false) String keyword,
            @RequestParam(defaultValue="1") int page,
            @RequestParam(required=false) @DateTimeFormat(iso=DateTimeFormat.ISO.DATE) LocalDate from,
            @RequestParam(required=false) @DateTimeFormat(iso=DateTimeFormat.ISO.DATE) LocalDate through) {
        return ApiResponse.ok(priorities.candidates(keyword, page, from, through));
    }

    public record ChannelProductIds(SalesPriorities.Channel channel, List<UUID> productIds) {}

    /** Service-to-service read of one channel's list; InternalSecurityFilter guards every /internal/ path. */
    @GetMapping("/internal/v1/sales-priorities/{channel}/product-ids")
    ChannelProductIds channelProductIds(@PathVariable SalesPriorities.Channel channel) {
        return new ChannelProductIds(channel, priorities.productIdsForChannel(channel).stream()
                .sorted(Comparator.comparing(UUID::toString)).toList());
    }
}
