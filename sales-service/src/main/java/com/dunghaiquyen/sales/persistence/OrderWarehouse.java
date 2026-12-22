package com.dunghaiquyen.sales.persistence;

import com.dunghaiquyen.sales.catalog.CatalogClient;
import java.util.List;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.client.HttpClientErrorException;

@Service
public class OrderWarehouse {
    private static final Logger log = LoggerFactory.getLogger(OrderWarehouse.class);
    private static final List<String> EDITABLE = List.of("PENDING_CONFIRMATION", "CONFIRMED", "PACKING", "SHIPPING", "DELIVERED");
    private final JdbcClient jdbc;
    private final TransactionTemplate transactions;
    private final CatalogClient catalog;
    private final OrderNotifications notifications;

    public OrderWarehouse(JdbcClient jdbc, TransactionTemplate transactions, CatalogClient catalog,
                          OrderNotifications notifications) {
        this.jdbc = jdbc;
        this.transactions = transactions;
        this.catalog = catalog;
        this.notifications = notifications;
    }

    private enum Outcome { COMPLETED, PENDING, REJECTED }
    private record Order(String status, String paymentStatus, UUID reservation, boolean handedOver, boolean pending,
                         UUID actor, String reason) {}

    public void updateStatus(UUID id, String next, String reason, UUID actor, boolean confirmed) {
        updateStatus(id, next, reason, actor, confirmed, "ADMIN");
    }

    public void updateStatus(UUID id, String next, String reason, UUID actor, boolean confirmed, String role) {
        if (next == null || !EDITABLE.contains(next)) throw new IllegalArgumentException("Trạng thái đơn hàng không hợp lệ.");
        if ("SHIPPING".equals(next)) {
            boolean queued = Boolean.TRUE.equals(transactions.execute(transaction -> request(id, reason, actor, confirmed, role)));
            if (queued && process(id) == Outcome.REJECTED) {
                throw new IllegalArgumentException("Không thể xuất kho. Đơn không còn lượt giữ hàng hợp lệ.");
            }
            return;
        }
        transactions.executeWithoutResult(transaction -> {
            Order order = lock(id);
            requireStaffTransition(role, order, next);
            if (next.equals(order.status())) return;
            requireOpen(order);
            if (order.pending()) throw new IllegalArgumentException("Kho đang xử lý bàn giao cho đơn này.");
            if ("DELIVERED".equals(next) && !order.handedOver()) {
                throw new IllegalArgumentException("Xác nhận bàn giao trước khi cập nhật Đã giao.");
            }
            writeStatus(id, order.status(), next, reason, actor);
        });
    }

    private boolean request(UUID id, String reason, UUID actor, boolean confirmed, String role) {
        Order order = lock(id);
        requireStaffTransition(role, order, "SHIPPING");
        if (order.pending()) return true;
        requireOpen(order);
        if (order.handedOver()) {
            if (!"SHIPPING".equals(order.status())) writeStatus(id, order.status(), "SHIPPING", reason, actor);
            return false;
        }
        if (!confirmed) throw new IllegalArgumentException("Xác nhận đã bàn giao hàng để ghi phiếu xuất kho.");
        if (List.of("REFUNDED", "CANCELLED").contains(order.paymentStatus())) {
            throw new IllegalArgumentException("Không thể bàn giao đơn đã hoàn tiền hoặc hủy thanh toán.");
        }
        jdbc.sql("""
                update orders set warehouse_handover_requested_at=current_timestamp,warehouse_handover_retry_at=current_timestamp,
                    warehouse_handover_actor=:actor,warehouse_handover_reason=:reason where id=:id
                """).param("actor", actor).param("reason", reason).param("id", id).update();
        notifications.operationsChanged();
        return true;
    }

