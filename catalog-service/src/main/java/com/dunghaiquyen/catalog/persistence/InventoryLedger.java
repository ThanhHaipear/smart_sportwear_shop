package com.dunghaiquyen.catalog.persistence;

import com.dunghaiquyen.catalog.api.ConflictException;
import com.dunghaiquyen.catalog.api.NotFoundException;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class InventoryLedger {
    private final JdbcClient jdbc;

    public InventoryLedger(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    public record Balance(UUID variantId, int stock, int reserved) {}
    public record Movement(String key, String type, int delta, int reservedDelta, Instant occurredAt,
                           UUID documentId, UUID orderId, UUID returnId, UUID actor, String note) {}
    public record ReturnLine(@NotNull UUID variantId, @Positive int quantity) {}
    private record Batch(UUID id, int remaining) {}
    private record Allocation(UUID transactionId, UUID batchId, int restorable) {}

    public Balance lock(UUID variantId) {
        return jdbc.sql("select stock_quantity,reserved_quantity from product_variants where id=:id for update")
                .param("id", variantId).query((rs, row) -> new Balance(variantId, rs.getInt(1), rs.getInt(2)))
                .optional().orElseThrow(() -> new NotFoundException("Variant not found: " + variantId));
    }

    // Callers hold the row lock and share the transaction with their source document or reservation.
    @Transactional
    public void record(Balance balance, Movement movement) {
        record(balance, movement, null);
    }

    @Transactional
    public void record(Balance balance, Movement movement, UUID batchId) {
        if (batchId != null && (!"ADJUSTMENT_UP".equals(movement.type()) || movement.delta() <= 0)) {
            throw new ConflictException("Chỉ có thể chọn lô nhập khi tăng tồn.");
        }
        if (recorded(movement.key())) return;
        int stock = Math.addExact(balance.stock(), movement.delta());
        int reserved = Math.addExact(balance.reserved(), movement.reservedDelta());
        if (reserved < 0 || stock < reserved) {
            throw new ConflictException("Insufficient available stock: " + balance.variantId());
        }
        UUID transaction = insert(balance, movement, stock, reserved);
        if (batchId != null) {
            int updated = jdbc.sql("""
                    update inventory_batches
                    set remaining_quantity=remaining_quantity+:quantity, adjustment_quantity=adjustment_quantity+:quantity
                    where id=:batch and variant_id=:variant and received_at is not null
                    """).param("quantity", movement.delta()).param("batch", batchId).param("variant", balance.variantId()).update();
            if (updated == 0) throw new ConflictException("Lô nhập đã chọn không hợp lệ cho SKU này.");
            addAllocation(transaction, batchId, movement.delta());
        } else if (movement.delta() > 0) {
            addBatch(balance.variantId(), transaction, movement.delta(),
                    movement.type().equals("IMPORT") ? movement.occurredAt() : null, false);
        } else {
            allocate(balance.variantId(), transaction, -movement.delta());
        }
        updateBalance(balance.variantId(), stock, reserved);
    }

    @Transactional
    public void opening(UUID variantId, int quantity) {
        if (quantity == 0) return;
        var movement = new Movement("opening:" + variantId, "OPENING", quantity, 0, Instant.now(),
                null, null, null, null, null);
        UUID transaction = insert(new Balance(variantId, 0, 0), movement, quantity, 0);
        addBatch(variantId, transaction, quantity, null, true);
    }

    @Transactional
    public void restoreOrder(UUID orderId, UUID returnId, List<ReturnLine> requested) {
        // Serialize with confirmation, even if the cancellation request reaches Catalog first.
        var reservation = jdbc.sql("""
                select id,status from inventory_reservations where order_ref=:order order by created_at desc for update
                """).param("order", orderId).query((rs, row) -> new OrderReservation(rs.getObject(1, UUID.class), rs.getString(2)))
                .list().stream().findFirst();
        if (reservation.isEmpty()) return;
        var source = reservation.get();
        var items = jdbc.sql("select variant_id,quantity from inventory_reservation_items where reservation_id=:id order by variant_id")
                .param("id", source.id()).query((rs, row) -> new ReturnLine(rs.getObject(1, UUID.class), rs.getInt(2))).list();
        if ("ACTIVE".equals(source.status()) && returnId == null) {
            for (var item : items) {
                var balance = lock(item.variantId());
                updateBalance(item.variantId(), balance.stock(), balance.reserved() - item.quantity());
            }
            jdbc.sql("update inventory_reservations set status='RELEASED',updated_at=current_timestamp where id=:id")
                    .param("id", source.id()).update();
            return;
        }
        if (!"CONFIRMED".equals(source.status())) return;
        var trackedVariants = jdbc.sql("""
                select variant_id from inventory_transactions
                 where order_ref=:order and transaction_type='ONLINE_SALE' and ledger_entry
                """).param("order", orderId).query(UUID.class).list();
        for (ReturnLine item : items) {
            int quantity = returnId == null ? item.quantity() : requested.stream()
                    .filter(line -> item.variantId().equals(line.variantId())).mapToInt(ReturnLine::quantity).reduce(0, Math::addExact);
            if (quantity == 0) continue;
            var balance = lock(item.variantId());
            if (trackedVariants.contains(item.variantId())) restore(balance, orderId, returnId, quantity);
            else restoreBeforeOpening(balance, orderId, returnId, Math.min(quantity, item.quantity()), item.quantity());
        }
    }

    private record OrderReservation(UUID id, String status) {}

    private void restoreBeforeOpening(Balance balance, UUID orderId, UUID returnId, int requested, int original) {
        long restored = jdbc.sql("""
                select coalesce(sum(quantity),0) from inventory_transactions
                where order_ref=:order and variant_id=:variant and transaction_type='ONLINE_RESTOCK'
                """).param("order", orderId).param("variant", balance.variantId()).query(Long.class).single();
        int quantity = (int)Math.min(requested, original - restored);
        if (quantity <= 0) return;
        record(balance, new Movement(restoreKey(balance, orderId, returnId), "ONLINE_RESTOCK", quantity, 0,
                Instant.now(), null, orderId, returnId, null, "Đơn có trước mốc mở sổ · chưa rõ ngày nhập"));
    }

    private String restoreKey(Balance balance, UUID orderId, UUID returnId) {
        return (returnId == null ? "restore:cancel:" + orderId : "restore:return:" + returnId) + ":" + balance.variantId();
    }

    private void restore(Balance balance, UUID orderId, UUID returnId, int requested) {
        String key = restoreKey(balance, orderId, returnId);
        if (recorded(key)) return;
        List<Allocation> allocations = jdbc.sql("""
                select a.transaction_id,a.batch_id,a.quantity-a.restored_quantity restorable
                  from inventory_batch_allocations a join inventory_transactions t on t.id=a.transaction_id
                  join inventory_batches b on b.id=a.batch_id
                 where t.order_ref=:order and t.variant_id=:variant and t.transaction_type='ONLINE_SALE'
                   and a.quantity>a.restored_quantity
                 order by b.opening_balance desc,coalesce(b.received_at,b.recorded_at),b.recorded_at,b.id
                """).param("order", orderId).param("variant", balance.variantId())
                .query((rs, row) -> new Allocation(rs.getObject(1, UUID.class), rs.getObject(2, UUID.class), rs.getInt(3))).list();
        int quantity = Math.min(requested, allocations.stream().mapToInt(Allocation::restorable).sum());
        if (quantity == 0) return;
        int stock = Math.addExact(balance.stock(), quantity);
        UUID transaction = insert(balance, new Movement(key, "ONLINE_RESTOCK", quantity, 0, Instant.now(),
                null, orderId, returnId, null, null), stock, balance.reserved());
        int remaining = quantity;
        var restoredByBatch = new LinkedHashMap<UUID, Integer>();
        for (var allocation : allocations) {
            if (remaining == 0) break;
            int restored = Math.min(remaining, allocation.restorable());
            jdbc.sql("update inventory_batches set remaining_quantity=remaining_quantity+:quantity where id=:batch")
                    .param("quantity", restored).param("batch", allocation.batchId()).update();
            jdbc.sql("""
                    update inventory_batch_allocations set restored_quantity=restored_quantity+:quantity
                    where batch_id=:batch and transaction_id=:source
                    """).param("quantity", restored).param("batch", allocation.batchId())
                    .param("source", allocation.transactionId()).update();
            restoredByBatch.merge(allocation.batchId(), restored, Integer::sum);
            remaining -= restored;
        }
        restoredByBatch.forEach((batch, amount) -> addAllocation(transaction, batch, amount));
        updateBalance(balance.variantId(), stock, balance.reserved());
    }

    private boolean recorded(String key) {
        return jdbc.sql("select id from inventory_transactions where idempotency_key=:key")
                .param("key", key).query(UUID.class).optional().isPresent();
    }

    private UUID insert(Balance balance, Movement movement, int stock, int reserved) {
        UUID id = UUID.randomUUID();
        jdbc.sql("""
                insert into inventory_transactions(id,variant_id,transaction_type,quantity,idempotency_key,
                    before_stock_quantity,after_stock_quantity,before_reserved_quantity,after_reserved_quantity,
                    occurred_at,created_at,document_id,order_ref,return_ref,actor_ref,reason,ledger_entry)
                values(:id,:variant,:type,:quantity,:key,:before,:after,:reservedBefore,:reservedAfter,
                    :occurred,:recorded,:document,:order,:returnId,:actor,:note,true)
                """).param("id", id).param("variant", balance.variantId()).param("type", movement.type())
                .param("quantity", Math.abs(movement.delta())).param("key", movement.key())
                .param("before", balance.stock()).param("after", stock)
                .param("reservedBefore", balance.reserved()).param("reservedAfter", reserved)
                .param("occurred", Timestamp.from(movement.occurredAt())).param("recorded", Timestamp.from(Instant.now()))
                .param("document", movement.documentId()).param("order", movement.orderId())
                .param("returnId", movement.returnId()).param("actor", movement.actor()).param("note", movement.note()).update();
        return id;
    }

    private void addBatch(UUID variant, UUID transaction, int quantity, Instant received, boolean opening) {
        jdbc.sql("""
                insert into inventory_batches(id,variant_id,incoming_transaction_id,received_at,recorded_at,opening_balance,
                    initial_quantity,remaining_quantity)
                values(:id,:variant,:transaction,:received,:recorded,:opening,:quantity,:quantity)
                """).param("id", UUID.randomUUID()).param("variant", variant).param("transaction", transaction)
                .param("received", received == null ? null : Timestamp.from(received)).param("recorded", Timestamp.from(Instant.now()))
                .param("opening", opening).param("quantity", quantity).update();
    }

    private void allocate(UUID variant, UUID transaction, int remaining) {
        List<Batch> batches = jdbc.sql("""
                select id,remaining_quantity from inventory_batches where variant_id=:variant and remaining_quantity>0
                 order by opening_balance desc,coalesce(received_at,recorded_at),recorded_at,id
                """).param("variant", variant).query((rs, row) -> new Batch(rs.getObject(1, UUID.class), rs.getInt(2))).list();
        for (Batch batch : batches) {
            if (remaining == 0) break;
            int quantity = Math.min(batch.remaining(), remaining);
            jdbc.sql("update inventory_batches set remaining_quantity=remaining_quantity-:quantity where id=:id")
                    .param("quantity", quantity).param("id", batch.id()).update();
            addAllocation(transaction, batch.id(), quantity);
            remaining -= quantity;
        }
        if (remaining != 0) throw new IllegalStateException("Inventory batches do not match stock for " + variant);
    }

    private void addAllocation(UUID transaction, UUID batch, int quantity) {
        jdbc.sql("insert into inventory_batch_allocations(transaction_id,batch_id,quantity) values(:tx,:batch,:quantity)")
                .param("tx", transaction).param("batch", batch).param("quantity", quantity).update();
    }

    private void updateBalance(UUID variant, int stock, int reserved) {
        jdbc.sql("""
                update product_variants set stock_quantity=:stock,reserved_quantity=:reserved,
                    version=version+1,updated_at=current_timestamp where id=:id
                """).param("stock", stock).param("reserved", reserved).param("id", variant).update();
    }
}
