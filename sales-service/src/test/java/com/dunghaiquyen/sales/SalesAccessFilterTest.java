package com.dunghaiquyen.sales;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import com.dunghaiquyen.sales.security.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.*;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.junit.jupiter.api.Test;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.bind.annotation.*;

class SalesAccessFilterTest {
    final String secret="test-access-secret-at-least-32-bytes";
    final UUID user=UUID.randomUUID();
    final ObjectMapper json=new ObjectMapper();
    final MockMvc mvc=MockMvcBuilders.standaloneSetup(new Echo()).addFilters(new SalesAccessFilter(new AccessTokenVerifier(json,secret,""),json,"internal")).build();
    @RestController static class Echo {
        @GetMapping({"/api/v1/admin/orders","/api/v1/orders/me","/api/v1/cart","/internal/test"})
        Map<String,String> echo(@RequestHeader(value="X-User-Id",required=false) String user){return Map.of("user",Objects.toString(user,"guest"));}
    }
    @Test void directAdminRequiresVerifiedAdminToken() throws Exception {
        mvc.perform(get("/api/v1/admin/orders").header("X-User-Role","ADMIN").header("X-User-Id",user)).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/admin/orders").header("Authorization",token("CUSTOMER",60,secret))).andExpect(status().isForbidden());
        mvc.perform(get("/api/v1/admin/orders").header("Authorization",token("ADMIN",60,secret))).andExpect(status().isOk());
    }
    @Test void rejectsExpiredAndInvalidSignaturesAndIgnoresSpoofedIdentity() throws Exception {
        mvc.perform(get("/api/v1/orders/me").header("Authorization",token("CUSTOMER",-1,secret))).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/orders/me").header("Authorization",token("CUSTOMER",60,"wrong"))).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/orders/me").header("Authorization",token("CUSTOMER",60,secret)).header("X-User-Id",UUID.randomUUID())).andExpect(status().isOk()).andExpect(jsonPath("$.user").value(user.toString()));
    }
    @Test void guestCartRemainsAvailableWithoutTrustingIdentityHeaders() throws Exception {
        mvc.perform(get("/api/v1/cart").header("X-User-Id",user)).andExpect(status().isOk()).andExpect(jsonPath("$.user").value("guest"));
    }
    @Test void internalApiRequiresServiceToken() throws Exception {
        mvc.perform(get("/internal/test")).andExpect(status().isUnauthorized());
        mvc.perform(get("/internal/test").header("X-Internal-Service-Token","internal")).andExpect(status().isOk());
    }
    String token(String role,long ttl,String key) throws Exception {
        var e=Base64.getUrlEncoder().withoutPadding();
        String data=e.encodeToString(json.writeValueAsBytes(Map.of("alg","HS512")))+"."+e.encodeToString(json.writeValueAsBytes(Map.of("sub",user,"role",role,"type","access","exp",Instant.now().getEpochSecond()+ttl)));
        var mac=Mac.getInstance("HmacSHA512");mac.init(new SecretKeySpec(key.getBytes(StandardCharsets.UTF_8),"HmacSHA512"));
        return "Bearer "+data+"."+e.encodeToString(mac.doFinal(data.getBytes(StandardCharsets.US_ASCII)));
    }
}
