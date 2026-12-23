package com.dunghaiquyen.catalog.api;

import java.net.http.HttpClient;
import java.time.Duration;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

@Component
public class InventoryActorNames {
    private final RestClient identity;
    public InventoryActorNames(@Value("${IDENTITY_API_BASE_URL:http://identity-service:8093}") String base,
            @Value("${SALES_INTERNAL_TOKEN:change-me}") String token) {
        var factory=new JdkClientHttpRequestFactory(HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build());
        factory.setReadTimeout(Duration.ofSeconds(2));
        identity=RestClient.builder().baseUrl(base).requestFactory(factory).defaultHeader("X-Internal-Service-Token",token).build();
    }
    public List<Map<String,Object>> enrich(List<Map<String,Object>> rows) {
        Map<String,String> names=new HashMap<>();
        for(var row:rows) {
            Object actor=row.get("createdById");
            row.put("createdByName",actor==null?"Hệ thống":names.computeIfAbsent(actor.toString(),this::name));
        }
        return rows;
    }
    private String name(String id) {
        try {
            var user=identity.get().uri("/internal/v1/users/{id}",id).retrieve().body(Map.class);
            if(user!=null && user.get("fullName") instanceof String name && !name.isBlank()) return name;
        } catch(RuntimeException unavailable) { /* Keep audit identity even when Identity is unavailable. */ }
        return id;
    }
}
