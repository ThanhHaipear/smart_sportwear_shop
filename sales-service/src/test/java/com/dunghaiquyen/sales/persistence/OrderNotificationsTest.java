package com.dunghaiquyen.sales.persistence;

import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.RETURNS_SELF;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import com.dunghaiquyen.sales.api.NotificationStreamService;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

class OrderNotificationsTest {
    private final UUID orderId = UUID.randomUUID();
    private final UUID ownerId = UUID.randomUUID();
    private final JdbcClient jdbc = mock(JdbcClient.class);
    private final NotificationStreamService streams = mock(NotificationStreamService.class);
    private final OrderNotifications notifications = new OrderNotifications(jdbc, streams);

    @BeforeEach
    void beginTransaction() {
        var statement = mock(JdbcClient.StatementSpec.class, RETURNS_SELF);
        @SuppressWarnings("unchecked")
        JdbcClient.MappedQuerySpec<UUID> ownerQuery = mock(JdbcClient.MappedQuerySpec.class);
        when(jdbc.sql(anyString())).thenReturn(statement);
        when(statement.query(UUID.class)).thenReturn(ownerQuery);
        when(ownerQuery.optional()).thenReturn(Optional.of(ownerId));
        TransactionSynchronizationManager.initSynchronization();
    }

    @AfterEach
    void endTransaction() {
        TransactionSynchronizationManager.clearSynchronization();
    }

    @Test
    void publishesOnlyAfterCommitAndOnlyToTheOrderOwner() {
        notifications.statusChanged(orderId, "CONFIRMED");
        verifyNoInteractions(streams);

        TransactionSynchronizationManager.getSynchronizations()
                .forEach(TransactionSynchronization::afterCommit);

        verify(streams).orderChanged(ownerId, orderId);
        verify(streams).operationsOrdersChanged();
    }

    @Test
    void operationsOnlyChangesArePublishedAfterCommit() {
        notifications.operationsChanged();
        verifyNoInteractions(streams);

        TransactionSynchronizationManager.getSynchronizations().forEach(TransactionSynchronization::afterCommit);
        verify(streams).operationsOrdersChanged();
    }

    @Test
    void rollbackDoesNotPublish() {
        notifications.statusChanged(orderId, "CANCELLED");

        TransactionSynchronizationManager.getSynchronizations().forEach(
                callback -> callback.afterCompletion(TransactionSynchronization.STATUS_ROLLED_BACK));

        verifyNoInteractions(streams);
    }
}
