package com.dunghaiquyen.sales.identity;

import java.util.Map;
import java.util.List;
import java.util.Arrays;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

@Component
public class IdentityClient {
    private final RestClient client;
    public IdentityClient(RestClient.Builder builder,@Value("${sales.identity-base-url}")String baseUrl,
                          @Value("${sales.identity-token}")String token){
        this.client=builder.baseUrl(baseUrl).defaultHeader("X-Internal-Service-Token",token).build();
    }
    @SuppressWarnings("unchecked")
    public Map<String,Object> address(UUID userId,UUID addressId){
        return client.get().uri("/internal/v1/users/{userId}/addresses/{addressId}",userId,addressId)
                .retrieve().body(Map.class);
    }
    @SuppressWarnings("unchecked")
    public Map<String,Object> user(UUID userId){
        return client.get().uri("/internal/v1/users/{userId}",userId).retrieve().body(Map.class);
    }

    public List<UUID> matchingCustomerIds(String keyword) {
        UUID[] ids = client.get().uri(builder -> builder.path("/internal/v1/customers/matching-ids")
                .queryParam("keyword", "{keyword}").build(keyword)).retrieve().body(UUID[].class);
        return ids == null ? List.of() : Arrays.asList(ids);
    }
}
