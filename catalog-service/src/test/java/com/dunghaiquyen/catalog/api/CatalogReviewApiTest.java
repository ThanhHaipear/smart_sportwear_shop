package com.dunghaiquyen.catalog.api;

import com.dunghaiquyen.catalog.persistence.CatalogReviewRepository;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.*;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

class CatalogReviewApiTest {
    @Test
    void onlyTheCustomerWithADeliveredOrderCanSubmit() {
        UUID product = UUID.randomUUID();
        UUID buyer = UUID.randomUUID();
        UUID otherCustomer = UUID.randomUUID();
        UUID item = UUID.randomUUID();
        CatalogReviewRepository repository = mock(CatalogReviewRepository.class);
        when(repository.productId("shirt")).thenReturn(product);
        when(repository.create(product, buyer, item, 5, null, null)).thenReturn(Map.of("status", "PENDING"));
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer sales = MockRestServiceServer.bindTo(builder).build();
        var api = new CatalogReviewApi(repository, builder, "http://sales", "sales-token");
        var review = new CatalogReviewApi.CreateReview(5, null, null, null);

        expectOrderLookup(sales, product, otherCustomer, """
                {"eligible":false,"orderItemId":""}
                """);
        expectOrderLookup(sales, product, otherCustomer, """
                {"eligible":false,"orderItemId":""}
                """);
        String deliveredPurchase = """
                {"eligible":true,"orderItemId":"%s"}
                """.formatted(item);
        expectOrderLookup(sales, product, buyer, deliveredPurchase);
        expectOrderLookup(sales, product, buyer, deliveredPurchase);

        assertFalse(api.eligibility(otherCustomer, "shirt").data().eligible());
        var rejection = assertThrows(ResponseStatusException.class, () -> api.create(otherCustomer, "shirt", review));
        assertEquals(HttpStatus.FORBIDDEN, rejection.getStatusCode());
        assertTrue(api.eligibility(buyer, "shirt").data().eligible());
        assertEquals("PENDING", api.create(buyer, "shirt", review).data().get("status"));
        verify(repository, times(1)).create(any(), any(), any(), anyInt(), any(), any());
        sales.verify();
    }

    private void expectOrderLookup(MockRestServiceServer sales, UUID product, UUID user, String body) {
        sales.expect(requestTo("http://sales/internal/v1/reviews/eligibility?userId=" + user + "&productId=" + product))
                .andExpect(header("X-Internal-Service-Token", "sales-token"))
                .andRespond(withSuccess(body, MediaType.APPLICATION_JSON));
    }
}
