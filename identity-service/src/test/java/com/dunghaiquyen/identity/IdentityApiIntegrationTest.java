package com.dunghaiquyen.identity;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import com.dunghaiquyen.identity.security.JwtService;
import com.dunghaiquyen.identity.domain.IdentityModels.Role;

@SpringBootTest
@AutoConfigureMockMvc
class IdentityApiIntegrationTest {
    @Autowired MockMvc mvc; @Autowired ObjectMapper json; @Autowired JdbcTemplate jdbc; @Autowired JwtService jwt;

    @Test void disabledResetMailReturnsServiceUnavailable() throws Exception {
        mvc.perform(post("/api/v1/auth/forgot-password").contentType(MediaType.APPLICATION_JSON)
                .content("{\"email\":\"unknown@example.com\"}"))
                .andExpect(status().isServiceUnavailable());
    }

    @Test void registerLoginRefreshRotationAndReuseDetection() throws Exception {
        String register=mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON).content("""
          {"fullName":"Phase Seven","email":"phase7@example.com","password":"secret123","phone":"0901234567"}
          """)).andExpect(status().isCreated()).andExpect(jsonPath("$.data.user.passwordHash").doesNotExist()).andReturn().getResponse().getContentAsString();
        JsonNode first=json.readTree(register);String access=first.at("/data/tokens/accessToken").asText(),refresh=first.at("/data/tokens/refreshToken").asText();
        assertThat(access).isNotBlank();
        String rotated=mvc.perform(post("/api/v1/auth/refresh").contentType(MediaType.APPLICATION_JSON).content(json.writeValueAsString(java.util.Map.of("refreshToken",refresh))))
                .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
        assertThat(json.readTree(rotated).at("/data/refreshToken").asText()).isNotEqualTo(refresh);
        mvc.perform(post("/api/v1/auth/refresh").contentType(MediaType.APPLICATION_JSON).content(json.writeValueAsString(java.util.Map.of("refreshToken",refresh))))
                .andExpect(status().isUnauthorized());
        Integer active=jdbc.queryForObject("select count(*) from refresh_tokens where revoked_at is null",Integer.class);
        assertThat(active).isZero();
        mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON).content("{\"email\":\"phase7@example.com\",\"password\":\"secret123\"}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.user.role").value("CUSTOMER"));
    }

    @Test void adminRoleCheckRejectsCustomerAndAllowsAdmin() throws Exception {
        java.util.UUID customer=java.util.UUID.randomUUID(),admin=java.util.UUID.randomUUID();
        jdbc.update("insert into users(id,email,full_name,role_code) values(?,?,?,'CUSTOMER')",customer,"customer-role@example.com","Customer");
        jdbc.update("insert into users(id,email,full_name,role_code) values(?,?,?,'ADMIN')",admin,"admin-role@example.com","Admin");
        String body="{\"role\":\"SALES_STAFF\"}";
        mvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch("/api/v1/admin/users/"+customer+"/role").header("Authorization","Bearer "+jwt.access(customer,Role.CUSTOMER)).contentType(MediaType.APPLICATION_JSON).content(body)).andExpect(status().isForbidden());
        mvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch("/api/v1/admin/users/"+customer+"/role").header("Authorization","Bearer "+jwt.access(admin,Role.ADMIN)).contentType(MediaType.APPLICATION_JSON).content(body)).andExpect(status().isOk()).andExpect(jsonPath("$.data.role").value("SALES_STAFF"));
    }

    @Test
    @org.springframework.transaction.annotation.Transactional
    void salesStaffCanSearchCustomerByPhoneWithoutAccessToStaffAccounts() throws Exception {
        var sales = java.util.UUID.randomUUID();
        var warehouse = java.util.UUID.randomUUID();
        var customer = java.util.UUID.randomUUID();
        String insert = "insert into users(id,email,full_name,phone,role_code) values(?,?,?,?,?)";
        jdbc.update(insert, sales, "lookup-sales@example.com", "Sales Employee", "0912345678", "SALES_STAFF");
        jdbc.update(insert, warehouse, "lookup-warehouse@example.com", "Warehouse Employee", "0912345678", "WAREHOUSE_STAFF");
        jdbc.update(insert, customer, "lookup-customer@example.com", "Lookup Customer", "0912345678", "CUSTOMER");
        String path = "/api/v1/admin/customer-lookup";
        String bearer = "Bearer " + jwt.access(sales, Role.SALES_STAFF);
        mvc.perform(get(path).param("keyword", "12345678").header("Authorization", bearer))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.length()").value(1))
                .andExpect(jsonPath("$.data[0].id").value(customer.toString()))
                .andExpect(jsonPath("$.data[0].role").doesNotExist());
        mvc.perform(get(path).param("keyword", "LOOKUP").header("Authorization", bearer))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.length()").value(1));
        mvc.perform(get("/internal/v1/customers/matching-ids").param("keyword", "0912 345 678")
                        .header("X-Internal-Service-Token", "test-sales-token"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0]").value(customer.toString()));
        mvc.perform(get(path).param("keyword", "%%").header("Authorization", bearer))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.length()").value(0));
        mvc.perform(get(path + "/" + customer).header("Authorization", bearer))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.email").value("lookup-customer@example.com"));
        mvc.perform(get(path + "/" + sales).header("Authorization", bearer)).andExpect(status().isNotFound());
        mvc.perform(get(path).param("keyword", "lookup").header("Authorization", "Bearer " + jwt.access(warehouse, Role.WAREHOUSE_STAFF)))
                .andExpect(status().isForbidden());
        mvc.perform(get("/api/v1/admin/users").header("Authorization", bearer)).andExpect(status().isForbidden());
    }

    @Test
    @org.springframework.transaction.annotation.Transactional
    void adminCreatesStaffWithAssignedRoleAndStaffCannotProvisionAccounts() throws Exception {
        var admin = java.util.UUID.randomUUID();
        var warehouse = java.util.UUID.randomUUID();
        jdbc.update("insert into users(id,email,full_name,role_code) values(?,?,?,'ADMIN')",
                admin, "staff-creator@example.com", "Admin");
        jdbc.update("insert into users(id,email,full_name,role_code) values(?,?,?,'WAREHOUSE_STAFF')",
                warehouse, "staff-existing@example.com", "Warehouse");

        String body = """
                {"fullName":"Order employee","email":"staff-orders@example.com","password":"testPassword123","role":"SALES_STAFF"}
                """;
        mvc.perform(post("/api/v1/admin/users").header("Authorization", "Bearer " + jwt.access(warehouse, Role.WAREHOUSE_STAFF))
                .contentType(MediaType.APPLICATION_JSON).content(body)).andExpect(status().isForbidden());
        mvc.perform(post("/api/v1/admin/users").header("Authorization", "Bearer " + jwt.access(admin, Role.ADMIN))
                .contentType(MediaType.APPLICATION_JSON).content(body.replace("SALES_STAFF", "ADMIN")))
                .andExpect(status().isBadRequest());
        mvc.perform(post("/api/v1/admin/users").header("Authorization", "Bearer " + jwt.access(admin, Role.ADMIN))
                .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isCreated()).andExpect(jsonPath("$.data.role").value("SALES_STAFF"))
                .andExpect(jsonPath("$.data.passwordHash").doesNotExist());
        mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON).content("""
                {"email":"staff-orders@example.com","password":"testPassword123"}
                """)).andExpect(status().isOk()).andExpect(jsonPath("$.data.user.role").value("SALES_STAFF"));
    }
}
