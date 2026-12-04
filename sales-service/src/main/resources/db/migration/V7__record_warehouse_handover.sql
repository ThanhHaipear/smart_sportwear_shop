set role sales_owner;

alter table sales.orders
  add column warehouse_handed_over_at timestamptz,
  add column warehouse_handover_requested_at timestamptz,
  add column warehouse_handover_actor uuid,
  add column warehouse_handover_reason text,
  add column warehouse_handover_retry_at timestamptz;

-- Preserve the warehouse boundary already crossed by older orders, including
-- orders whose display status was subsequently moved backwards.
update sales.orders o
   set warehouse_handed_over_at=coalesce(
        (select min(h.occurred_at) from sales.order_status_history h
          where h.order_id=o.id and h.to_status in ('SHIPPING','DELIVERED')),
        o.delivered_at,o.updated_at)
 where o.order_status in ('SHIPPING','DELIVERED')
    or exists(select 1 from sales.order_status_history h
        where h.order_id=o.id and h.to_status in ('SHIPPING','DELIVERED'));

create index order_warehouse_handover_retry_idx on sales.orders(warehouse_handover_retry_at,id)
  where warehouse_handover_requested_at is not null;

reset role;
