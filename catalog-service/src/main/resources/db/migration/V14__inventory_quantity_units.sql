set role catalog_owner;
set search_path = catalog, pg_catalog;

alter table product_variants
  add column stock_base_unit varchar(24),
  add column stock_units_per_tube integer,
  add column stock_tubes_per_case integer,
  add constraint variant_stock_packaging_check check (
    (stock_base_unit is null and stock_units_per_tube is null and stock_tubes_per_case is null)
    or (stock_base_unit is not null and stock_units_per_tube is not null and stock_tubes_per_case is not null
        and stock_units_per_tube > 0 and stock_tubes_per_case > 0
        and cast(stock_units_per_tube as bigint) * stock_tubes_per_case <= 2147483647)
  );

alter table inventory_document_lines
  add column entered_quantity integer,
  add column entered_unit varchar(4),
  add column unit_factor integer,
  add column base_unit varchar(24),
  add constraint document_line_quantity_units_check check (
    (entered_quantity is null and entered_unit is null and unit_factor is null and base_unit is null)
    or (entered_quantity is not null and entered_unit is not null and unit_factor is not null and base_unit is not null
        and entered_quantity > 0 and entered_unit in ('BASE','TUBE','CASE') and unit_factor > 0
        and (entered_unit <> 'BASE' or unit_factor = 1)
        and cast(entered_quantity as bigint) * unit_factor = quantity)
  );

reset search_path;
reset role;
