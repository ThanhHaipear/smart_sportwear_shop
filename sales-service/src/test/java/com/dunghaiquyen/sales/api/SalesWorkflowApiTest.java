package com.dunghaiquyen.sales.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.dunghaiquyen.sales.persistence.SalesAdminRepository;
import com.dunghaiquyen.sales.persistence.SalesQueryRepository;
import com.dunghaiquyen.sales.persistence.SalesWorkflowRepository;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class SalesWorkflowApiTest {
    @Test
    void customerCancellationReturnsCompleteOrderWithNoReason() {
        var workflows = mock(SalesWorkflowRepository.class);
        var customerOrders = mock(SalesQueryRepository.class);
        UUID orderId = UUID.randomUUID();
        UUID owner = UUID.randomUUID();
        var request = new SalesWorkflowRepository.CancelRequest(null, null, null, null, null);
        when(workflows.cancelOrder(orderId, owner, request)).thenReturn(Map.of("order_status", "CANCELLED"));
        Map<String, Object> order = Map.of("id", orderId, "orderStatus", "CANCELLED",
                "paymentStatus", "CANCELLED", "items", List.of(Map.of("productName", "Test product")));
        when(customerOrders.order(owner, orderId, false)).thenReturn(Optional.of(order));

        var api = new SalesWorkflowApi(workflows, mock(SalesAdminRepository.class), customerOrders);
        assertThat(api.cancel(owner, orderId, request).data()).isEqualTo(order);

        var calls = inOrder(workflows, customerOrders);
        calls.verify(workflows).cancelOrder(orderId, owner, request);
        calls.verify(customerOrders).order(owner, orderId, false);
    }
}
