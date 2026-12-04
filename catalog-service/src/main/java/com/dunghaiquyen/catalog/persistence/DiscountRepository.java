package com.dunghaiquyen.catalog.persistence;

import com.dunghaiquyen.catalog.api.ConflictException;
import com.dunghaiquyen.catalog.api.NotFoundException;
import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

@Repository
public class DiscountRepository {
    public enum Scope { PRODUCT, CATEGORY }
    public enum Kind { PERCENT, AMOUNT, FIXED_PRICE }
    public record Draft(String name, Scope scope, Kind type, BigDecimal value, List<UUID> targetIds,
                        boolean includeChildren, boolean flashSale, OffsetDateTime startsAt,
                        OffsetDateTime endsAt, Long version, boolean stackable) {}

    private static final String DETAILS = """
            select p.id,p.name,p.slug,p.type,p.scope,p.version,p.flash_sale "flashSale",p.stackable,
                   p.starts_at "startsAt",p.ends_at "endsAt",
                   case p.type when 'PERCENT' then discount_percent when 'AMOUNT' then discount_amount else fixed_price end value,
                   case when p.status in ('DRAFT','DELETED') then p.status
                        when p.ends_at<=statement_timestamp() then 'ENDED'
                        when p.status='PAUSED' then 'PAUSED'
                        when p.starts_at>statement_timestamp() then 'SCHEDULED' else 'RUNNING' end status,
                   coalesce((select bool_or(include_children) from promotion_categories where promotion_id=p.id),false) "includeChildren"
              from promotions p where p.scheduled_pricing
            """;
    private final JdbcClient jdbc;

    public DiscountRepository(JdbcClient jdbc) { this.jdbc = jdbc; }

    public List<Map<String,Object>> list() {
        return jdbc.sql(DETAILS + " order by p.created_at desc,p.id").query().listOfRows();
    }

    public Map<String,Object> get(UUID id) {
        Map<String,Object> row = new LinkedHashMap<>(jdbc.sql(DETAILS + " and p.id=:id").param("id",id)
                .query().listOfRows().stream().findFirst().orElseThrow(() -> new NotFoundException("Discount not found")));
        row.put("targetIds", jdbc.sql("""
                select product_id from promotion_products where promotion_id=:id
                union all select category_id from promotion_categories where promotion_id=:id
                order by 1
                """).param("id",id).query(UUID.class).list());
        return row;
    }

    public List<Map<String,Object>> history(UUID id) {
        get(id);
        return jdbc.sql("""
                select version, actor_id "actorId", action, occurred_at "occurredAt"
                  from promotion_audit where promotion_id=:id order by version desc
                """).param("id",id).query().listOfRows();
    }

    @Transactional
    public Map<String,Object> delete(UUID id, UUID actor, Long version) {
        String status = lock(id,version);
        if ("DELETED".equals(status)) return get(id);
        updateStatus(id,actor,"DELETED","DELETE");
        return get(id);
    }

    @Transactional
    public Map<String,Object> save(UUID id, UUID actor, Draft draft) {
        validate(draft);
        UUID promotionId = id == null ? UUID.randomUUID() : id;
        if (id == null) {
            jdbc.sql("""
                    insert into promotions(id,name,slug,type,scope,discount_percent,discount_amount,fixed_price,
                                           starts_at,ends_at,flash_sale,stackable,scheduled_pricing,created_by,updated_by)
                    values(:id,:name,:slug,:type,:scope,:percent,:amount,:fixed,:start,:end,:flash,:stackable,true,:actor,:actor)
                    """).param("slug","discount-"+promotionId)
                    .params(values(promotionId,actor,draft)).update();
        } else {
            String status = lock(id,draft.version());
            if ("DELETED".equals(status) || "ENDED".equals(status)) {
                throw new ConflictException("Create a new draft to reuse this discount");
            }
            if ("ACTIVE".equals(status)) {
                throw new ConflictException("Pause the discount before editing it");
            }
            jdbc.sql("""
                    update promotions set name=:name,type=:type,scope=:scope,discount_percent=:percent,
                      discount_amount=:amount,fixed_price=:fixed,starts_at=:start,ends_at=:end,
                      flash_sale=:flash,stackable=:stackable,version=version+1,updated_by=:actor,updated_at=statement_timestamp()
                    where id=:id
                    """).params(values(promotionId,actor,draft)).update();
            jdbc.sql("delete from promotion_products where promotion_id=:id").param("id",id).update();
            jdbc.sql("delete from promotion_categories where promotion_id=:id").param("id",id).update();
        }
        if (draft.scope() == Scope.PRODUCT) {
            jdbc.sql("""
                    insert into promotion_products(promotion_id,product_id)
                    select :id,id from products where id in (:targets)
                    """).param("id",promotionId).param("targets",draft.targetIds()).update();
        } else {
            jdbc.sql("""
                    insert into promotion_categories(promotion_id,category_id,include_children)
                    select :id,id,:children from categories where id in (:targets)
                    """).param("id",promotionId).param("children",draft.includeChildren())
                    .param("targets",draft.targetIds()).update();
        }
        audit(promotionId,actor,id==null?"CREATE":"UPDATE");
        return get(promotionId);
    }

