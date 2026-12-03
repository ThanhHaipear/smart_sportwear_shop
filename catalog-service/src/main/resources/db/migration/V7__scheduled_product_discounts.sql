set role catalog_owner;
set search_path=catalog,pg_catalog;

alter table promotions
  add column fixed_price numeric(14,2),
  add column flash_sale boolean not null default false,
  add column version bigint not null default 1,
  add column updated_by uuid,
  add column scheduled_pricing boolean not null default false,
  add constraint scheduled_promotion_valid check (not scheduled_pricing or (
    scope in ('PRODUCT','CATEGORY') and status in ('DRAFT','ACTIVE','PAUSED')
    and starts_at is not null and ends_at is not null and starts_at < ends_at
    and case type
      when 'PERCENT' then discount_percent is not null and discount_percent > 0 and discount_percent < 100
      when 'AMOUNT' then discount_amount is not null and discount_amount >= 1 and discount_amount = trunc(discount_amount)
      when 'FIXED_PRICE' then fixed_price is not null and fixed_price >= 1 and fixed_price = trunc(fixed_price)
      else false end
  ));

create table promotion_categories (
  promotion_id uuid not null references promotions(id) on delete cascade,
  category_id uuid not null references categories(id),
  include_children boolean not null default false,
  primary key(promotion_id,category_id)
);
create index promotion_categories_target_idx on promotion_categories(category_id,promotion_id);
create index promotion_products_target_idx on promotion_products(product_id,promotion_id);
create index promotions_scheduled_idx on promotions(starts_at,ends_at) where scheduled_pricing and status='ACTIVE';

create table promotion_audit (
  promotion_id uuid not null references promotions(id),
  version bigint not null,
  actor_id uuid not null,
  action varchar(16) not null,
  details jsonb not null,
  occurred_at timestamptz not null default statement_timestamp(),
  primary key(promotion_id,version)
);

create function category_matches(product_category uuid, target_category uuid, include_children boolean)
returns boolean language sql stable set search_path=catalog,pg_catalog as $$
  with recursive ancestors(id) as (
    select product_category
    union
    select c.parent_id from ancestors a join categories c on c.id=a.id
     where include_children and c.parent_id is not null
  )
  select exists(select 1 from ancestors where id=target_category)
$$;

create function promotion_price(base_price numeric, kind text, value numeric)
returns numeric language sql immutable strict as $$
  select case kind when 'PERCENT' then round(base_price * (100-value) / 100)
                   when 'AMOUNT' then base_price-value
                   when 'FIXED_PRICE' then value end
$$;

create view effective_variant_prices as
select v.*, p.status product_status, p.name product_name,
       coalesce(rule.price,v.price) effective_price,
       case when rule.id is not null then v.price when v.compare_at_price>v.price then v.compare_at_price end effective_compare_price,
       rule.id promotion_id, rule.name promotion_name, rule.ends_at promotion_ends_at, rule.flash_sale
  from product_variants v join products p on p.id=v.product_id
  left join lateral (
    select r.id,r.name,r.ends_at,r.flash_sale,x.price
      from promotions r
      cross join lateral (select promotion_price(v.price,r.type,
        case r.type when 'PERCENT' then r.discount_percent when 'AMOUNT' then r.discount_amount else r.fixed_price end) price) x
     where p.status='ACTIVE' and v.status='ACTIVE'
       and r.scheduled_pricing and r.status='ACTIVE'
       and r.starts_at<=statement_timestamp() and r.ends_at>statement_timestamp()
       and x.price>=1 and x.price<v.price
       and (exists(select 1 from promotion_products t where t.promotion_id=r.id and t.product_id=p.id)
            or exists(select 1 from promotion_categories t where t.promotion_id=r.id
                        and category_matches(p.category_id,t.category_id,t.include_children)))
     order by x.price, (r.scope='PRODUCT') desc,r.starts_at,r.id
     limit 1
  ) rule on true;

grant select,insert,delete on promotion_categories to catalog_app;
grant select,insert on promotion_audit to catalog_app;
grant select on effective_variant_prices to catalog_app;
reset search_path;
reset role;
