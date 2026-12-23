package com.dunghaiquyen.catalog;

import static org.assertj.core.api.Assertions.*;
import com.dunghaiquyen.catalog.persistence.PublicCatalogRepository;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.jdbc.Sql;

@SpringBootTest
@Sql("/schema.sql")
class AdminStockTest {
    @Autowired PublicCatalogRepository repository;
    @Autowired JdbcClient jdbc;
    UUID product=UUID.randomUUID(),variant=UUID.randomUUID(),actor=UUID.randomUUID();
    @BeforeEach void seed() {
        jdbc.sql("insert into products(id,name,slug,status,version) values(:id,'Test','test','ACTIVE',1)").param("id",product).update();
        jdbc.sql("insert into product_variants(id,product_id,sku,size_label,color_label,stock_quantity,reserved_quantity,status,version,updated_at) values(:id,:p,'TEST','XL','Blue',10,3,'ACTIVE',1,current_timestamp)").param("id",variant).param("p",product).update();
    }
    @Test void rejectsNegativeZeroAndOverflowWithoutChangingStock() {
        for(String type:new String[]{"IMPORT","EXPORT","ADJUSTMENT_UP","ADJUSTMENT_DOWN"}) {
            for(int quantity:new int[]{-5,0}) assertThatThrownBy(()->change(UUID.randomUUID(),quantity,type)).isInstanceOf(IllegalArgumentException.class);
        }
        assertThatThrownBy(()->change(UUID.randomUUID(),Integer.MAX_VALUE,"IMPORT")).isInstanceOf(IllegalArgumentException.class);
        assertThat(stock()).isEqualTo(10);
        assertThat(count()).isZero();
    }
    @Test void protectsReservedStockAndReplaysSuccessfulExportAtZeroAvailability() {
        UUID request=UUID.randomUUID();
        assertThatThrownBy(()->change(UUID.randomUUID(),8,"EXPORT")).isInstanceOf(IllegalStateException.class);
        change(request,7,"EXPORT");
        change(request,7,"EXPORT");
        assertThat(stock()).isEqualTo(3);
        assertThat(count()).isEqualTo(1);
        assertThatThrownBy(()->change(request,6,"EXPORT")).isInstanceOf(IllegalStateException.class);
    }
    @Test void importAndAdjustRecordCorrectBeforeAndAfterAndSearchSizeColor() {
        change(UUID.randomUUID(),2,"IMPORT");
        change(UUID.randomUUID(),1,"ADJUSTMENT_DOWN");
        change(UUID.randomUUID(),3,"ADJUSTMENT_UP");
        assertThat(stock()).isEqualTo(14);
        assertThat(count()).isEqualTo(3);
        assertThat(repository.inventoryCount("XL")).isEqualTo(1);
        assertThat(repository.inventory("Blue",25,0)).hasSize(1);
    }
    @Test void inventoryReportUsesAvailableStockAndRealTotals() {
        var report=repository.inventoryReport(7);
        assertThat(((Number)report.get("totalStockQuantity")).longValue()).isEqualTo(10);
        assertThat(((Number)report.get("totalReservedQuantity")).longValue()).isEqualTo(3);
        assertThat(((Number)report.get("totalAvailableQuantity")).longValue()).isEqualTo(7);
        assertThat(((Number)report.get("lowStockCount")).longValue()).isEqualTo(1);
    }
    private void change(UUID id,int quantity,String type) { repository.changeStock(id,variant,quantity,type,"test",actor); }
    private int stock() { return jdbc.sql("select stock_quantity from product_variants where id=:id").param("id",variant).query(Integer.class).single(); }
    private long count() { return jdbc.sql("select count(*) from inventory_transactions").query(Long.class).single(); }
}
