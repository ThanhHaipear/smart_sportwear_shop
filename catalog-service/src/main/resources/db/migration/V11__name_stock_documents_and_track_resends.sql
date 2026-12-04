set role catalog_owner;

alter table catalog.inventory_documents
  add column title varchar(160),
  add column related_order_code varchar(100),
  drop constraint inventory_documents_kind_check,
  add constraint inventory_documents_kind_check check (kind in ('IMPORT', 'STORE_SALE', 'RESEND')),
  add constraint inventory_documents_resend_reference_check check (
    kind <> 'RESEND' or nullif(btrim(related_order_code), '') is not null
  );

reset role;
