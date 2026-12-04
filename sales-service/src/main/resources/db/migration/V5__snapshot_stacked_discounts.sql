set role sales_owner;

alter table sales.order_items add column promotion_refs uuid[] not null default '{}';
update sales.order_items set promotion_refs=array[promotion_ref] where promotion_ref is not null;

reset role;
