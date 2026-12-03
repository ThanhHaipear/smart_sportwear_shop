set role sales_owner;

alter table sales.order_items
  add column promotion_ref uuid,
  add column promotion_name_snapshot varchar(200);

reset role;
