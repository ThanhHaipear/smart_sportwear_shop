package com.dunghaiquyen.catalog.persistence;

import com.dunghaiquyen.catalog.api.ConflictException;
import com.dunghaiquyen.catalog.api.NotFoundException;
import com.dunghaiquyen.catalog.persistence.InventoryUnits.Packaging;
import com.dunghaiquyen.catalog.persistence.InventoryUnits.Unit;
import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.function.Function;
import java.util.stream.Collectors;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class InventoryDocuments {
    public enum Kind { IMPORT, STORE_SALE, RESEND }
    public record DraftLine(@NotNull UUID variantId, @Positive int quantity, Instant occurredAt,
                            Unit unit, @Positive Integer unitFactor, UUID previousLineId) {}
    public record Draft(@NotNull UUID id, @NotNull Kind kind, @NotNull Instant occurredAt, @Size(max=1000) String note,
                        @Size(max=160) String title, @Size(max=100) String relatedOrderCode,
                        @NotEmpty @Size(max=100) List<@NotNull @Valid DraftLine> lines) {}
    public record Edit(@Positive int revision, @NotNull @Valid Draft draft) {}
    public record EnteredQuantity(int quantity, Unit unit, int factor, String baseUnit) {}
    public record Line(UUID id, UUID variantId, String sku, String productName, String size, String color,
                       int quantity, Instant occurredAt, EnteredQuantity entered, Packaging packaging, String productType) {}
    public record Header(UUID id, long number, Kind kind, Instant occurredAt, String note, String title, String relatedOrderCode, UUID createdBy,
                         Instant createdAt, UUID postedBy, Instant postedAt, int revision) {
        @JsonProperty public String documentCode() { return (kind == Kind.IMPORT ? "PN-" : "PX-") + number; }
        @JsonProperty public String salesCode() { return kind == Kind.STORE_SALE && postedAt != null ? "BH-TT-" + number : null; }
    }
    public record Document(Header header, List<Line> lines) {}
    public record RegisterEntry(UUID id, String kind, String documentCode, Instant occurredAt,
                                Instant postedAt, String salesCode, String orderCode, String title) {}

    private final JdbcClient jdbc;
    private final InventoryLedger ledger;
    private final InventoryUnits units;

    public InventoryDocuments(JdbcClient jdbc, InventoryLedger ledger, InventoryUnits units) {
        this.jdbc = jdbc;
        this.ledger = ledger;
        this.units = units;
    }

    @Transactional
    public Document create(Draft draft, UUID actor) {
        validateReference(draft);
        int inserted = jdbc.sql("""
                insert into inventory_documents(id,kind,occurred_at,note,title,related_order_code,created_by)
                values(:id,:kind,:at,:note,:title,:reference,:actor) on conflict(id) do nothing
                """).param("id", draft.id()).param("kind", draft.kind().name()).param("at", Timestamp.from(draft.occurredAt()))
                .param("note", draft.note()).param("title", trim(draft.title()))
                .param("reference", trim(draft.relatedOrderCode())).param("actor", actor).update();
        if (inserted == 1) saveLines(draft, Map.of());
        else if (!actor.equals(header(draft.id(), false).createdBy())) throw new ConflictException("Document ID already exists");
        return get(draft.id());
    }

    @Transactional
    public Document edit(UUID id, Edit edit) {
        Header header = header(id, true);
        Draft draft = edit.draft();
        validateReference(draft);
        requireDraft(header, edit.revision());
        if (!id.equals(draft.id()) || header.kind() != draft.kind()) {
            throw new ConflictException("Document ID and type cannot change");
        }
        jdbc.sql("""
                update inventory_documents set occurred_at=:at,note=:note,title=:title,related_order_code=:reference,
                    revision=revision+1 where id=:id
                """).param("id", id).param("at", Timestamp.from(draft.occurredAt())).param("note", draft.note())
                .param("title", trim(draft.title())).param("reference", trim(draft.relatedOrderCode())).update();
        Map<UUID, Line> previous = lines(id).stream().collect(Collectors.toMap(Line::id, Function.identity()));
        jdbc.sql("delete from inventory_document_lines where document_id=:id").param("id", id).update();
        saveLines(draft, previous);
        return get(id);
    }

    @Transactional
    public Document post(UUID id, int revision, UUID actor) {
        Header header = header(id, true);
        if (header.postedAt() != null) return get(id);
        requireDraft(header, revision);
        List<Line> lines = lines(id);
        // Lock all variants in database UUID order before recording lines in document order.
        lockVariants(lines.stream().map(Line::variantId).distinct().toList());
        for (Line line : lines) {
            boolean inbound = header.kind() == Kind.IMPORT;
            var balance = ledger.lock(line.variantId());
            int delta = inbound ? line.quantity() : -line.quantity();
            if (inbound && (long) balance.stock() + line.quantity() > Integer.MAX_VALUE) {
                throw new ConflictException("Tồn kho vượt giới hạn cho SKU " + line.sku());
            }
            if (!inbound && line.quantity() > balance.stock() - balance.reserved()) {
                throw new ConflictException("Tồn khả dụng không đủ cho SKU " + line.sku());
            }
            ledger.record(balance, new InventoryLedger.Movement("document:" + line.id(), header.kind().name(), delta, 0,
                    line.occurredAt(), id, null, null, actor, header.note()));
        }
        jdbc.sql("update inventory_documents set posted_at=:at,posted_by=:actor where id=:id")
                .param("at", Timestamp.from(Instant.now())).param("actor", actor).param("id", id).update();
        return get(id);
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public Document get(UUID id) {
        return new Document(header(id, false), lines(id));
    }

    public long count() {
        return jdbc.sql("select count(*) from inventory_documents").query(Long.class).single();
    }

    public List<Header> list(int limit, int offset) {
        return jdbc.sql("select * from inventory_documents order by created_at desc,document_no desc limit :limit offset :offset")
                .param("limit", limit).param("offset", offset).query((rs, row) -> readHeader(rs)).list();
    }

    public long registerCount() {
        return jdbc.sql("""
                select (select count(*) from inventory_documents) +
                       (select count(distinct order_ref) from inventory_transactions
                         where ledger_entry and transaction_type='ONLINE_SALE')
                """).query(Long.class).single();
    }

    public List<RegisterEntry> register(int limit, int offset) {
        return jdbc.sql("""
                select * from (
                    select id,kind,occurred_at,posted_at,created_at,
                           concat(case when kind='IMPORT' then 'PN-' else 'PX-' end, documented.document_no) document_code,
                           case when kind='STORE_SALE' and posted_at is not null then concat('BH-TT-',documented.document_no) end sales_code,
                           related_order_code order_code,title
                      from inventory_documents documented
                    union all
                    select order_ref,'ONLINE_SALE',coalesce(min(occurred_at), min(created_at)),min(created_at),min(created_at),
                           concat('PX-ON-',upper(left(cast(order_ref as text),8))),null,
                           concat('ORD-',upper(left(cast(order_ref as text),8))),null
                      from inventory_transactions
                     where ledger_entry and transaction_type='ONLINE_SALE' and order_ref is not null
                     group by order_ref
                ) register
                order by created_at desc, id desc limit :limit offset :offset
                """).param("limit", limit).param("offset", offset).query((rs, row) -> {
                    Timestamp posted = rs.getTimestamp("posted_at");
                    return new RegisterEntry(rs.getObject("id", UUID.class), rs.getString("kind"),
                            rs.getString("document_code"), rs.getTimestamp("occurred_at").toInstant(),
                            posted == null ? null : posted.toInstant(), rs.getString("sales_code"), rs.getString("order_code"),
                            rs.getString("title"));
                }).list();
    }

    private void requireDraft(Header header, int revision) {
        if (header.postedAt() != null || header.revision() != revision) {
            throw new ConflictException("Phiếu đã thay đổi. Hãy tải lại phiếu.");
        }
    }

    private void validateReference(Draft draft) {
        if (draft.kind() == Kind.RESEND && trim(draft.relatedOrderCode()) == null) {
            throw new ConflictException("Nhập mã đơn hàng cho phiếu xuất giao lại.");
        }
    }

    private static String trim(String value) {
        return value == null || value.isBlank() ? null : value.strip();
    }

    private Header header(UUID id, boolean lock) {
        return jdbc.sql("select * from inventory_documents where id=:id" + (lock ? " for update" : ""))
                .param("id", id).query((rs, row) -> readHeader(rs)).optional()
                .orElseThrow(() -> new NotFoundException("Không tìm thấy phiếu kho"));
    }

    private Header readHeader(java.sql.ResultSet rs) throws java.sql.SQLException {
        Timestamp posted = rs.getTimestamp("posted_at");
        return new Header(rs.getObject("id", UUID.class), rs.getLong("document_no"), Kind.valueOf(rs.getString("kind")),
                rs.getTimestamp("occurred_at").toInstant(), rs.getString("note"), rs.getString("title"),
                rs.getString("related_order_code"), rs.getObject("created_by", UUID.class),
                rs.getTimestamp("created_at").toInstant(), rs.getObject("posted_by", UUID.class),
                posted == null ? null : posted.toInstant(), rs.getInt("revision"));
    }

    private List<Line> lines(UUID id) {
        return jdbc.sql("""
                select l.*, v.stock_base_unit, v.stock_units_per_tube, v.stock_tubes_per_case, p.attributes->>'productType' product_type
                from inventory_document_lines l join product_variants v on v.id=l.variant_id join products p on p.id=v.product_id
                where l.document_id=:id order by l.position
                """).param("id", id).query((rs, row) -> new Line(rs.getObject("id", UUID.class),
                        rs.getObject("variant_id", UUID.class), rs.getString("sku"), rs.getString("product_name"),
                        rs.getString("size_label"), rs.getString("color_label"), rs.getInt("quantity"),
                        rs.getTimestamp("occurred_at").toInstant(),
                        rs.getString("entered_unit") == null ? null : new EnteredQuantity(rs.getInt("entered_quantity"),
                                Unit.valueOf(rs.getString("entered_unit")), rs.getInt("unit_factor"), rs.getString("base_unit")),
                        InventoryUnits.readPackaging(rs), rs.getString("product_type"))).list();
    }

    private void lockVariants(List<UUID> variants) {
        jdbc.sql("select id from product_variants where id in (:ids) order by id for update")
                .param("ids", variants).query(UUID.class).list();
    }

    private void saveLines(Draft draft, Map<UUID, Line> previous) {
        lockVariants(draft.lines().stream().map(DraftLine::variantId).distinct().toList());
        int position = 0;
        for (DraftLine line : draft.lines()) {
            Line original = line.previousLineId() == null ? null : previous.get(line.previousLineId());
            EnteredQuantity entered = enteredQuantity(line, original);
            long quantity = entered == null ? line.quantity() : (long) entered.quantity() * entered.factor();
            if (quantity > Integer.MAX_VALUE) throw new ConflictException("Số lượng quy đổi vượt giới hạn.");
            Instant occurred = draft.kind() == Kind.IMPORT && line.occurredAt() != null ? line.occurredAt() : draft.occurredAt();
            int inserted = jdbc.sql("""
                    insert into inventory_document_lines(id,document_id,position,variant_id,sku,product_name,size_label,
                        color_label,quantity,occurred_at,entered_quantity,entered_unit,unit_factor,base_unit)
                    select :id,:document,:position,v.id,v.sku,p.name,v.size_label,v.color_label,:quantity,:occurred,
                        :enteredQuantity,:enteredUnit,:factor,:baseUnit
                    from product_variants v join products p on p.id=v.product_id where v.id=:variant
                    """).param("id", UUID.randomUUID()).param("document", draft.id()).param("position", position++)
                    .param("variant", line.variantId()).param("quantity", (int) quantity)
                    .param("enteredQuantity", entered == null ? null : entered.quantity())
                    .param("enteredUnit", entered == null ? null : entered.unit().name())
                    .param("factor", entered == null ? null : entered.factor())
                    .param("baseUnit", entered == null ? null : entered.baseUnit())
                    .param("occurred", Timestamp.from(occurred)).update();
            if (inserted != 1) throw new NotFoundException("Variant not found: " + line.variantId());
        }
    }

    private EnteredQuantity enteredQuantity(DraftLine line, Line previous) {
        Unit unit = line.unit() == null ? Unit.BASE : line.unit();
        if (previous != null && previous.variantId().equals(line.variantId()) && previous.entered() != null
                && previous.entered().unit() == unit && Integer.valueOf(previous.entered().factor()).equals(line.unitFactor())) {
            return new EnteredQuantity(line.quantity(), unit, previous.entered().factor(), previous.entered().baseUnit());
        }
        Packaging packaging = units.get(line.variantId()).packaging();
        if (packaging == null && unit != Unit.BASE) {
            throw new ConflictException("SKU chưa có cấu hình quy đổi số lượng.");
        }
        int factor = packaging == null ? 1 : packaging.factor(unit);
        if (unit != Unit.BASE && !Integer.valueOf(factor).equals(line.unitFactor())) {
            throw new ConflictException("Quy cách đã thay đổi. Hãy chọn lại SKU trên phiếu.");
        }
        return packaging == null ? null : new EnteredQuantity(line.quantity(), unit, factor, packaging.baseUnit());
    }
}
