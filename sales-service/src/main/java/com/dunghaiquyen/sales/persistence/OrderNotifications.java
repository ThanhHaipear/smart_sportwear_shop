package com.dunghaiquyen.sales.persistence;

import com.dunghaiquyen.sales.api.NotificationStreamService;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

@Component
public class OrderNotifications {
    private final JdbcClient jdbc;
    private final NotificationStreamService streams;

    public OrderNotifications(JdbcClient jdbc, NotificationStreamService streams) {
        this.jdbc = jdbc;
        this.streams = streams;
    }

    @Transactional(propagation = Propagation.MANDATORY)
    public void statusChanged(UUID orderId, String status) {
        String label = switch (status) {
            case "PENDING_CONFIRMATION" -> "Chờ xác nhận";
            case "CONFIRMED" -> "Đã xác nhận";
            case "PACKING" -> "Đang đóng gói";
            case "SHIPPING" -> "Đang giao";
            case "DELIVERED" -> "Đã giao";
            case "CANCELLED" -> "Đã hủy";
            default -> throw new IllegalArgumentException("Unsupported order status: " + status);
        };
        jdbc.sql("""
                insert into notifications(user_ref, order_id, type, channel, recipient, subject, body, status, sent_at)
                select user_ref, id, 'ORDER_STATUS_CHANGED', 'IN_APP', cast(user_ref as text),
                       'Cập nhật đơn hàng ' || order_code, 'Trạng thái mới: ' || :label, 'SENT', current_timestamp
                from orders where id=:orderId and user_ref is not null
                returning user_ref
                """).param("orderId", orderId).param("label", label).query(UUID.class).optional()
                .ifPresent(userId -> afterCommit(() -> streams.orderChanged(userId, orderId)));
        operationsChanged();
    }

    @Transactional(propagation = Propagation.MANDATORY)
    public void operationsChanged() {
        afterCommit(streams::operationsOrdersChanged);
    }

    @Transactional(propagation = Propagation.MANDATORY)
    public void paymentChanged(UUID orderId) {
        jdbc.sql("select user_ref from orders where id=:id and user_ref is not null")
                .param("id",orderId).query(UUID.class).optional()
                .ifPresent(userId -> afterCommit(() -> streams.orderChanged(userId, orderId)));
        operationsChanged();
    }

    private static void afterCommit(Runnable action) {
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override
            public void afterCommit() {
                action.run();
            }
        });
    }
}
