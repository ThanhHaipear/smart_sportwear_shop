package com.dunghaiquyen.catalog.persistence;

import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

@Repository
public class InventoryReports {
    private static final ZoneId SHOP_ZONE = ZoneId.of("Asia/Ho_Chi_Minh");
    private static final String FROM = """
            from inventory_transactions t join product_variants v on v.id=t.variant_id
            join products p on p.id=v.product_id left join inventory_documents d on d.id=t.document_id
            where (cast(:from as timestamptz) is null or t.created_at>=:from)
            and (cast(:until as timestamptz) is null or t.created_at<:until)
            and (cast(:variant as uuid) is null or v.id=:variant)
            and (:kind='' or t.transaction_type=:kind)
            and (:keyword='' or lower(v.sku) like :match or lower(p.name) like :match
                 or lower(d.title) like :match or lower(d.related_order_code) like :match
                 or (d.id is not null and lower(concat(case when d.kind='IMPORT' then 'PN-' else 'PX-' end,d.document_no)) like :match)
                 or (d.kind='STORE_SALE' and d.posted_at is not null and lower(concat('BH-TT-',d.document_no)) like :match)
                 or (t.order_ref is not null and (lower(concat('ORD-',left(cast(t.order_ref as text),8))) like :match
                     or lower(concat('PX-ON-',left(cast(t.order_ref as text),8))) like :match
                     or lower(concat('BH-ON-',left(cast(t.order_ref as text),8))) like :match)))
            """;
    private final JdbcClient jdbc;

