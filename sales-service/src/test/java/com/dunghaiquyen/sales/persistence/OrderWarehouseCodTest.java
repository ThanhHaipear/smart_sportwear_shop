package com.dunghaiquyen.sales.persistence;

import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.Mockito.RETURNS_SELF;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import com.dunghaiquyen.sales.catalog.CatalogClient;
import java.sql.ResultSet;
import java.util.Optional;
import java.util.UUID;
import java.util.function.Consumer;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.transaction.TransactionStatus;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;

class OrderWarehouseCodTest {
    private final UUID orderId = UUID.randomUUID();
    private final UUID actorId = UUID.randomUUID();
    private final JdbcClient jdbc = mock(JdbcClient.class);
    private final TransactionTemplate transactions = mock(TransactionTemplate.class);
    private final OrderNotifications notifications = mock(OrderNotifications.class);
    private final OrderWarehouse warehouse = new OrderWarehouse(jdbc, transactions, mock(CatalogClient.class), notifications);

    @BeforeEach
    void setup() {
        when(jdbc.sql(anyString())).thenReturn(mock(JdbcClient.StatementSpec.class, RETURNS_SELF));
        doAnswer(invocation -> {
            Consumer<TransactionStatus> callback = invocation.getArgument(0);
            callback.accept(mock(TransactionStatus.class));
            return null;
        }).when(transactions).executeWithoutResult(any());
    }

    @SuppressWarnings({"unchecked", "rawtypes"})
    private void givenOrder(String status, String paymentStatus, String method) throws Exception {
        ResultSet row = mock(ResultSet.class);
        when(row.getString(1)).thenReturn(status);
        when(row.getString(2)).thenReturn(paymentStatus);
        when(row.getString(3)).thenReturn(method);
        when(row.getBoolean(5)).thenReturn(true);
        var lock = mock(JdbcClient.StatementSpec.class, RETURNS_SELF);
        when(jdbc.sql(contains("from orders where id=:id for update"))).thenReturn(lock);
        when(lock.query(any(RowMapper.class))).thenAnswer(invocation -> {
            RowMapper mapper = invocation.getArgument(0);
            var result = mock(JdbcClient.MappedQuerySpec.class);
            doReturn(Optional.of(mapper.mapRow(row, 0))).when(result).optional();
            return result;
        });
    }

    @SuppressWarnings("unchecked")
    private void givenUnpaidPayment(boolean present) {
        var statement = mock(JdbcClient.StatementSpec.class, RETURNS_SELF);
        when(jdbc.sql(contains("update payments p set status='PAID'"))).thenReturn(statement);
        JdbcClient.MappedQuerySpec<UUID> result = mock(JdbcClient.MappedQuerySpec.class);
        when(statement.query(UUID.class)).thenReturn(result);
        when(result.optional()).thenReturn(present ? Optional.of(UUID.randomUUID()) : Optional.empty());
    }

    @Test
    void deliveryWithCollectionRecordsPaymentAndDelivery() throws Exception {
        givenOrder("SHIPPING", "UNPAID", "COD");
        givenUnpaidPayment(true);
        warehouse.updateStatus(orderId, "DELIVERED", null, actorId, false, "ADMIN", true);

        verify(jdbc).sql(contains("update payments p set status='PAID',paid_at=current_timestamp"));
        verify(jdbc).sql(contains("update orders set payment_status='PAID'"));
        verify(jdbc).sql(contains("COD_COLLECTION_CONFIRMED"));
        verify(jdbc).sql(contains("sales.payment.completed.v1"));
        verify(notifications).statusChanged(orderId, "DELIVERED");
    }

    @Test
    void existingDeliveredOrderCanConfirmCollectionWithoutRepeatingDelivery() throws Exception {
        givenOrder("DELIVERED", "UNPAID", "COD");
        givenUnpaidPayment(true);
        warehouse.updateStatus(orderId, "DELIVERED", null, actorId, false, "SALES_STAFF", true);
        verify(jdbc).sql(contains("update orders set payment_status='PAID'"));
        verify(jdbc, never()).sql(contains("insert into order_status_history"));
        verify(notifications).paymentChanged(orderId);
    }

    @Test
    void repeatConfirmationDoesNotRecordAnotherPayment() throws Exception {
        givenOrder("DELIVERED", "PAID", "COD");
        warehouse.updateStatus(orderId, "DELIVERED", null, actorId, false, "ADMIN", true);
        verify(jdbc, never()).sql(contains("update payments p set status='PAID'"));
        verifyNoInteractions(notifications);
    }

    @Test
    void missingMatchingPaymentPreventsDeliveryConfirmation() throws Exception {
        givenOrder("SHIPPING", "UNPAID", "COD");
        givenUnpaidPayment(false);
        assertThatThrownBy(() -> warehouse.updateStatus(orderId, "DELIVERED", null, actorId, false, "ADMIN", true))
                .isInstanceOf(IllegalArgumentException.class);
        verify(jdbc, never()).sql(contains("update orders set payment_status='PAID'"));
        verifyNoInteractions(notifications);
    }

    @Test
    void warehouseStaffCannotConfirmCodPayment() throws Exception {
        givenOrder("DELIVERED", "UNPAID", "COD");
        assertThatThrownBy(() -> warehouse.updateStatus(orderId, "DELIVERED", null, actorId, false, "WAREHOUSE_STAFF", true))
                .isInstanceOf(ResponseStatusException.class);
        verify(jdbc, never()).sql(contains("update payments p set status='PAID'"));
    }
}
