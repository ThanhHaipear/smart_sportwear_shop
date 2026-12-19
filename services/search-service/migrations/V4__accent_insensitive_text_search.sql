set role search_owner;

-- Fold both sides of the lexical match while preserving the original text,
-- catalog identifiers, and embedding index.
create or replace function ai_search.fold_search_text(value text)
returns text
language sql immutable strict parallel safe
set search_path = pg_catalog
as $$
    select regexp_replace(normalize(lower(translate(value, 'Đđ', 'Dd')), NFD), U&'[\0300-\036f]', '', 'g');
$$;

create index if not exists idx_ai_search_documents_folded_fts
on ai_search.search_documents using gin (
    to_tsvector('simple'::regconfig, ai_search.fold_search_text(coalesce(name, '') || ' ' || coalesce(document_text, '')))
) where status = 'ACTIVE';

create or replace function ai_search.search_text(
    p_query text, p_vector extensions.vector, p_limit integer, p_filters jsonb default '{}',
    p_min_similarity real default 0.40,
    p_rrf_k integer default 60, p_keyword_weight real default 1.2, p_semantic_weight real default 1.0
) returns table(product_id uuid, keyword_rank integer, semantic_rank integer,
                semantic_score real, fusion_score double precision, matched_reasons text[])
language sql stable set search_path=ai_search,extensions,pg_catalog as $$
with eligible as not materialized (
    select d.* from ai_search.search_documents d
    where d.status='ACTIVE'
      and (coalesce(p_filters->>'categoryId','')='' or d.category_id=(p_filters->>'categoryId')::uuid)
      and (coalesce(p_filters->>'categorySlug','')='' or d.category_slug=p_filters->>'categorySlug')
      and (coalesce(p_filters->>'brandId','')='' or d.brand_id=(p_filters->>'brandId')::uuid)
      and (coalesce(p_filters->>'brandSlug','')='' or d.brand_slug=p_filters->>'brandSlug')
      and (coalesce(p_filters->>'gender','')='' or d.gender in (p_filters->>'gender','UNISEX'))
      and (coalesce(p_filters->>'sportType','')='' or p_filters->>'sportType'=any(d.sport_codes))
      and (coalesce(p_filters->>'productType','')='' or d.product_type=p_filters->>'productType')
      and exists (
          select 1 from ai_search.variant_facets f where f.product_id=d.product_id
            and f.status='ACTIVE'
            and (coalesce((p_filters->>'inStockOnly')::boolean,true)=false or f.available_quantity>0)
            and (coalesce(p_filters->>'color','')='' or f.color_family=p_filters->>'color' or f.color_code=p_filters->>'color')
            and (coalesce(p_filters->>'size','')='' or f.size_code=p_filters->>'size')
            and (p_filters->>'minPrice' is null or f.price >= (p_filters->>'minPrice')::numeric)
            and (p_filters->>'maxPrice' is null or f.price <= (p_filters->>'maxPrice')::numeric)
      )
), keyword_matches as (
    select d.product_id,
           ts_rank_cd(d.search_vector, q.original_terms) as original_score,
           ts_rank_cd(lex.folded_vector, q.folded_terms) as folded_score
    from eligible d
    cross join (
        select plainto_tsquery('simple', p_query) as original_terms,
               plainto_tsquery('simple', ai_search.fold_search_text(p_query)) as folded_terms
    ) q
    cross join lateral (
        select to_tsvector('simple'::regconfig, ai_search.fold_search_text(coalesce(d.name, '') || ' ' || coalesce(d.document_text, ''))) as folded_vector
    ) lex
    where d.search_vector @@ q.original_terms or lex.folded_vector @@ q.folded_terms
), keyword as (
    select product_id, row_number() over (
        order by original_score desc, folded_score desc, product_id
    )::int rank
    from keyword_matches
    order by rank limit p_limit
), semantic as (
    select d.product_id, row_number() over(order by e.embedding <=> p_vector)::int rank,
           (1-(e.embedding <=> p_vector))::real score
    from ai_search.text_embeddings e join eligible d using(product_id)
    where p_vector is not null and e.status='READY'
      and 1-(e.embedding <=> p_vector) >= p_min_similarity
    order by e.embedding <=> p_vector limit p_limit
), combined as (
    select coalesce(k.product_id,s.product_id) product_id, k.rank keyword_rank,
           s.rank semantic_rank, s.score semantic_score
    from keyword k full join semantic s using(product_id)
)
select c.product_id,c.keyword_rank,c.semantic_rank,c.semantic_score,
       coalesce(p_keyword_weight/(p_rrf_k+c.keyword_rank),0) +
       coalesce(p_semantic_weight/(p_rrf_k+c.semantic_rank),0) fusion_score,
       array_remove(array[case when c.keyword_rank is not null then 'KEYWORD' end,
                          case when c.semantic_rank is not null then 'SEMANTIC' end],null) matched_reasons
from combined c order by fusion_score desc,c.product_id limit p_limit;
$$;

grant execute on function ai_search.fold_search_text(text) to search_app;
reset role;
