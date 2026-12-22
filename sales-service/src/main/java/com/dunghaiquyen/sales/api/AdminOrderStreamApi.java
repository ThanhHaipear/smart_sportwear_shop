package com.dunghaiquyen.sales.api;

import java.util.List;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

@RestController
public class AdminOrderStreamApi {
    private final NotificationStreamService streams;

    public AdminOrderStreamApi(NotificationStreamService streams) {
        this.streams = streams;
    }

    @GetMapping(value = "/api/v1/admin/orders/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter stream(@RequestHeader("X-User-Id") UUID user,
            @RequestHeader("X-User-Role") String role) {
        if (!List.of("ADMIN", "SALES_STAFF", "WAREHOUSE_STAFF").contains(role)) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        }
        return streams.registerOperations();
    }
}
