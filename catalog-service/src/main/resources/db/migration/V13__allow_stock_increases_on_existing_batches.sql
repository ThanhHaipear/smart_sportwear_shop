set role catalog_owner;

alter table catalog.inventory_batches
  add column adjustment_quantity bigint not null default 0 check (adjustment_quantity >= 0),
  drop constraint inventory_batches_check,
  add constraint inventory_batches_remaining_quantity_check check (
    remaining_quantity between 0 and initial_quantity + adjustment_quantity
  );

reset role;
