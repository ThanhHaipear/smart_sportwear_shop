package com.dunghaiquyen.sales.security;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.Base64;
import java.util.UUID;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

@Component
public class AccessTokenVerifier {
    private final ObjectMapper json;
    private final String secret;
    private final String previousSecret;

    public AccessTokenVerifier(ObjectMapper json,
            @Value("${JWT_ACCESS_SECRET:dev-only-access-secret-change-me-please-32-bytes-min}") String secret,
            @Value("${JWT_PREVIOUS_ACCESS_SECRET:}") String previousSecret) {
        this.json = json; this.secret = secret; this.previousSecret = previousSecret;
    }

    public record Claims(UUID userId, String role) {}

    public Claims verify(String authorization) {
        try {
            if (authorization == null || !authorization.startsWith("Bearer ")) return null;
            String[] parts = authorization.substring(7).split("\\.", -1);
            if (parts.length != 3) return null;
            var decoder = Base64.getUrlDecoder();
            var header = json.readTree(decoder.decode(parts[0]));
            String algorithm = switch (header.path("alg").asText()) {
                case "HS256" -> "HmacSHA256";
                case "HS384" -> "HmacSHA384";
                case "HS512" -> "HmacSHA512";
                default -> "";
            };
            if (algorithm.isEmpty()) return null;
            byte[] signature = decoder.decode(parts[2]);
            byte[] payload = (parts[0] + "." + parts[1]).getBytes(StandardCharsets.US_ASCII);
            if (!matches(secret, algorithm, payload, signature) && !matches(previousSecret, algorithm, payload, signature)) return null;
            var claims = json.readTree(decoder.decode(parts[1]));
            if (!"access".equals(claims.path("type").asText()) || claims.path("exp").asLong() <= Instant.now().getEpochSecond()) return null;
            return new Claims(UUID.fromString(claims.path("sub").asText()), claims.path("role").asText());
        } catch (Exception invalid) { return null; }
    }

    private boolean matches(String key, String algorithm, byte[] payload, byte[] signature) throws Exception {
        if (key.isEmpty()) return false;
        var mac = Mac.getInstance(algorithm);
        mac.init(new SecretKeySpec(key.getBytes(StandardCharsets.UTF_8), algorithm));
        return MessageDigest.isEqual(mac.doFinal(payload), signature);
    }
}
