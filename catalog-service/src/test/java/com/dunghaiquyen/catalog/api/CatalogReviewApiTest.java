package com.dunghaiquyen.catalog.api;

import com.dunghaiquyen.catalog.persistence.CatalogReviewRepository;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseBuilder;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseType;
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
    void filtersReviewsAcrossPagesAndUpdatesPublicSummaryAfterModeration() {
        var database = new EmbeddedDatabaseBuilder().generateUniqueName(true)
                .setType(EmbeddedDatabaseType.H2).build();
        try {
            JdbcClient jdbc = JdbcClient.create(database);
            jdbc.sql("create table products(id uuid primary key, name varchar(100))").update();
            jdbc.sql("""
                    create table product_reviews(
                        id uuid primary key, product_id uuid, user_ref uuid, order_item_ref uuid,
                        rating integer, title varchar(200), content varchar(1000), status varchar(20),
                        created_at timestamp default current_timestamp, updated_at timestamp
                    )
                    """).update();
            UUID product = UUID.randomUUID();
            jdbc.sql("insert into products(id, name) values(:id, 'Shirt')").param("id", product).update();
            var repository = new CatalogReviewRepository(jdbc);
            var api = new CatalogReviewApi(repository, RestClient.builder(), "http://sales", "token");
            UUID fiveStars = (UUID) repository.create(product, UUID.randomUUID(), UUID.randomUUID(), 5, null, null).get("id");
            UUID oneStar = (UUID) repository.create(product, UUID.randomUUID(), UUID.randomUUID(), 1, null, null).get("id");
            repository.create(product, UUID.randomUUID(), UUID.randomUUID(), 1, null, null);
            api.reviewStatus(fiveStars, new CatalogReviewApi.ReviewStatus("APPROVED"));
            api.reviewStatus(oneStar, new CatalogReviewApi.ReviewStatus("APPROVED"));

            var admin = api.adminReviews(1, 1, "APPROVED", 1);
            assertEquals(1, admin.data().size());
            assertEquals(oneStar, admin.data().getFirst().get("id"));
            assertEquals(1L, ((Map<?, ?>) admin.meta()).get("total"));
            assertEquals(2L, ((Map<?, ?>) api.adminReviews(1, 1, null, 1).meta()).get("total"));
            assertEquals(1, api.adminReviews(2, 1, null, 1).data().size());

            var publicReviews = api.publicReviews(product.toString(), 1, 5, 1);
            assertEquals(1, publicReviews.data().size());
            assertEquals(oneStar, publicReviews.data().getFirst().get("id"));
            assertEquals(Map.of("averageRating", 3.0, "reviewCount", 2L),
                    ((Map<?, ?>) publicReviews.meta()).get("reviewSummary"));

            api.reviewStatus(oneStar, new CatalogReviewApi.ReviewStatus("REJECTED"));
            var refreshed = api.publicReviews(product.toString(), 1, 5, 1);
            assertTrue(refreshed.data().isEmpty());
            assertEquals(0L, ((Map<?, ?>) refreshed.meta()).get("total"));
            assertEquals(Map.of("averageRating", 5.0, "reviewCount", 1L),
                    ((Map<?, ?>) refreshed.meta()).get("reviewSummary"));
            assertEquals(1, api.publicReviews(product.toString(), 1, 5, null).data().size());
            assertEquals(HttpStatus.BAD_REQUEST,
                    assertThrows(ResponseStatusException.class, () -> api.adminReviews(1, 5, null, 6)).getStatusCode());
        } finally {
            database.shutdown();
        }
    }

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
