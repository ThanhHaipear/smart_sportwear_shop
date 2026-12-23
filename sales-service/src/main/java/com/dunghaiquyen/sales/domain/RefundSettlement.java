package com.dunghaiquyen.sales.domain;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** All refund paths serialize on the order before touching payments/refunds. */
@Service
public class RefundSettlement {
    private final JdbcClient jdbc;
    public RefundSettlement(JdbcClient jdbc){this.jdbc=jdbc;}
    public void lockOrder(UUID order){
        jdbc.sql("select id from orders where id=:id for update").param("id",order).query(UUID.class).optional().orElseThrow(()->new IllegalArgumentException("Order not found"));
    }
    public UUID lockRefundOrder(UUID refund){
        UUID order=jdbc.sql("select order_id from refunds where id=:id").param("id",refund).query(UUID.class).optional().orElseThrow(()->new IllegalArgumentException("Refund not found"));
        lockOrder(order);lockPayments(order);return order;
    }
    public void lockPayments(UUID order){jdbc.sql("select id from payments where order_id=:id order by id for update").param("id",order).query(UUID.class).list();}
    public void requireBudget(UUID payment,BigDecimal amount,UUID excluding){
        if(amount==null||amount.signum()<=0||amount.stripTrailingZeros().scale()>2)throw new IllegalArgumentException("Refund amount must be positive with at most two decimal places");
        var p=jdbc.sql("select amount,status from payments where id=:id for update").param("id",payment).query().singleRow();
        if(!List.of("PAID","PARTIALLY_REFUNDED").contains(p.get("status")))throw new IllegalStateException("Only paid funds can be refunded");
        BigDecimal reserved=jdbc.sql("select coalesce(sum(amount),0) from refunds where payment_id=:payment and status in ('PENDING','PROCESSING','FAILED','COMPLETED') and (cast(:excluding as uuid) is null or id<>:excluding)")
                .param("payment",payment).param("excluding",excluding).query(BigDecimal.class).single();
        if(reserved.add(amount).compareTo((BigDecimal)p.get("amount"))>0)throw new IllegalStateException("Refund exceeds the remaining paid amount");
    }
    public static void requireDestination(Map<String,Object> refund){
        if(List.of("refund_bank_code","refund_bank_name","refund_account_number","refund_account_name").stream().anyMatch(key->refund.get(key)==null||refund.get(key).toString().isBlank()))
            throw new IllegalStateException("Complete the refund bank destination before processing or confirming payment");
    }
    @Transactional
    public void complete(UUID id,String reference,String note,UUID actor,boolean bank,Instant at){
        UUID order=lockRefundOrder(id);
        var r=jdbc.sql("select * from refunds where id=:id for update").param("id",id).query().singleRow();
        if("COMPLETED".equals(r.get("status")))return;
        if(!List.of("PENDING","PROCESSING","FAILED").contains(r.get("status")))throw new IllegalStateException("Refund is not payable");
        if(reference==null||reference.isBlank()||reference.length()>100)throw new IllegalArgumentException("A payment reference of at most 100 characters is required");
        requireDestination(r);requireBudget((UUID)r.get("payment_id"),(BigDecimal)r.get("amount"),id);
        jdbc.sql("update refunds set status='COMPLETED',manual_reference=case when :bank then manual_reference else :reference end,gateway_transaction_no=case when :bank then :reference else gateway_transaction_no end,manual_note=:note,refunded_at=:at,updated_at=:at where id=:id")
                .param("id",id).param("bank",bank).param("reference",reference.trim()).param("note",note).param("at",Timestamp.from(at)).update();
        UUID payment=(UUID)r.get("payment_id");
        BigDecimal paid=(BigDecimal)jdbc.sql("select amount from payments where id=:id").param("id",payment).query().singleRow().get("amount");
        BigDecimal refunded=jdbc.sql("select coalesce(sum(amount),0) from refunds where payment_id=:id and status='COMPLETED'").param("id",payment).query(BigDecimal.class).single();
        jdbc.sql("update payments set status=:status,updated_at=:at where id=:id").param("id",payment).param("status",refunded.compareTo(paid)>=0?"REFUNDED":"PARTIALLY_REFUNDED").param("at",Timestamp.from(at)).update();
        BigDecimal orderPaid=jdbc.sql("select coalesce(sum(amount),0) from payments where order_id=:id and status in ('PAID','PARTIALLY_REFUNDED','REFUNDED')").param("id",order).query(BigDecimal.class).single();
        BigDecimal orderRefunded=jdbc.sql("select coalesce(sum(amount),0) from refunds where order_id=:id and status='COMPLETED'").param("id",order).query(BigDecimal.class).single();
        jdbc.sql("update orders set payment_status=:status,updated_at=:at where id=:id").param("id",order).param("status",orderRefunded.compareTo(orderPaid)>=0?"REFUNDED":"PARTIALLY_REFUNDED").param("at",Timestamp.from(at)).update();
        if(r.get("return_id")!=null)jdbc.sql("update returns set status='REFUNDED',resolved_at=:at,handled_by_ref=:actor,updated_at=:at where id=:id")
                .param("id",r.get("return_id")).param("actor",actor).param("at",Timestamp.from(at)).update();
        jdbc.sql("insert into integration_outbox(event_type,aggregate_type,aggregate_id,payload) values('sales.refund.completed.v1','refund',:id,jsonb_build_object('refundId',:id,'orderId',:order,'amount',:amount))")
                .param("id",id).param("order",order).param("amount",r.get("amount")).update();
    }
}
