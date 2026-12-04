package com.dunghaiquyen.catalog.api;

import com.dunghaiquyen.catalog.persistence.DiscountRepository;
import com.dunghaiquyen.catalog.persistence.DiscountRepository.Draft;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/v1/admin/discounts")
public class DiscountApi {
    private final DiscountRepository discounts;
    public DiscountApi(DiscountRepository discounts) { this.discounts = discounts; }

    @GetMapping
    public ApiResponse<List<Map<String,Object>>> list(@RequestHeader("X-User-Role") String role) {
        requireAdmin(role);
        return ApiResponse.ok(discounts.list());
    }

    @GetMapping("/{id}")
    public ApiResponse<Map<String,Object>> get(@RequestHeader("X-User-Role") String role, @PathVariable UUID id) {
        requireAdmin(role);
        return ApiResponse.ok(discounts.get(id));
    }

    @GetMapping("/{id}/history")
    public ApiResponse<List<Map<String,Object>>> history(@RequestHeader("X-User-Role") String role, @PathVariable UUID id) {
        requireAdmin(role);
        return ApiResponse.ok(discounts.history(id));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Map<String,Object>> delete(@RequestHeader("X-User-Role") String role,
            @RequestHeader("X-User-Id") UUID actor, @PathVariable UUID id, @RequestParam Long version) {
        requireAdmin(role);
        return ApiResponse.ok(discounts.delete(id,actor,version));
    }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public ApiResponse<Map<String,Object>> create(@RequestHeader("X-User-Role") String role,
            @RequestHeader("X-User-Id") UUID actor, @RequestBody Draft draft) {
        requireAdmin(role);
        return ApiResponse.ok(discounts.save(null,actor,draft));
    }

    @PatchMapping("/{id}")
    public ApiResponse<Map<String,Object>> edit(@RequestHeader("X-User-Role") String role,
            @RequestHeader("X-User-Id") UUID actor, @PathVariable UUID id, @RequestBody Draft draft) {
        requireAdmin(role);
        return ApiResponse.ok(discounts.save(id,actor,draft));
    }

    @PostMapping("/preview")
    public ApiResponse<Map<String,Object>> preview(@RequestHeader("X-User-Role") String role,
            @RequestParam(required=false) UUID id, @RequestBody Draft draft) {
        requireAdmin(role);
        return ApiResponse.ok(discounts.preview(id,draft));
    }

    public record StatusChange(Long version, Boolean enabled) {}

    @PostMapping("/{id}/status")
    public ApiResponse<Map<String,Object>> status(@RequestHeader("X-User-Role") String role,
            @RequestHeader("X-User-Id") UUID actor, @PathVariable UUID id, @RequestBody StatusChange change) {
        requireAdmin(role);
        if (change.enabled()==null) throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"An enabled value is required");
        return ApiResponse.ok(discounts.changeStatus(id,actor,change.version(),change.enabled()));
    }

    private void requireAdmin(String role) {
        if (!"ADMIN".equals(role)) throw new ResponseStatusException(HttpStatus.FORBIDDEN,"Admin role required");
    }
}
