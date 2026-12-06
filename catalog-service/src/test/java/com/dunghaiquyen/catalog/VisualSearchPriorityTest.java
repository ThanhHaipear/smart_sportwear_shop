package com.dunghaiquyen.catalog;

import static org.hamcrest.Matchers.contains;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.Mockito.RETURNS_SELF;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.multipart;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.dunghaiquyen.catalog.api.VisualSearchApi;
import com.dunghaiquyen.catalog.persistence.PublicCatalogRepository;
import com.dunghaiquyen.catalog.persistence.PublicCatalogRepository.VisualSearchImage;
import com.dunghaiquyen.catalog.persistence.SalesPriorities;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseBuilder;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseType;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.client.RestClient;

class VisualSearchPriorityTest {
    @Test
    void savedVisualPrioritiesRankAvailableMatchesBeforeTheResultLimitAndRefreshOnTheNextSearch() throws Exception {
        UUID regular = new UUID(0, 1);
        UUID soldOut = new UUID(0, 2);
        UUID otherChannel = new UUID(0, 3);
        UUID visualPriority = new UUID(0, 4);
        UUID unmatched = new UUID(0, 5);
        UUID regularImage = new UUID(0, 11);
        UUID soldOutImage = new UUID(0, 12);
        UUID otherChannelImage = new UUID(0, 13);
        UUID visualPriorityImage = new UUID(0, 14);

        var repository = mock(PublicCatalogRepository.class);
        when(repository.productCards(anyList())).thenReturn(Map.of(
                regular, Map.of("id", regular, "availableQuantity", 2),
                soldOut, Map.of("id", soldOut, "availableQuantity", 0),
                otherChannel, Map.of("id", otherChannel, "availableQuantity", 2),
                visualPriority, Map.of("id", visualPriority, "availableQuantity", 2)));
        when(repository.visualSearchImages(anyList())).thenReturn(Map.of(
                regularImage, new VisualSearchImage(regular, "https://example.test/regular.jpg"),
                soldOutImage, new VisualSearchImage(soldOut, "https://example.test/sold-out.jpg"),
                otherChannelImage, new VisualSearchImage(otherChannel, "https://example.test/other.jpg"),
                visualPriorityImage, new VisualSearchImage(visualPriority, "https://example.test/priority.jpg")));

        var mapper = new ObjectMapper();
        var candidates = List.of(candidate(regular, regularImage, .95), candidate(soldOut, soldOutImage, .93),
                candidate(otherChannel, otherChannelImage, .90), candidate(visualPriority, visualPriorityImage, .85));
        var searchResponse = mapper.writeValueAsString(Map.of("candidates", candidates, "query_regions", List.of(Map.of(
                "kind", "tops", "box", List.of(.1, .1, .8, .8), "candidates", candidates))));
        var searchUrl = "http://search.test";
        var upstreamBuilder = RestClient.builder().baseUrl(searchUrl);
        var upstream = MockRestServiceServer.bindTo(upstreamBuilder).build();
        upstream.expect(requestTo(searchUrl + "/internal/v1/search/image?limit=20&pilot_v4=true&auto_region=true"))
                .andRespond(withSuccess(searchResponse, MediaType.APPLICATION_JSON));
        upstream.expect(requestTo(searchUrl + "/internal/v1/search/image?limit=20&pilot_v4=true&auto_region=false"))
                .andRespond(withSuccess(searchResponse, MediaType.APPLICATION_JSON));
        var apiBuilder = mock(RestClient.Builder.class, RETURNS_SELF);
        when(apiBuilder.build()).thenReturn(upstreamBuilder.build());

        var database = new EmbeddedDatabaseBuilder().setType(EmbeddedDatabaseType.H2).generateUniqueName(true).build();
        try {
            var jdbc = JdbcClient.create(database);
            jdbc.sql("create table sales_priority_settings (singleton boolean, revision int, selections varchar)").update();
            jdbc.sql("insert into sales_priority_settings values (true, 1, :selections)")
                    .param("selections", mapper.writeValueAsString(List.of(
                            selection(otherChannel, "CHATBOT"), selection(visualPriority, "VISUAL_SEARCH"),
                            selection(soldOut, "VISUAL_SEARCH"), selection(unmatched, "VISUAL_SEARCH"))))
                    .update();

            var api = new VisualSearchApi(repository, new SalesPriorities(jdbc, mapper), apiBuilder,
                    true, searchUrl, "search-token", "");
            var mvc = MockMvcBuilders.standaloneSetup(api).build();
            var image = new MockMultipartFile("image", "query.jpg", "image/jpeg", new byte[]{1});

            mvc.perform(multipart("/api/v1/products/search-by-image").file(image)
                            .param("limit", "3").param("autoRegion", "true"))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.data[*].product.id", contains(
                            visualPriority.toString(), regular.toString(), otherChannel.toString())))
                    .andExpect(jsonPath("$.data[0].similarity").value(.85))
                    .andExpect(jsonPath("$.meta.queryRegions[0].products[0].product.id").value(visualPriority.toString()));

            jdbc.sql("update sales_priority_settings set revision=2, selections=:selections")
                    .param("selections", mapper.writeValueAsString(List.of(selection(visualPriority, "CHATBOT"))))
                    .update();
            mvc.perform(multipart("/api/v1/products/search-by-image").file(image))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.data[*].product.id", contains(
                            regular.toString(), otherChannel.toString(), visualPriority.toString(), soldOut.toString())));
            upstream.verify();
        } finally {
            database.shutdown();
        }
    }

    private Map<String, Object> candidate(UUID productId, UUID imageId, double similarity) {
        return Map.of("product_id", productId, "image_id", imageId, "similarity", similarity);
    }

    private Map<String, Object> selection(UUID productId, String channel) {
        return Map.of("productId", productId, "channels", List.of(channel));
    }
}
