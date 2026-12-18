package com.dunghaiquyen.sales.api;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.UUID;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

@Component
public class CorrelationIdFilter extends OncePerRequestFilterBase {
    static final String HEADER = "X-Correlation-Id";
    private final byte[] internalToken;

    public CorrelationIdFilter(@Value("${sales.internal-token}") String internalToken) {
        this.internalToken = internalToken.getBytes(StandardCharsets.UTF_8);
    }

    @Override
    protected void filter(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws IOException, ServletException {
        String id = request.getHeader(HEADER);
        if (id == null || id.isBlank() || id.length() > 100) id = UUID.randomUUID().toString();
        String trace = request.getHeader("traceparent");
        response.setHeader(HEADER, id);
        MDC.put("correlationId", id);
        if (trace != null && trace.matches("00-[0-9a-f]{32}-[0-9a-f]{16}-0[01]")) {
            response.setHeader("traceparent", trace);
            MDC.put("traceparent", trace);
        }
        try {
            if (request.getRequestURI().startsWith("/api/v1/admin/") || request.getRequestURI().equals("/api/v1/order-lookup")) {
                String token = request.getHeader("X-Internal-Service-Token");
                if (token == null || !MessageDigest.isEqual(internalToken, token.getBytes(StandardCharsets.UTF_8))) {
                    response.sendError(HttpServletResponse.SC_UNAUTHORIZED, "Invalid service token");
                    return;
                }
            }
            chain.doFilter(request, response);
        } finally {
            MDC.remove("correlationId");
            MDC.remove("traceparent");
        }
    }
}