    private Map<String,Object> values(UUID id, UUID actor, Draft draft) {
        Map<String,Object> values = new LinkedHashMap<>();
        values.put("id",id);
        values.put("actor",actor);
        values.put("name",draft.name().strip());
        values.put("type",draft.type().name());
        values.put("scope",draft.scope().name());
        values.put("percent",draft.type()==Kind.PERCENT?draft.value():null);
        values.put("amount",draft.type()==Kind.AMOUNT?draft.value():null);
        values.put("fixed",draft.type()==Kind.FIXED_PRICE?draft.value():null);
        values.put("start",draft.startsAt());
        values.put("end",draft.endsAt());
        values.put("flash",draft.flashSale());
        values.put("stackable",draft.stackable());
        return values;
    }

    @Transactional
    public Map<String,Object> changeStatus(UUID id, UUID actor, Long version, boolean enable) {
        String status = lock(id,version);
        if ("DELETED".equals(status) || "ENDED".equals(status)) {
            throw new ConflictException("Create a new draft to reuse this discount");
        }
        if (enable == "ACTIVE".equals(status)) return get(id);
        if (enable) {
            Map<String,Object> stored = get(id);
            List<OffsetDateTime> schedule = jdbc.sql("select starts_at,ends_at from promotions where id=:id and ends_at>statement_timestamp()")
                    .param("id",id).query((rs,n)->List.of(rs.getObject(1,OffsetDateTime.class),rs.getObject(2,OffsetDateTime.class)))
                    .optional().orElseThrow(()->new ConflictException("Discount has ended"));
            @SuppressWarnings("unchecked") List<UUID> targets = (List<UUID>) stored.get("targetIds");
            Integer invalid = (Integer) preview(id,new Draft((String)stored.get("name"),
                    Scope.valueOf((String)stored.get("scope")), Kind.valueOf((String)stored.get("type")),
                    (BigDecimal)stored.get("value"),targets,(boolean)stored.get("includeChildren"),
                    (boolean)stored.get("flashSale"),schedule.get(0),schedule.get(1),version,
                    (boolean)stored.get("stackable"))).get("invalidCount");
            if (invalid > 0) throw new ConflictException("Some SKUs would cost less than 1 VND");
        }
        updateStatus(id,actor,enable?"ACTIVE":"PAUSED",enable?"ENABLE":"PAUSE");
        return get(id);
    }

    private void updateStatus(UUID id, UUID actor, String status, String action) {
        jdbc.sql("""
                update promotions set status=:status,version=version+1,updated_by=:actor,updated_at=statement_timestamp()
                 where id=:id
                """).param("status",status).param("actor",actor).param("id",id).update();
        audit(id,actor,action);
    }

    private String lock(UUID id, Long version) {
        return jdbc.sql("""
                select version,case when status not in ('DRAFT','DELETED') and ends_at<=statement_timestamp()
                     then 'ENDED' else status end status
                  from promotions where id=:id and scheduled_pricing for update
                """).param("id",id).query((rs,n)->{
            if (version == null || rs.getLong("version") != version) {
                throw new ConflictException("Discount was changed. Reload it before saving");
            }
            return rs.getString("status");
        }).optional().orElseThrow(()->new NotFoundException("Discount not found"));
    }

    private void audit(UUID id, UUID actor, String action) {
        jdbc.sql("""
                insert into promotion_audit(promotion_id,version,actor_id,action,details)
                select p.id,p.version,:actor,:action,to_jsonb(p)||jsonb_build_object(
                  'productIds',(select jsonb_agg(product_id order by product_id) from promotion_products where promotion_id=p.id),
                  'categoryTargets',(select jsonb_agg(to_jsonb(t) order by category_id) from promotion_categories t where promotion_id=p.id))
                from promotions p where p.id=:id
                """).param("id",id).param("actor",actor).param("action",action).update();
    }

