package com.dunghaiquyen.catalog.api;

import com.dunghaiquyen.catalog.persistence.CatalogReviewRepository;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/v1")
public class CatalogReviewApi {
    private final CatalogReviewRepository repository; private final RestClient sales; private final String token;
    public CatalogReviewApi(CatalogReviewRepository repository,RestClient.Builder builder,@Value("${app.sales-base-url:http://localhost:8094}")String salesBase,@Value("${app.sales-token:change-me}")String token){this.repository=repository;this.sales=builder.baseUrl(salesBase).build();this.token=token;}
    public record CreateReview(Integer rating,String title,String content,UUID orderItemId){}
    public record ReviewStatus(String status){}
    public record ReviewEligibility(boolean eligible, String reviewStatus) {}
    @GetMapping("/products/{product}/reviews")
    public ApiResponse<List<Map<String, Object>>> publicReviews(@PathVariable String product,
            @RequestParam(defaultValue="1") int page, @RequestParam(defaultValue="20") int limit,
            @RequestParam(required=false) Integer rating) {
        validateRating(rating);
        UUID id = repository.productId(product);
        int p = Math.max(1, page), l = Math.max(1, Math.min(limit, 100));
        Map<String, Object> summary = repository.reviewSummary(id);
        long total = rating == null ? ((Number) summary.get("reviewCount")).longValue() : repository.count(id, "APPROVED", rating);
        Map<String, Object> metadata = new HashMap<>(meta(p, l, total));
        metadata.put("reviewSummary", summary);
        return ApiResponse.ok(repository.list(id, "APPROVED", rating, l, (p - 1) * l), metadata);
    }
    @GetMapping("/me/products/{product}/review-eligibility")
    public ApiResponse<ReviewEligibility> eligibility(@RequestHeader("X-User-Id") UUID user, @PathVariable String product) {
        UUID id = repository.productId(product);
        String status = repository.findReviewStatus(id, user).orElse(null);
        return ApiResponse.ok(new ReviewEligibility(status == null && deliveredOrderItem(user, id, null).isPresent(), status));
    }

    @PostMapping("/products/{product}/reviews")
    @ResponseStatus(HttpStatus.CREATED)
    public ApiResponse<Map<String, Object>> create(@RequestHeader("X-User-Id") UUID user,
            @PathVariable String product, @RequestBody CreateReview body) {
        if (body.rating() == null || body.rating() < 1 || body.rating() > 5
                || (body.title() != null && body.title().length() > 200)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid review rating or title");
        }
        UUID id = repository.productId(product);
        UUID item = deliveredOrderItem(user, id, body.orderItemId()).orElseThrow(() ->
                new ResponseStatusException(HttpStatus.FORBIDDEN, "Only delivered purchases can be reviewed"));
        try {
            return ApiResponse.ok(repository.create(id, user, item, body.rating(), body.title(), body.content()));
        } catch (DuplicateKeyException error) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "Product already reviewed", error);
        }
    }

    private Optional<UUID> deliveredOrderItem(UUID user, UUID product, UUID orderItem) {
        Map<?, ?> result = sales.get().uri(uri -> uri.path("/internal/v1/reviews/eligibility")
                .queryParam("userId", user).queryParam("productId", product)
                .queryParamIfPresent("orderItemId", Optional.ofNullable(orderItem)).build())
                .header("X-Internal-Service-Token", token).retrieve().body(Map.class);
        if (result == null || !Boolean.TRUE.equals(result.get("eligible"))) return Optional.empty();
        return Optional.of(UUID.fromString(String.valueOf(result.get("orderItemId"))));
    }
    @GetMapping("/admin/reviews")
    public ApiResponse<List<Map<String, Object>>> adminReviews(@RequestParam(defaultValue="1") int page,
            @RequestParam(defaultValue="20") int limit, @RequestParam(required=false) String status,
            @RequestParam(required=false) Integer rating) {
        validateRating(rating);
        int p = Math.max(1, page), l = Math.max(1, Math.min(limit, 100));
        long total = repository.count(null, status, rating);
        return ApiResponse.ok(repository.list(null, status, rating, l, (p - 1) * l), meta(p, l, total));
    }

    private void validateRating(Integer rating) {
        if (rating != null && (rating < 1 || rating > 5)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Rating must be between 1 and 5");
        }
    }
    @GetMapping("/admin/reviews/{id}") public ApiResponse<Map<String,Object>> review(@PathVariable UUID id){return ApiResponse.ok(repository.detail(id));}
    @PatchMapping("/admin/reviews/{id}/status") public ApiResponse<Map<String,Object>> reviewStatus(@PathVariable UUID id,@RequestBody ReviewStatus body){return ApiResponse.ok(repository.status(id,body.status()));}
    private Map<String,Object> meta(int page,int limit,long total){return Map.of("page",page,"limit",limit,"total",total,"totalPages",total==0?0:(total+limit-1)/limit);}
}
