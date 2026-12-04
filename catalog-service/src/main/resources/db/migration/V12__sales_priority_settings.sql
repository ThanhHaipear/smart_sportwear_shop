set role catalog_owner;

create table catalog.sales_priority_settings (
  singleton boolean primary key default true check (singleton),
  revision integer not null default 1 check (revision > 0),
  selections jsonb not null default '[]'::jsonb check (jsonb_typeof(selections) = 'array')
);

insert into catalog.sales_priority_settings default values;

reset role;
