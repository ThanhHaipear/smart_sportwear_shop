set role catalog_owner;
set search_path=catalog,pg_catalog;

alter table promotions add column stackable boolean not null default false,
  add constraint stackable_promotion_kind check (not stackable or type in ('PERCENT','AMOUNT'));

create type scheduled_price_rule as (
  id uuid, name text, kind text, scope text, value numeric,
  starts_at timestamptz, ends_at timestamptz, stackable boolean
);

create function scheduled_price_rules(product uuid, category uuid, price_at timestamptz)
returns setof scheduled_price_rule language sql stable set search_path=catalog,pg_catalog as $$
  select r.id,r.name::text,r.type::text,r.scope::text,
         case r.type when 'PERCENT' then r.discount_percent when 'AMOUNT' then r.discount_amount else r.fixed_price end,
         r.starts_at,r.ends_at,r.stackable
    from promotions r
   where r.scheduled_pricing and r.status='ACTIVE'
     and r.starts_at<=price_at and r.ends_at>price_at
     and (exists(select 1 from promotion_products t where t.promotion_id=r.id and t.product_id=product)
          or exists(select 1 from promotion_categories t where t.promotion_id=r.id
                      and category_matches(category,t.category_id,t.include_children)))
$$;

create function resolve_scheduled_price(base_price numeric, rules scheduled_price_rule[])
returns table(price numeric, ids uuid[], label text, ends_at timestamptz)
language sql immutable set search_path=catalog,pg_catalog as $$
  with recursive candidates as (
    select r.*, promotion_price(base_price,r.kind,r.value) standalone_price
      from unnest(rules) r
     where promotion_price(base_price,r.kind,r.value)>=1
       and promotion_price(base_price,r.kind,r.value)<base_price
  ), stack_rules as (
    select c.*,row_number() over(order by (c.kind='PERCENT') desc,
                                  (c.scope='PRODUCT') desc,c.starts_at,c.id) position
      from candidates c where c.stackable
  ), stack(position, price, ids, names, ends_at) as (
    select 0::bigint,base_price,array[]::uuid[],array[]::text[],null::timestamptz
    union all
    select r.position, next.price,
           case when next.price<s.price then array_append(s.ids,r.id) else s.ids end,
           case when next.price<s.price then array_append(s.names,r.name) else s.names end,
           case when next.price<s.price then least(s.ends_at,r.ends_at) else s.ends_at end
      from stack s join stack_rules r on r.position=s.position+1
      cross join lateral (select least(s.price,greatest(1,promotion_price(s.price,r.kind,r.value))) price) next
  ), offers as (
    select c.standalone_price price,array[c.id] ids,c.name label,c.ends_at,c.scope='PRODUCT' is_product,c.starts_at
      from candidates c
    union all
    select s.price,s.ids,left(array_to_string(s.names,' + '),200),s.ends_at,false,null::timestamptz
      from stack s where s.position=(select count(*) from stack_rules) and cardinality(s.ids)>1
  )
  select o.price,o.ids,o.label,o.ends_at from offers o
   order by o.price,cardinality(o.ids),o.is_product desc,o.starts_at,o.ids limit 1
$$;

create or replace view effective_variant_prices as
select v.*,p.status product_status,p.name product_name,
       coalesce(rule.price,v.price) effective_price,
       case when rule.ids is not null then v.price end effective_compare_price,
       rule.ids[1] promotion_id,rule.label::varchar(200) promotion_name,rule.ends_at promotion_ends_at,
       primary_promotion.flash_sale,coalesce(rule.ids,array[]::uuid[]) promotion_ids
  from product_variants v join products p on p.id=v.product_id
  left join lateral (
    select result.* from resolve_scheduled_price(v.price,array(
      select r from scheduled_price_rules(p.id,p.category_id,statement_timestamp()) r
       where p.status='ACTIVE' and v.status='ACTIVE'
    )) result
  ) rule on true
  left join promotions primary_promotion on primary_promotion.id=rule.ids[1];

reset search_path;
reset role;
