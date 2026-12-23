package com.dunghaiquyen.catalog;

import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import com.dunghaiquyen.catalog.api.*;
import com.dunghaiquyen.catalog.config.*;
import com.dunghaiquyen.catalog.persistence.PublicCatalogRepository;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Base64;
import java.util.Map;
import java.util.UUID;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

class AdminInventorySecurityTest {
    private static final String SECRET="test-secret-for-inventory-jwt";
    private final UUID actor=UUID.randomUUID();
    private final ObjectMapper json=new ObjectMapper();
    private final PublicCatalogRepository repo=mock(PublicCatalogRepository.class);
    private final MockMvc mvc=MockMvcBuilders.standaloneSetup(new AdminCatalogApi(repo,mock(CatalogImageStorage.class),mock(InventoryActorNames.class)))
            .setControllerAdvice(new ApiErrors()).addFilters(new InternalSecurityFilter("internal",json,new AccessTokenVerifier(json,SECRET,""))).build();

    @Test void directApiRejectsAnonymousSpoofedHeadersAndInvalidTokens() throws Exception {
        mvc.perform(get("/api/v1/admin/inventory").header("X-User-Role","ADMIN").header("X-User-Id",actor).header("X-Internal-Service-Token","internal")).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/admin/inventory").header("Authorization",token("ADMIN",-1,SECRET))).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/admin/inventory").header("Authorization",token("ADMIN",60,"wrong-secret"))).andExpect(status().isUnauthorized());
        verifyNoInteractions(repo);
    }

    @Test void warehouseMayManageInventoryButNotProductsAndCustomersAreDenied() throws Exception {
        mvc.perform(get("/api/v1/admin/inventory").header("Authorization",token("WAREHOUSE_STAFF",60,SECRET))).andExpect(status().isOk());
        mvc.perform(get("/api/v1/admin/products").header("Authorization",token("WAREHOUSE_STAFF",60,SECRET))).andExpect(status().isForbidden());
        mvc.perform(get("/api/v1/admin/inventory").header("Authorization",token("CUSTOMER",60,SECRET))).andExpect(status().isForbidden());
    }

    @Test void validatesPositiveQuantityAndUsesSignedActorInsteadOfSpoofedHeader() throws Exception {
        UUID request=UUID.randomUUID(),variant=UUID.randomUUID();
        String body=json.writeValueAsString(Map.of("requestId",request,"variantId",variant,"quantity",-5));
        mvc.perform(post("/api/v1/admin/inventory/import").header("Authorization",token("ADMIN",60,SECRET)).contentType(MediaType.APPLICATION_JSON).content(body)).andExpect(status().isBadRequest());
        verifyNoInteractions(repo);
        body=json.writeValueAsString(Map.of("requestId",request,"variantId",variant,"quantity",5));
        mvc.perform(post("/api/v1/admin/inventory/import").header("Authorization",token("WAREHOUSE_STAFF",60,SECRET)).header("X-User-Id",UUID.randomUUID()).contentType(MediaType.APPLICATION_JSON).content(body)).andExpect(status().isCreated());
        verify(repo).changeStock(eq(request),eq(variant),eq(5),eq("IMPORT"),isNull(),eq(actor));
    }

    @Test void adjustmentEndpointRejectsImportType() throws Exception {
        var body=json.writeValueAsString(Map.of("requestId",UUID.randomUUID(),"variantId",UUID.randomUUID(),"quantity",1,"type","IMPORT"));
        mvc.perform(post("/api/v1/admin/inventory/adjust").header("Authorization",token("ADMIN",60,SECRET)).contentType(MediaType.APPLICATION_JSON).content(body)).andExpect(status().isBadRequest());
        verifyNoInteractions(repo);
    }

    private String token(String role,long ttl,String secret) throws Exception {
        var encoder=Base64.getUrlEncoder().withoutPadding();
        String header=encoder.encodeToString(json.writeValueAsBytes(Map.of("alg","HS512")));
        String payload=encoder.encodeToString(json.writeValueAsBytes(Map.of("sub",actor,"role",role,"type","access","exp",Instant.now().getEpochSecond()+ttl)));
        var mac=Mac.getInstance("HmacSHA512");mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8),"HmacSHA512"));
        return "Bearer "+header+"."+payload+"."+encoder.encodeToString(mac.doFinal((header+"."+payload).getBytes(StandardCharsets.US_ASCII)));
    }
}
