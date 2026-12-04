set role sales_owner;
set search_path = sales, pg_catalog;

create table inventory_restore_jobs (
  id uuid primary key,
  order_id uuid not null references orders(id),
  return_id uuid references returns(id),
  attempts integer not null default 0,
  next_attempt_at timestamptz not null default now(),
  completed_at timestamptz
);
create index inventory_restore_pending_idx on inventory_restore_jobs(next_attempt_at) where completed_at is null;

reset search_path;
reset role;
