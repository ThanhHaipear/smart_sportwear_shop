package com.dunghaiquyen.identity;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.mail.MailSendException;
import org.springframework.mail.SimpleMailMessage;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.verify;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest(properties = {"spring.datasource.url=jdbc:h2:mem:passwordflow;MODE=PostgreSQL;DB_CLOSE_DELAY=-1", "app.password-reset.mail-enabled=true", "management.health.mail.enabled=false"})
@AutoConfigureMockMvc
class PasswordFlowTest {
    @Autowired MockMvc mvc;
    @Autowired ObjectMapper json;
    @MockitoBean JavaMailSender mail;

    @Test void resetEmailContainsUsableOneTimeToken() throws Exception {
        var email = "reset-flow@example.com";
        register(email);
        mvc.perform(post("/api/v1/auth/forgot-password").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsString(java.util.Map.of("email", email))))
                .andExpect(status().isOk());
        ArgumentCaptor<SimpleMailMessage> message = ArgumentCaptor.forClass(SimpleMailMessage.class);
        verify(mail).send(message.capture());
        assertThat(message.getValue().getTo()).containsExactly(email);
        var token = message.getValue().getText().split("\\?token=")[1].split("\\n")[0];
        var reset = json.writeValueAsString(java.util.Map.of("token", token, "newPassword", "updated123"));
        mvc.perform(post("/api/v1/auth/reset-password").contentType(MediaType.APPLICATION_JSON).content(reset)).andExpect(status().isOk());
        mvc.perform(post("/api/v1/auth/reset-password").contentType(MediaType.APPLICATION_JSON).content(reset)).andExpect(status().isUnprocessableEntity());
        login(email, "secret123", 401);
        login(email, "updated123", 200);
    }

    @Test void failedDeliveryReturnsServiceUnavailable() throws Exception {
        var email = "failed-mail@example.com";
        register(email);
        doThrow(new MailSendException("test failure")).when(mail).send(any(SimpleMailMessage.class));
        mvc.perform(post("/api/v1/auth/forgot-password").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsString(java.util.Map.of("email", email))))
                .andExpect(status().isServiceUnavailable());
    }

    @Test void changePasswordChecksCurrentPasswordAndRotatesSession() throws Exception {
        var email = "change-flow@example.com";
        JsonNode tokens = register(email).at("/data/tokens");
        String bearer = "Bearer " + tokens.get("accessToken").asText();
        String path = "/api/v1/auth/change-password";
        String body = "{\"currentPassword\":\"secret123\",\"newPassword\":\"updated123\"}";
        mvc.perform(post(path).contentType(MediaType.APPLICATION_JSON).content(body)).andExpect(status().isForbidden());
        mvc.perform(post(path).header("Authorization", bearer).contentType(MediaType.APPLICATION_JSON)
                .content(body.replace("secret123", "wrong123"))).andExpect(status().isUnprocessableEntity());
        String result = mvc.perform(post(path).header("Authorization", bearer).contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
        String newRefresh = json.readTree(result).at("/data/refreshToken").asText();
        assertThat(newRefresh).isNotEqualTo(tokens.get("refreshToken").asText());
        mvc.perform(post("/api/v1/auth/refresh").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsString(java.util.Map.of("refreshToken", tokens.get("refreshToken").asText()))))
                .andExpect(status().isUnauthorized());
        mvc.perform(post("/api/v1/auth/refresh").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsString(java.util.Map.of("refreshToken", newRefresh))))
                .andExpect(status().isOk());
        login(email, "secret123", 401);
        login(email, "updated123", 200);
    }

    private JsonNode register(String email) throws Exception {
        return json.readTree(mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsString(java.util.Map.of("email", email, "fullName", "Password Test", "password", "secret123"))))
                .andExpect(status().isCreated()).andReturn().getResponse().getContentAsString());
    }

    private void login(String email, String password, int expectedStatus) throws Exception {
        mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsString(java.util.Map.of("email", email, "password", password))))
                .andExpect(status().is(expectedStatus));
    }
}