    public Map<String,Object> preview(UUID id, Draft draft) {
        validate(draft);
        UUID candidateId=id==null?new UUID(0,0):id;
        OffsetDateTime now=OffsetDateTime.now(java.time.ZoneOffset.UTC);
        OffsetDateTime previewAt=now.isBefore(draft.startsAt()) || !now.isBefore(draft.endsAt())?draft.startsAt():now;
        String target = draft.scope()==Scope.PRODUCT ? "p.id in (:targets)" :
                "exists(select 1 from categories c where c.id in (:targets) and category_matches(p.category_id,c.id,:children))";
        var query = jdbc.sql("""
                select p.id "productId",p.name "productName",v.sku,v.price "basePrice",
                       promotion_price(v.price,:type,:value) "proposedPrice",
                       coalesce(result.price,v.price) "effectivePrice",
                       coalesce(cardinality(result.ids),0) "appliedCount",
                       coalesce(:id=any(result.ids),false) "draftApplied"
                  from products p join product_variants v on v.product_id=p.id
                  left join lateral resolve_scheduled_price(v.price,array_append(array(
                    select r from scheduled_price_rules(p.id,p.category_id,:previewAt) r where r.id<>:id
                  ),row(:id,:name,:type,:scope,:value,:start,:end,:stackable)::scheduled_price_rule)) result on true
                 where p.status='ACTIVE' and v.status='ACTIVE' and
                """ + target + " order by p.name,v.sku")
                .param("targets",draft.targetIds()).param("type",draft.type().name()).param("value",draft.value())
                .param("id",candidateId).param("name",draft.name()).param("scope",draft.scope().name())
                .param("start",draft.startsAt()).param("end",draft.endsAt()).param("stackable",draft.stackable())
                .param("previewAt",previewAt);
        if (draft.scope()==Scope.CATEGORY) query.param("children",draft.includeChildren());
        var rows = query.query().listOfRows();
        var affected = rows.stream().filter(row->{
            BigDecimal proposed = (BigDecimal)row.get("proposedPrice");
            return proposed.compareTo(BigDecimal.ONE)>=0 && proposed.compareTo((BigDecimal)row.get("basePrice"))<0;
        }).toList();
        int invalid = (int)rows.stream().filter(row->((BigDecimal)row.get("proposedPrice")).compareTo(BigDecimal.ONE)<0).count();
        var conflicts = jdbc.sql("""
                select distinct r.id,r.name,(r.stackable and :stackable) "canStack" from promotions r
                 where r.scheduled_pricing and r.status='ACTIVE'
                   and r.id<>:excluded and r.starts_at<:end and r.ends_at>:start
                   and exists(select 1 from products p where p.status='ACTIVE' and
                """ + target + """
                   and (exists(select 1 from promotion_products t where t.promotion_id=r.id and t.product_id=p.id)
                        or exists(select 1 from promotion_categories t where t.promotion_id=r.id
                                  and category_matches(p.category_id,t.category_id,t.include_children))))
                 order by r.name,r.id
                """).param("targets",draft.targetIds()).param("excluded",candidateId).param("stackable",draft.stackable())
                .param("start",draft.startsAt()).param("end",draft.endsAt());
        if (draft.scope()==Scope.CATEGORY) conflicts.param("children",draft.includeChildren());
        return Map.of("productCount",affected.stream().map(row->row.get("productId")).distinct().count(),
                "variantCount",affected.size(),"invalidCount",invalid,"rows",rows.stream().limit(100).toList(),
                "conflicts",conflicts.query().listOfRows(),"previewAt",previewAt);
    }

    private void validate(Draft draft) {
        if (draft.name()==null || draft.name().isBlank() || draft.name().strip().length()>200
                || draft.scope()==null || draft.type()==null || draft.value()==null
                || draft.startsAt()==null || draft.endsAt()==null || !draft.endsAt().isAfter(draft.startsAt())
                || draft.targetIds()==null || draft.targetIds().isEmpty() || draft.targetIds().size()>500
                || draft.targetIds().stream().anyMatch(java.util.Objects::isNull)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"Invalid discount details, schedule or targets");
        }
        BigDecimal value = draft.value().stripTrailingZeros();
        if (draft.stackable() && draft.type()==Kind.FIXED_PRICE) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"Fixed price discounts cannot stack");
        }
        if (value.signum()<=0 || (draft.type()==Kind.PERCENT
                ? value.scale()>2 || value.compareTo(BigDecimal.valueOf(100))>=0
                : value.scale()>0 || value.compareTo(new BigDecimal("999999999999"))>0)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"Invalid discount value");
        }
        String table = draft.scope()==Scope.PRODUCT?"products":"categories";
        long count = jdbc.sql("select count(*) from "+table+" where id in (:ids)")
                .param("ids",draft.targetIds()).query(Long.class).single();
        if (count!=draft.targetIds().size()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"Discount targets must exist and be unique");
        }
    }
}
