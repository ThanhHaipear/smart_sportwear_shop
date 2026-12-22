package com.dunghaiquyen.sales.persistence;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.RETURNS_SELF;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.List;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;

class RefundDestinationViewTest {
    @Test
    void customerAndStaffRefundListsExposeTheEnteredBankName() {
        UUID refundId = UUID.randomUUID();
        UUID orderId = UUID.randomUUID();
        Map<String,Object> row = Map.of("id", refundId, "order_id", orderId,
                "refund_bank_code", "OTHER", "refund_bank_name", "Custom Bank",
                "refund_account_number", "123456789", "refund_account_name", "TEST CUSTOMER");
        var jdbc = mock(JdbcClient.class);
        var statement = mock(JdbcClient.StatementSpec.class, RETURNS_SELF);
        var query = mock(JdbcClient.ResultQuerySpec.class);
        when(jdbc.sql(anyString())).thenReturn(statement);
        when(statement.query()).thenReturn(query);
        when(query.listOfRows()).thenReturn(List.of(row));

        var workflows = new SalesWorkflowRepository(jdbc, mock(OrderNotifications.class));
        var customer = new SalesQueryRepository(jdbc, new ObjectMapper());
        var staff = new SalesAdminRepository(jdbc, customer, workflows, null, null, null);
        var detail = workflows.refund(refundId);

        assertThat(detail).containsEntry("refundBankCode", "OTHER")
                .containsEntry("refundBankName", "Custom Bank")
                .containsEntry("refundAccountNumber", "123456789");
        assertThat(customer.refunds(UUID.randomUUID(), orderId)).containsExactly(detail);
        assertThat(staff.refunds(orderId)).containsExactly(detail);
    }

    @Test
    void adminOrderPageIncludesLatestRefundsGroupedByOrder() {
        UUID orderId = UUID.randomUUID();
        UUID otherOrderId = UUID.randomUUID();
        Map<String,Object> refund = Map.of("id", UUID.randomUUID(), "order_id", orderId,
                "refund_bank_name", "Updated Bank", "refund_account_number", "123456789");
        var jdbc = mock(JdbcClient.class);
        var statement = mock(JdbcClient.StatementSpec.class, RETURNS_SELF);
        var query = mock(JdbcClient.ResultQuerySpec.class);
        when(jdbc.sql(anyString())).thenReturn(statement);
        when(statement.query()).thenReturn(query);
        when(query.listOfRows()).thenReturn(List.of(refund));
        var admin = new SalesAdminRepository(jdbc, null, null, null, null, null);
        Map<String,Object> order = new LinkedHashMap<>(Map.of("id", orderId));
        Map<String,Object> other = new LinkedHashMap<>(Map.of("id", otherOrderId));

        admin.includeRefunds(List.of(order, other));

        assertThat(order.get("refunds")).isEqualTo(List.of(SalesWorkflowRepository.refundView(refund)));
        assertThat(other.get("refunds")).isEqualTo(List.of());
    }
}
