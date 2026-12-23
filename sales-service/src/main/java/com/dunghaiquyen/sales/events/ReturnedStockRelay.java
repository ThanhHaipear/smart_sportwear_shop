package com.dunghaiquyen.sales.events;

import com.dunghaiquyen.sales.catalog.CatalogClient;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/** Catalog applies each return-item key once; acknowledgement and local state share a transaction. */
@Component
public class ReturnedStockRelay {
    private final JdbcClient jdbc; private final CatalogClient catalog;
    public ReturnedStockRelay(JdbcClient jdbc,CatalogClient catalog){this.jdbc=jdbc;this.catalog=catalog;}
    @Scheduled(fixedDelayString="${sales.outbox-delay-ms:1000}")
    @Transactional public void restock(){
        var events=jdbc.sql("select id,aggregate_id,(payload->>'orderId')::uuid order_id,(payload->>'returnId')::uuid return_id,(payload->>'variantId')::uuid variant_id,(payload->>'quantity')::integer quantity from integration_outbox where event_type='sales.inventory.return-requested.v1' and status in ('PENDING','RETRY') and (next_attempt_at is null or next_attempt_at<=current_timestamp) order by occurred_at limit 20 for update skip locked").query().listOfRows();
        for(var e:events){
            try{
                catalog.restockReturn((UUID)e.get("aggregate_id"),(UUID)e.get("order_id"),(UUID)e.get("return_id"),(UUID)e.get("variant_id"),((Number)e.get("quantity")).intValue());
            }catch(RuntimeException failure){
                jdbc.sql("update integration_outbox set status='RETRY',attempts=attempts+1,next_attempt_at=current_timestamp+interval '5 seconds' where id=:id").param("id",e.get("id")).update();
                continue;
            }
            jdbc.sql("update return_items set restocked=true where id=:id").param("id",e.get("aggregate_id")).update();
            jdbc.sql("update integration_outbox set status='PUBLISHED',attempts=attempts+1,published_at=current_timestamp where id=:id").param("id",e.get("id")).update();
        }
    }
}
