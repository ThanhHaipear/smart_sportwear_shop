package com.dunghaiquyen.sales.persistence;

import com.dunghaiquyen.sales.catalog.HttpCatalogClient;
import com.dunghaiquyen.sales.domain.SalesModels.OrderLineRequest;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

@Component
public class InventoryRestoreJobs {
    private final JdbcClient jdbc;
    private final HttpCatalogClient catalog;

    public InventoryRestoreJobs(JdbcClient jdbc, HttpCatalogClient catalog) {
        this.jdbc = jdbc;
        this.catalog = catalog;
    }

    private record Job(UUID id, UUID orderId, UUID returnId, int attempts) {}

    @Scheduled(fixedDelayString = "${sales.inventory-restore-delay-ms:1000}")
    @Transactional
    public void dispatch() {
        var job = jdbc.sql("""
                select id,order_id,return_id,attempts from inventory_restore_jobs
                where completed_at is null and next_attempt_at<=current_timestamp
                order by next_attempt_at,id limit 1 for update skip locked
                """).query((rs, row) -> new Job(rs.getObject(1, UUID.class), rs.getObject(2, UUID.class),
                        rs.getObject(3, UUID.class), rs.getInt(4))).optional();
        if (job.isEmpty()) return;
        Job current = job.get();
        try {
            catalog.restore(current.orderId(), current.returnId(), lines(current.returnId()));
            jdbc.sql("update inventory_restore_jobs set completed_at=current_timestamp where id=:id")
                    .param("id", current.id()).update();
        } catch (RuntimeException failure) {
            long delay = Math.min(3600, 1L << Math.min(12, current.attempts() + 1));
            jdbc.sql("update inventory_restore_jobs set attempts=attempts+1,next_attempt_at=:next where id=:id")
                    .param("next", Timestamp.from(Instant.now().plusSeconds(delay))).param("id", current.id()).update();
            LoggerFactory.getLogger(InventoryRestoreJobs.class).warn("Inventory restoration {} will retry: {}",
                    current.id(), failure.getClass().getSimpleName());
        }
    }

    private List<OrderLineRequest> lines(UUID returnId) {
        if (returnId == null) return List.of();
        return jdbc.sql("""
                select oi.variant_ref,ri.quantity from return_items ri join order_items oi on oi.id=ri.order_item_id
                where ri.return_id=:id and ri.condition_status in ('UNOPENED','LIKE_NEW')
                """).param("id", returnId).query((rs, row) -> new OrderLineRequest(rs.getObject(1, UUID.class), rs.getInt(2))).list();
    }
}