    public InventoryReports(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    public record Filter(LocalDate from, LocalDate through, UUID variant, String kind, String keyword) {}
    public record Entry(UUID id, UUID variantId, String sku, String type, int quantity, Integer beforeStock,
                        Integer afterStock, Integer afterReserved, Instant occurredAt, Instant recordedAt, UUID documentId,
                        String documentCode, UUID orderId, String orderCode, UUID actorId, String note, boolean ledgerEntry,
                        String baseUnit) {}
    public record Summary(Instant openedAt, Instant from, Instant until, long opening, long inbound, long storeSales,
                          long onlineSales, long resends, long returned, long adjustments, long closing, String baseUnit) {}
    public record Batch(UUID id, String sku, String productName, Instant receivedAt, int initial, int remaining,
                        UUID documentId, Integer ageDays, int available, long soldLast30Days, String baseUnit) {}
    public record AdjustmentBatch(UUID id, Instant receivedAt, int remaining, String documentCode) {}

    public List<AdjustmentBatch> adjustmentBatches(UUID variant) {
        return jdbc.sql("""
                select b.id,b.received_at,b.remaining_quantity,d.document_no
                from inventory_batches b join inventory_transactions i on i.id=b.incoming_transaction_id
                left join inventory_documents d on d.id=i.document_id
                where b.variant_id=:variant and b.received_at is not null
                order by b.received_at desc,b.recorded_at desc,b.id
                """).param("variant", variant).query((rs, row) -> {
                    Long documentNumber = rs.getObject("document_no", Long.class);
                    return new AdjustmentBatch(rs.getObject("id", UUID.class), rs.getTimestamp("received_at").toInstant(),
                            rs.getInt("remaining_quantity"), documentNumber == null ? null : "PN-" + documentNumber);
                }).list();
    }

    private JdbcClient.StatementSpec query(String sql, Filter filter) {
        String keyword = filter.keyword() == null ? "" : filter.keyword().trim().toLowerCase(Locale.ROOT);
        return jdbc.sql(sql).param("from", start(filter.from())).param("until", end(filter.through()))
                .param("variant", filter.variant()).param("kind", filter.kind() == null ? "" : filter.kind())
                .param("keyword", keyword).param("match", "%" + keyword + "%");
    }

    public long count(Filter filter) {
        return query("select count(*) " + FROM, filter).query(Long.class).single();
    }

    public List<Entry> entries(Filter filter, int limit, int offset) {
        return query("""
                select t.*,v.sku,v.stock_base_unit,d.document_no,d.kind,
                       case when d.id is not null then concat(case when d.kind='IMPORT' then 'PN-' else 'PX-' end,d.document_no) end document_code,
                       case when t.order_ref is not null then upper(concat('ORD-',left(cast(t.order_ref as text),8)))
                            else d.related_order_code end order_code
                """ + FROM + " order by t.created_at desc,t.id desc limit :limit offset :offset", filter)
                .param("limit", limit).param("offset", offset).query((rs, row) -> new Entry(
                        rs.getObject("id", UUID.class), rs.getObject("variant_id", UUID.class), rs.getString("sku"),
                        rs.getString("transaction_type"), rs.getInt("quantity"), rs.getObject("before_stock_quantity", Integer.class),
                        rs.getObject("after_stock_quantity", Integer.class), rs.getObject("after_reserved_quantity", Integer.class),
                        rs.getTimestamp("occurred_at") == null ? null : rs.getTimestamp("occurred_at").toInstant(),
                        rs.getTimestamp("created_at").toInstant(), rs.getObject("document_id", UUID.class),
                        rs.getString("document_code"), rs.getObject("order_ref", UUID.class), rs.getString("order_code"),
                        rs.getObject("actor_ref", UUID.class), rs.getString("reason"), rs.getBoolean("ledger_entry"),
                        rs.getString("stock_base_unit"))).list();
    }

    public Summary summary(Filter filter) {
        Instant openedAt = jdbc.sql("select started_at from inventory_ledger_start")
                .query((rs, row) -> rs.getTimestamp(1).toInstant()).single();
        Timestamp lower = start(filter.from());
        Timestamp cutoff = Timestamp.from(openedAt);
        if (lower == null || lower.before(cutoff)) lower = cutoff;
        Timestamp upper = end(filter.through());
        if (upper != null && upper.before(lower)) upper = lower;
        Timestamp periodStart = lower;
        Timestamp periodEnd = upper;
        return jdbc.sql("""
                select
                  coalesce(sum(delta) filter(where created_at<:from or (created_at=:opened and kind='OPENING')),0) opening,
                  coalesce(sum(delta) filter(where in_period and kind='IMPORT'),0) inbound,
                  -coalesce(sum(delta) filter(where in_period and kind='STORE_SALE'),0) store_sales,
                  -coalesce(sum(delta) filter(where in_period and kind='ONLINE_SALE'),0) online_sales,
                  -coalesce(sum(delta) filter(where in_period and kind='RESEND'),0) resends,
                  coalesce(sum(delta) filter(where in_period and kind='ONLINE_RESTOCK'),0) returned,
                  coalesce(sum(delta) filter(where in_period and kind not in ('IMPORT','STORE_SALE','ONLINE_SALE','RESEND','ONLINE_RESTOCK')
                    and not (created_at=:opened and kind='OPENING')),0) adjustments,
                  coalesce(sum(delta),0) closing,
                  (select stock_base_unit from product_variants where id=cast(:variant as uuid)) base_unit
                from (
                  select created_at, transaction_type kind, after_stock_quantity-before_stock_quantity delta,
                         created_at>=:from in_period
                    from inventory_transactions
                   where ledger_entry and (cast(:until as timestamptz) is null or created_at<:until)
                     and (cast(:variant as uuid) is null or variant_id=:variant)
                ) tally
                """).param("from", lower).param("until", upper).param("opened", cutoff).param("variant", filter.variant())
                .query((rs, row) -> new Summary(openedAt, periodStart.toInstant(), periodEnd == null ? null : periodEnd.toInstant(),
                        rs.getLong("opening"), rs.getLong("inbound"), rs.getLong("store_sales"), rs.getLong("online_sales"),
                        rs.getLong("resends"), rs.getLong("returned"), rs.getLong("adjustments"), rs.getLong("closing"),
                        rs.getString("base_unit"))).single();
    }

    private static final String BATCHES = """
            from inventory_batches b join inventory_transactions i on i.id=b.incoming_transaction_id
            join product_variants v on v.id=b.variant_id join products p on p.id=v.product_id
            where b.remaining_quantity>0
              and (cast(:variant as uuid) is null or b.variant_id=:variant)
              and (:keyword='' or lower(v.sku) like :match or lower(p.name) like :match)
            """;

    public long batchCount(Filter filter) {
        return batchQuery("select count(*) " + BATCHES, filter).query(Long.class).single();
    }

    public List<Batch> batches(Filter filter, int limit, int offset) {
        LocalDate today = LocalDate.now(SHOP_ZONE);
        return batchQuery("""
                select b.id,v.sku,p.name,b.received_at,b.initial_quantity,b.remaining_quantity,i.document_id,v.stock_base_unit,
                       v.stock_quantity-v.reserved_quantity available,
                       coalesce((select sum(s.quantity) from inventory_transactions s
                         where s.variant_id=v.id and s.transaction_type in ('STORE_SALE','ONLINE_SALE') and s.ledger_entry
                         and s.created_at>=:recent),0) -
                       coalesce((select sum(r.quantity) from inventory_transactions r
                         where r.variant_id=v.id and r.transaction_type='ONLINE_RESTOCK' and r.ledger_entry
                         and exists(select 1 from inventory_transactions s where s.order_ref=r.order_ref
                              and s.variant_id=r.variant_id and s.transaction_type='ONLINE_SALE' and s.ledger_entry
                              and s.created_at>=:recent)),0) recent_sales
                """ + BATCHES + " order by b.received_at desc nulls last,b.recorded_at desc,b.id limit :limit offset :offset", filter)
                .param("recent", start(today.minusDays(29))).param("limit", limit).param("offset", offset)
                .query((rs, row) -> {
                    Timestamp stamp = rs.getTimestamp("received_at");
                    Integer days = stamp == null ? null : Math.max(0, (int) java.time.temporal.ChronoUnit.DAYS.between(
                            stamp.toInstant().atZone(SHOP_ZONE).toLocalDate(), today));
                    return new Batch(rs.getObject("id", UUID.class), rs.getString("sku"), rs.getString("name"),
                            stamp == null ? null : stamp.toInstant(), rs.getInt("initial_quantity"),
                            rs.getInt("remaining_quantity"), rs.getObject("document_id", UUID.class), days,
                            rs.getInt("available"), Math.max(0, rs.getLong("recent_sales")), rs.getString("stock_base_unit"));
                }).list();
    }

    private JdbcClient.StatementSpec batchQuery(String sql, Filter filter) {
        String keyword = filter.keyword() == null ? "" : filter.keyword().trim().toLowerCase(Locale.ROOT);
        return jdbc.sql(sql).param("variant", filter.variant()).param("keyword", keyword).param("match", "%" + keyword + "%");
    }

    public Instant onlineSaleRecordedAt(UUID orderId) {
        return jdbc.sql("""
                select created_at from inventory_transactions where order_ref=:id and transaction_type='ONLINE_SALE'
                  and ledger_entry order by created_at limit 1
                """).param("id", orderId).query((rs, row) -> rs.getTimestamp(1).toInstant()).optional().orElse(null);
    }

    private static Timestamp start(LocalDate day) {
        return day == null ? null : Timestamp.from(day.atStartOfDay(SHOP_ZONE).toInstant());
    }

    private static Timestamp end(LocalDate day) {
        return start(day == null ? null : day.plusDays(1));
    }
}
