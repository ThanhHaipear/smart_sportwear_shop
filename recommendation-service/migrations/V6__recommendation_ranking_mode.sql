-- Sales priorities (docs/recommendation-priority-stock-plan.md, step 3): record which ranking served each request,
-- so CTR can later be compared between normal ranking and ranking that pushes the admin's priority products.
-- NORMAL: the layered hybrid as before. PRIORITY: the admin's RECOMMENDATION list was non-empty and re-ranking ran.
-- Existing rows become NORMAL, which is what served them. Adding a column with a constant default is metadata-only.
-- Apply with the migration/owner role, like V1; the runtime role keeps its table-level grants from V1.
-- Apply V6 before deploying the code that writes ranking_mode; old code keeps working on V6 (column has a default).
set role recommendation_owner;
set search_path = recommendation, pg_catalog;

alter table recommendation_requests
    add column if not exists ranking_mode varchar(20) not null default 'NORMAL';

do $$ begin
    if not exists (select 1 from pg_constraint where conname = 'chk_recommendation_requests_ranking_mode') then
        alter table recommendation_requests add constraint chk_recommendation_requests_ranking_mode
            check (ranking_mode in ('NORMAL', 'PRIORITY'));
    end if;
end $$;

comment on column recommendation_requests.ranking_mode is
    'NORMAL or PRIORITY (admin sales priorities for the RECOMMENDATION channel were applied)';

reset role;
