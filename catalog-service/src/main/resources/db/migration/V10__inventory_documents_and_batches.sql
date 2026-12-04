set role catalog_owner;
set search_path = catalog, pg_catalog;

create table inventory_documents (
  id uuid primary key,
  document_no bigint generated always as identity unique,
  kind varchar(24) not null check (kind in ('IMPORT','STORE_SALE')),
  occurred_at timestamptz not null,
  note text,
  created_by uuid not null,
  created_at timestamptz not null default now(),
  posted_by uuid,
  posted_at timestamptz,
  revision integer not null default 1
);

create table inventory_document_lines (
  id uuid primary key,
  document_id uuid not null references inventory_documents(id),
  position integer not null,
  variant_id uuid not null references product_variants(id),
  sku text not null,
  product_name text not null,
  size_label text,
  color_label text,
  quantity integer not null check (quantity > 0),
  occurred_at timestamptz not null,
  unique (document_id, position)
);

alter table inventory_transactions add column occurred_at timestamptz;
alter table inventory_transactions add column document_id uuid references inventory_documents(id);
alter table inventory_transactions add column ledger_entry boolean not null default false;
create index inventory_ledger_variant_time_idx on inventory_transactions(variant_id, created_at) where ledger_entry;
create index inventory_ledger_order_idx on inventory_transactions(order_ref, transaction_type) where ledger_entry;
create index inventory_documents_recent_idx on inventory_documents(created_at desc, document_no desc);

create table inventory_batches (
  id uuid primary key,
  variant_id uuid not null references product_variants(id),
  incoming_transaction_id uuid not null unique references inventory_transactions(id),
  received_at timestamptz,
  recorded_at timestamptz not null,
  opening_balance boolean not null default false,
  initial_quantity integer not null check (initial_quantity > 0),
  remaining_quantity integer not null check (remaining_quantity between 0 and initial_quantity)
);
create index inventory_batches_available_idx on inventory_batches(variant_id) where remaining_quantity > 0;

create table inventory_batch_allocations (
  transaction_id uuid not null references inventory_transactions(id),
  batch_id uuid not null references inventory_batches(id),
  quantity integer not null check (quantity > 0),
  restored_quantity integer not null default 0 check (restored_quantity between 0 and quantity),
  primary key (transaction_id, batch_id)
);

create table inventory_ledger_start (started_at timestamptz primary key);
insert into inventory_ledger_start values (now());

-- Establish a balance without making assumptions about when existing goods arrived.
insert into inventory_transactions(variant_id,transaction_type,quantity,idempotency_key,
    before_stock_quantity,after_stock_quantity,before_reserved_quantity,after_reserved_quantity,occurred_at,ledger_entry)
select id,'OPENING',stock_quantity,'opening:' || id,0,stock_quantity,0,reserved_quantity,now(),true
from product_variants where stock_quantity > 0;

insert into inventory_batches(id,variant_id,incoming_transaction_id,recorded_at,opening_balance,initial_quantity,remaining_quantity)
select gen_random_uuid(),variant_id,id,created_at,true,quantity,quantity
from inventory_transactions where ledger_entry and transaction_type='OPENING';

reset search_path;
reset role;
