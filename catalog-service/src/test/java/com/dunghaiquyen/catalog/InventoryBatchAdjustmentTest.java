package com.dunghaiquyen.catalog;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.dunghaiquyen.catalog.api.ConflictException;
import com.dunghaiquyen.catalog.persistence.InventoryReports;
import com.dunghaiquyen.catalog.persistence.PublicCatalogRepository;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.jdbc.Sql;

@SpringBootTest(properties = "spring.datasource.url=jdbc:h2:mem:batch-adjustment;MODE=PostgreSQL;DB_CLOSE_DELAY=-1")
@Sql(scripts = "/schema.sql", statements = {
    """
    create table inventory_documents(id uuid primary key, document_no bigint);
    """,
    """
    create table inventory_transactions(id uuid primary key, variant_id uuid, transaction_type varchar,
      quantity integer, idempotency_key varchar unique, before_stock_quantity integer, after_stock_quantity integer,
      before_reserved_quantity integer, after_reserved_quantity integer, occurred_at timestamp, created_at timestamp,
      document_id uuid, order_ref uuid, return_ref uuid, actor_ref uuid, reason varchar, ledger_entry boolean);
    """,
    """
    create table inventory_batches(id uuid primary key, variant_id uuid, incoming_transaction_id uuid,
      received_at timestamp, recorded_at timestamp, opening_balance boolean, initial_quantity integer,
      adjustment_quantity bigint not null default 0, remaining_quantity integer,
      check (remaining_quantity between 0 and initial_quantity + adjustment_quantity));
    """,
    """
    create table inventory_batch_allocations(transaction_id uuid, batch_id uuid, quantity integer,
      primary key (transaction_id, batch_id));
    """
})
class InventoryBatchAdjustmentTest {
    @Autowired JdbcClient jdbc;
    @Autowired PublicCatalogRepository repository;
    @Autowired InventoryReports reports;

    @Test void creditsSelectedDepletedBatchAndUsesItsOriginalDateForFifo() {
        UUID variant = UUID.randomUUID();
        UUID otherVariant = UUID.randomUUID();
        UUID product = UUID.randomUUID();
        jdbc.sql("insert into products(id,name) values(:product,'Áo')").param("product", product).update();
        for (UUID id : List.of(variant, otherVariant)) {
            jdbc.sql("""
                    insert into product_variants(id,product_id,sku,stock_quantity,reserved_quantity,version)
                    values(:id,:product,:sku,0,0,1)
                    """).param("id", id).param("product", product).param("sku", id.toString()).update();
        }

        UUID older = seedBatch(variant, "2024-11-01 08:00:00", 2, 0);
        UUID newer = seedBatch(variant, "2024-11-20 08:00:00", 5, 5);
        UUID foreign = seedBatch(otherVariant, "2024-11-01 08:00:00", 1, 1);
        assertThat(reports.adjustmentBatches(variant)).extracting(InventoryReports.AdjustmentBatch::id)
                .containsExactly(newer, older);
        var original = reports.adjustmentBatches(variant).get(1);
        UUID request = UUID.randomUUID();

        repository.changeStock(request, variant, 3, "ADJUSTMENT_UP", "Kiểm kê", null, older);
        repository.changeStock(request, variant, 3, "ADJUSTMENT_UP", "Kiểm kê", null, older);
        assertThatThrownBy(() -> repository.changeStock(UUID.randomUUID(), variant, 1, "ADJUSTMENT_UP", "Kiểm kê", null, foreign))
                .isInstanceOf(ConflictException.class);

        assertThat(reports.adjustmentBatches(variant).get(1))
                .isEqualTo(new InventoryReports.AdjustmentBatch(older, original.receivedAt(), 3, original.documentCode()));
        assertThat(jdbc.sql("select initial_quantity from inventory_batches where id=:id")
                .param("id", older).query(Integer.class).single()).isEqualTo(2);
        assertThat(jdbc.sql("select count(*) from inventory_transactions where transaction_type='ADJUSTMENT_UP'")
                .query(Integer.class).single()).isEqualTo(1);
        assertThat(jdbc.sql("select quantity from inventory_batch_allocations where batch_id=:id")
                .param("id", older).query(Integer.class).single()).isEqualTo(3);

        var stock = repository.changeStock(UUID.randomUUID(), variant, 4, "EXPORT", "Xuất kho", null, null);
        assertThat(stock.get("stockQuantity")).isEqualTo(4);
        assertThat(reports.adjustmentBatches(variant)).extracting(InventoryReports.AdjustmentBatch::remaining)
                .containsExactly(4, 0);
    }

    private UUID seedBatch(UUID variant, String receivedAt, int initial, int remaining) {
        UUID transaction = UUID.randomUUID();
        UUID batch = UUID.randomUUID();
        jdbc.sql("insert into inventory_transactions(id,variant_id,transaction_type,quantity) values(:id,:variant,'IMPORT',:initial)")
                .param("id", transaction).param("variant", variant).param("initial", initial).update();
        jdbc.sql("""
                insert into inventory_batches(id,variant_id,incoming_transaction_id,received_at,recorded_at,
                    opening_balance,initial_quantity,remaining_quantity)
                values(:id,:variant,:transaction,cast(:received as timestamp),current_timestamp,false,:initial,:remaining)
                """).param("id", batch).param("variant", variant).param("transaction", transaction).param("received", receivedAt)
                .param("initial", initial).param("remaining", remaining).update();
        jdbc.sql("update product_variants set stock_quantity=stock_quantity+:remaining where id=:variant")
                .param("remaining", remaining).param("variant", variant).update();
        return batch;
    }
}
