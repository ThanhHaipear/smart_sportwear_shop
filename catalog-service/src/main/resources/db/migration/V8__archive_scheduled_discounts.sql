set role catalog_owner;

alter table catalog.promotions
  drop constraint scheduled_promotion_valid,
  add constraint scheduled_promotion_valid check (not scheduled_pricing or (
    scope in ('PRODUCT','CATEGORY') and status in ('DRAFT','ACTIVE','PAUSED','DELETED')
    and starts_at is not null and ends_at is not null and starts_at < ends_at
    and case type
      when 'PERCENT' then discount_percent is not null and discount_percent > 0 and discount_percent < 100
      when 'AMOUNT' then discount_amount is not null and discount_amount >= 1 and discount_amount = trunc(discount_amount)
      when 'FIXED_PRICE' then fixed_price is not null and fixed_price >= 1 and fixed_price = trunc(fixed_price)
      else false end
  ));

reset role;
