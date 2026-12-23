package com.dunghaiquyen.catalog.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpServletRequestWrapper;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Map;
import java.util.UUID;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

@Component
public class InternalSecurityFilter extends OncePerRequestFilter {
    private final byte[] expected;
    private final ObjectMapper mapper;
    private final AccessTokenVerifier tokens;

    public InternalSecurityFilter(@Value("${app.internal-token}") String token, ObjectMapper mapper, AccessTokenVerifier tokens) {
        this.expected = token.getBytes(StandardCharsets.UTF_8);
        this.mapper = mapper;
        this.tokens = tokens;
    }

    @Override protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String incoming = request.getHeader("X-Correlation-Id");
        String correlationId = incoming != null && incoming.matches("[A-Za-z0-9._:-]{1,100}") ? incoming : UUID.randomUUID().toString();
        MDC.put("correlationId", correlationId);
        String traceparent = request.getHeader("traceparent");
        if (traceparent != null && traceparent.matches("00-[0-9a-f]{32}-[0-9a-f]{16}-0[01]")) {
            MDC.put("traceparent", traceparent); response.setHeader("traceparent", traceparent);
        }
        response.setHeader("X-Correlation-Id", correlationId);
        try {
            if (request.getRequestURI().startsWith("/internal/") && !matches(request.getHeader("X-Internal-Service-Token"))) {
                response.setStatus(401); response.setContentType("application/json");
                mapper.writeValue(response.getOutputStream(), Map.of("status", 401, "message", "Invalid service token", "correlationId", correlationId));
                return;
            }
            if (request.getRequestURI().startsWith("/api/v1/admin/")) {
                var claims = tokens.verify(request.getHeader("Authorization"));
                String path = request.getRequestURI();
                boolean inventory = path.equals("/api/v1/admin/inventory") || path.startsWith("/api/v1/admin/inventory/") || path.equals("/api/v1/admin/reports/inventory");
                if (claims == null || !("ADMIN".equals(claims.role()) || (inventory && "WAREHOUSE_STAFF".equals(claims.role())))) {
                    int status = claims == null ? 401 : 403;
                    response.setStatus(status); response.setContentType("application/json");
                    mapper.writeValue(response.getOutputStream(), Map.of("status", status, "message", "Inventory access denied", "correlationId", correlationId));
                    return;
                }
                chain.doFilter(new HttpServletRequestWrapper(request) {
                    @Override public String getHeader(String name) {
                        if ("X-User-Id".equalsIgnoreCase(name)) return claims.userId().toString();
                        if ("X-User-Role".equalsIgnoreCase(name)) return claims.role();
                        return super.getHeader(name);
                    }
                    @Override public java.util.Enumeration<String> getHeaders(String name) {
                        if ("X-User-Id".equalsIgnoreCase(name) || "X-User-Role".equalsIgnoreCase(name))
                            return java.util.Collections.enumeration(java.util.List.of(getHeader(name)));
                        return super.getHeaders(name);
                    }
                }, response);
            } else chain.doFilter(request, response);
        } finally { MDC.remove("correlationId"); MDC.remove("traceparent"); }
    }

    private boolean matches(String actual) {
        return actual != null && MessageDigest.isEqual(expected, actual.getBytes(StandardCharsets.UTF_8));
    }
}
