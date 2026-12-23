package com.dunghaiquyen.sales.events;

import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/** Explicit rollout flag prevents silently rewriting historical shop data. */
@Component
@ConditionalOnProperty(name="sales.order-expiry.enabled",havingValue="true")
public class UnpaidOrderExpiry {
    private final JdbcClient jdbc;
    public UnpaidOrderExpiry(JdbcClient jdbc){this.jdbc=jdbc;}
    @Scheduled(fixedDelayString="${sales.order-expiry.delay-ms:5000}")
    @Transactional
    public void expire(){
        var orders=jdbc.sql("""
                select o.id,o.order_status from orders o
                 where o.payment_method='VIETQR' and o.payment_status in ('PENDING','UNPAID')
                   and o.order_status in ('PENDING_CONFIRMATION','CONFIRMED','PACKING')
                   and exists(select 1 from payments p where p.order_id=o.id and p.provider='BANK_TRANSFER' and p.status='PENDING' and p.expires_at<=current_timestamp)
                 order by o.placed_at,o.id limit 50 for update of o skip locked
                """).query().listOfRows();
        for(var order:orders){
            UUID id=(UUID)order.get("id");
            var payments=jdbc.sql("select id from payments where order_id=:id order by id for update").param("id",id).query(UUID.class).list();
            jdbc.sql("update payments set status='CANCELLED',updated_at=current_timestamp where order_id=:id and status in ('PENDING','UNPAID')").param("id",id).update();
            jdbc.sql("update orders set order_status='CANCELLED',payment_status='CANCELLED',cancellation_requested_by='SYSTEM',cancellation_reason='PAYMENT_EXPIRED',cancellation_requested_at=current_timestamp,updated_at=current_timestamp where id=:id").param("id",id).update();
            jdbc.sql("insert into order_status_history(order_id,from_status,to_status,reason) values(:id,:before,'CANCELLED','PAYMENT_EXPIRED')").param("id",id).param("before",order.get("order_status")).update();
            jdbc.sql("insert into integration_outbox(event_type,aggregate_type,aggregate_id,payload) values('sales.inventory.restore-requested.v1','order',:id,jsonb_build_object('orderId',:id))").param("id",id).update();
            jdbc.sql("insert into integration_outbox(event_type,aggregate_type,aggregate_id,payload) values('sales.order.cancelled.v1','order',:id,jsonb_build_object('orderId',:id,'reason','PAYMENT_EXPIRED'))").param("id",id).update();
        }
    }
}
