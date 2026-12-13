package com.dunghaiquyen.catalog;

import static org.hamcrest.Matchers.contains;
import static org.hamcrest.Matchers.empty;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.dunghaiquyen.catalog.api.SalesPriorityApi;
import com.dunghaiquyen.catalog.config.InternalSecurityFilter;
import com.dunghaiquyen.catalog.persistence.SalesPriorities;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabase;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseBuilder;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

class SalesPriorityInternalApiTest {
    private static final String PATH = "/internal/v1/sales-priorities/{channel}/product-ids";
    private static final UUID FIRST = new UUID(0, 1);
    private static final UUID SECOND = new UUID(0, 2);
    private static final UUID VISUAL_ONLY = new UUID(0, 3);

    private final ObjectMapper mapper = new ObjectMapper();
    private EmbeddedDatabase database;
    private JdbcClient jdbc;
    private MockMvc mvc;

    @BeforeEach
    void setUp() throws Exception {
        database = new EmbeddedDatabaseBuilder().setType(EmbeddedDatabaseType.H2).generateUniqueName(true).build();
        jdbc = JdbcClient.create(database);
        jdbc.sql("create table sales_priority_settings (singleton boolean, revision int, selections varchar)").update();
        jdbc.sql("insert into sales_priority_settings values (true, 1, :selections)")
                .param("selections", mapper.writeValueAsString(List.of(
                        selection(SECOND, "RECOMMENDATION", "CHATBOT"),
                        selection(VISUAL_ONLY, "VISUAL_SEARCH"),
                        selection(FIRST, "RECOMMENDATION"))))
                .update();
        var api = new SalesPriorityApi(new SalesPriorities(jdbc, mapper));
        mvc = MockMvcBuilders.standaloneSetup(api).addFilters(new InternalSecurityFilter("secret", mapper)).build();
    }

    @AfterEach
    void tearDown() {
        database.shutdown();
    }

    @Test
    void returnsOnlyTheRequestedChannelInStableOrder() throws Exception {
        mvc.perform(get(PATH, "RECOMMENDATION").header("X-Internal-Service-Token", "secret"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.channel").value("RECOMMENDATION"))
                .andExpect(jsonPath("$.productIds", contains(FIRST.toString(), SECOND.toString())));
    }

    @Test
    void returnsAnEmptyListWhenNoProductUsesTheChannel() throws Exception {
        mvc.perform(get(PATH, "PROMOTION").header("X-Internal-Service-Token", "secret"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.productIds", empty()));
    }

    @Test
    void rejectsMissingOrWrongServiceToken() throws Exception {
        mvc.perform(get(PATH, "RECOMMENDATION")).andExpect(status().isUnauthorized());
        mvc.perform(get(PATH, "RECOMMENDATION").header("X-Internal-Service-Token", "wrong"))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void rejectsAnUnknownChannel() throws Exception {
        mvc.perform(get(PATH, "NEWSLETTER").header("X-Internal-Service-Token", "secret"))
                .andExpect(status().isBadRequest());
    }

    private Map<String, Object> selection(UUID productId, String... channels) {
        return Map.of("productId", productId, "channels", List.of(channels));
    }
}