    private static void requireStaffTransition(String role, Order order, String next) {
        boolean allowed = switch (role) {
            case "ADMIN", "SALES_STAFF" -> true;
            case "WAREHOUSE_STAFF" -> ("PACKING".equals(next) && "CONFIRMED".equals(order.status()))
                    || ("SHIPPING".equals(next) && ("PACKING".equals(order.status())
                        || ("SHIPPING".equals(order.status()) && order.handedOver())));
            default -> false;
        };
        if (!allowed) {
            throw new org.springframework.web.server.ResponseStatusException(
                    org.springframework.http.HttpStatus.FORBIDDEN, "Không có quyền chuyển trạng thái đơn này.");
        }
    }

    @Scheduled(fixedDelayString = "${sales.warehouse-handover-delay-ms:3000}")
    public void retry() {
        jdbc.sql("""
                select id from orders where warehouse_handover_requested_at is not null
                  and warehouse_handover_retry_at<=current_timestamp
                order by warehouse_handover_retry_at,id limit 10
                """).query(UUID.class).list().forEach(this::process);
    }

    private Outcome process(UUID id) {
        return transactions.execute(transaction -> {
            Order order = lock(id);
            if (!order.pending()) return order.handedOver() ? Outcome.COMPLETED : Outcome.REJECTED;
            // The request is committed before contacting Catalog. An uncertain response
            // retries the same reservation, which Catalog confirms only once.
            try {
                if (order.reservation() != null) catalog.confirm(order.reservation(), order.actor());
            } catch (HttpClientErrorException.Conflict rejection) {
                clearRequest(id);
                notifications.operationsChanged();
                log.warn("Catalog rejected warehouse handover for order {}", id);
                return Outcome.REJECTED;
            } catch (RuntimeException unavailable) {
                jdbc.sql("update orders set warehouse_handover_retry_at=current_timestamp+interval '15 seconds' where id=:id")
                        .param("id", id).update();
                log.warn("Warehouse handover for order {} will retry: {}", id, unavailable.getClass().getSimpleName());
                return Outcome.PENDING;
            }
            writeStatus(id, order.status(), "SHIPPING", order.reason(), order.actor());
            jdbc.sql("update orders set warehouse_handed_over_at=current_timestamp where id=:id").param("id", id).update();
            clearRequest(id);
            return Outcome.COMPLETED;
        });
    }

    private void clearRequest(UUID id) {
        jdbc.sql("""
                update orders set warehouse_handover_requested_at=null,warehouse_handover_retry_at=null,
                    warehouse_handover_actor=null,warehouse_handover_reason=null where id=:id
                """).param("id", id).update();
    }

    private void writeStatus(UUID id, String before, String next, String reason, UUID actor) {
        jdbc.sql("""
                update orders set order_status=:next, updated_at=current_timestamp,
                    delivered_at=case when :next='DELIVERED' then coalesce(delivered_at,current_timestamp) else delivered_at end
                where id=:id
                """).param("next", next).param("id", id).update();
        jdbc.sql("""
                insert into order_status_history(order_id,from_status,to_status,reason,actor_ref)
                values(:id,:before,:next,:reason,:actor)
                """).param("id", id).param("before", before).param("next", next).param("reason", reason)
                .param("actor", actor).update();
        notifications.statusChanged(id, next);
    }

    private Order lock(UUID id) {
        return jdbc.sql("""
                select order_status,payment_status,reservation_ref,warehouse_handed_over_at is not null,
                    warehouse_handover_requested_at is not null,warehouse_handover_actor,warehouse_handover_reason
                from orders where id=:id for update
                """).param("id", id).query((rs, row) -> new Order(rs.getString(1), rs.getString(2), rs.getObject(3, UUID.class),
                        rs.getBoolean(4), rs.getBoolean(5), rs.getObject(6, UUID.class), rs.getString(7)))
                .optional().orElseThrow(() -> new IllegalArgumentException("Không tìm thấy đơn hàng."));
    }

    private void requireOpen(Order order) {
        if ("CANCELLED".equals(order.status()) || "DELIVERED".equals(order.status())) {
            throw new IllegalArgumentException("Đơn hàng đã kết thúc.");
        }
    }
}
