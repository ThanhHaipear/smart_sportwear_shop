package com.dunghaiquyen.sales.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

class AdminOrderStreamApiTest {
    @Test
    void operationsRolesMaySubscribeToOrderChanges() {
        var streams = mock(NotificationStreamService.class);
        var emitter = new SseEmitter();
        when(streams.registerOperations()).thenReturn(emitter);
        var api = new AdminOrderStreamApi(streams);
        for (String role : new String[] {"ADMIN", "SALES_STAFF", "WAREHOUSE_STAFF"}) {
            assertThat(api.stream(UUID.randomUUID(), role)).isSameAs(emitter);
        }
    }

    @Test
    void customerCannotSubscribeToOperationsStream() {
        var streams = mock(NotificationStreamService.class);
        var api = new AdminOrderStreamApi(streams);
        assertThatThrownBy(() -> api.stream(UUID.randomUUID(), "CUSTOMER"))
                .isInstanceOf(ResponseStatusException.class).hasMessageContaining("403");
        verifyNoInteractions(streams);
    }
}
