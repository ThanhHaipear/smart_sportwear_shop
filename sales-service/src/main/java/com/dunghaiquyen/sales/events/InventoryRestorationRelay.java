package com.dunghaiquyen.sales.events;

import com.dunghaiquyen.sales.catalog.CatalogClient;
import com.dunghaiquyen.sales.domain.SalesModels.OrderLineRequest;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/** Durable inventory compensation runs even when optional RabbitMQ events are disabled. */
@Component
public class InventoryRestorationRelay {
    private static final Logger log = LoggerFactory.getLogger(InventoryRestorationRelay.class);
    private final JdbcTemplate jdbc;
    private final CatalogClient catalog;

    public InventoryRestorationRelay(JdbcTemplate jdbc, CatalogClient catalog) { this.jdbc=jdbc; this.catalog=catalog; }

    @Scheduled(fixedDelayString="${sales.outbox-delay-ms:1000}")
    @Transactional
    public void restore() {
        var events = jdbc.query("""
                select id,aggregate_id,attempts from integration_outbox
                where event_type='sales.inventory.restore-requested.v1' and status in ('PENDING','RETRY')
                  and (next_attempt_at is null or next_attempt_at<=current_timestamp)
                order by occurred_at limit 20 for update skip locked
                """, (rs,n) -> new Event(rs.getObject(1,UUID.class),rs.getObject(2,UUID.class),rs.getInt(3)));
        for (var event : events) {
            try {
                var items=jdbc.query("select variant_ref,quantity from order_items where order_id=? order by variant_ref",
                        (rs,n)->new OrderLineRequest(rs.getObject(1,UUID.class),rs.getInt(2)),event.orderId());
                catalog.restoreCancelledOrder(event.orderId(),items);
                jdbc.update("update integration_outbox set status='PUBLISHED',published_at=current_timestamp,attempts=attempts+1 where id=?",event.id());
            } catch (RuntimeException failure) {
                int attempts=event.attempts()+1;
                var next=Instant.now().plusSeconds(Math.min(3600,1L<<Math.min(attempts,11)));
                jdbc.update("update integration_outbox set status='RETRY',attempts=?,next_attempt_at=? where id=?",attempts,Timestamp.from(next),event.id());
                log.warn("Inventory restoration will retry for order {} (attempt {})",event.orderId(),attempts);
            }
        }
    }
    private record Event(UUID id,UUID orderId,int attempts) {}
}
