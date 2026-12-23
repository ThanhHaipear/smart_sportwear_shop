package com.dunghaiquyen.catalog;

import static org.assertj.core.api.Assertions.assertThat;

import com.dunghaiquyen.catalog.domain.InventoryReservationService;
import com.dunghaiquyen.catalog.domain.InventoryReservationService.ReservationLine;
import com.dunghaiquyen.catalog.domain.InventoryReservationService.ReservationRequest;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.jdbc.Sql;

@SpringBootTest
@Sql(scripts = "/schema.sql", executionPhase = Sql.ExecutionPhase.BEFORE_TEST_CLASS)
class InventoryReservationConcurrencyTest {
    private static final UUID PRODUCT = UUID.fromString("10000000-0000-0000-0000-000000000001");
    private static final UUID VARIANT = UUID.fromString("20000000-0000-0000-0000-000000000001");
    @Autowired InventoryReservationService service;
    @Autowired JdbcClient jdbc;

    @BeforeEach void seed() {
        jdbc.sql("delete from inventory_transactions").update();
        jdbc.sql("delete from inventory_reservation_items").update();
        jdbc.sql("delete from inventory_reservations").update();
        jdbc.sql("delete from product_variants").update();
        jdbc.sql("delete from products").update();
        jdbc.sql("insert into products(id,name,slug,status,description,version) values(:id,'Shoe','shoe','ACTIVE','',1)")
                .param("id", PRODUCT).update();
        jdbc.sql("insert into product_variants(id,product_id,sku,size_label,color_label,price,stock_quantity,reserved_quantity,status,version,updated_at) values(:id,:p,'SKU-1','42','Black',100,5,0,'ACTIVE',1,current_timestamp)")
                .param("id", VARIANT).param("p", PRODUCT).update();
    }

    @Test void concurrentReservationsNeverOversell() throws Exception {
        int callers = 12;
        var pool = Executors.newFixedThreadPool(callers);
        var start = new CountDownLatch(1);
        List<Future<Boolean>> results = new ArrayList<>();
        for (int i=0;i<callers;i++) {
            int n=i;
            results.add(pool.submit(() -> {
                start.await();
                try {
                    service.reserve(new ReservationRequest(UUID.randomUUID(), "checkout-"+n, List.of(new ReservationLine(VARIANT,5))));
                    return true;
                } catch (RuntimeException expected) { return false; }
            }));
        }
        start.countDown();
        long successes=0;
        for (Future<Boolean> result:results) if(result.get()) successes++;
        pool.shutdown();
        assertThat(successes).isEqualTo(1);
        Integer reserved=jdbc.sql("select reserved_quantity from product_variants where id=:id").param("id",VARIANT).query(Integer.class).single();
        assertThat(reserved).isEqualTo(5);
    }

    @Test void retryWithSameKeyReturnsSameReservation() {
        var request=new ReservationRequest(UUID.randomUUID(),"same-key",List.of(new ReservationLine(VARIANT,2)));
        var first=service.reserve(request);
        var replay=service.reserve(request);
        assertThat(replay.reservationId()).isEqualTo(first.reservationId());
        assertThat(jdbc.sql("select reserved_quantity from product_variants where id=:id").param("id",VARIANT).query(Integer.class).single()).isEqualTo(2);
    }

    @Test void confirmedOrderRestoresOnlyOnceAndRecordsEveryMovement() {
        UUID order=UUID.randomUUID();
        var reservation=service.reserve(new ReservationRequest(order,"restore-test",List.of(new ReservationLine(VARIANT,2))));
        service.confirm(reservation.reservationId());
        service.confirm(reservation.reservationId());
        assertThat(stock()).isEqualTo(3);
        service.restoreCancelledOrder(order);
        service.restoreCancelledOrder(order);
        assertThat(stock()).isEqualTo(5);
        assertThat(jdbc.sql("select count(*) from inventory_transactions").query(Long.class).single()).isEqualTo(3);
        assertThat(jdbc.sql("select reserved_quantity from product_variants where id=:id").param("id",VARIANT).query(Integer.class).single()).isZero();
    }

    @Test void cancellingActiveReservationReleasesWithoutAddingStock() {
        UUID order=UUID.randomUUID();
        service.reserve(new ReservationRequest(order,"active-cancel",List.of(new ReservationLine(VARIANT,2))));
        service.restoreCancelledOrder(order);
        service.restoreCancelledOrder(order);
        assertThat(stock()).isEqualTo(5);
        assertThat(jdbc.sql("select reserved_quantity from product_variants where id=:id").param("id",VARIANT).query(Integer.class).single()).isZero();
        assertThat(jdbc.sql("select count(*) from inventory_transactions").query(Long.class).single()).isEqualTo(2);
    }

    @Test void concurrentRestorationNeverAddsStockTwice() throws Exception {
        UUID order=UUID.randomUUID();
        var reservation=service.reserve(new ReservationRequest(order,"parallel-restore",List.of(new ReservationLine(VARIANT,2))));
        service.confirm(reservation.reservationId());
        try(var pool=Executors.newFixedThreadPool(6)) {
            var tasks=new ArrayList<Future<?>>();
            for(int n=0;n<6;n++) tasks.add(pool.submit(()->service.restoreCancelledOrder(order)));
            for(var task:tasks) task.get();
        }
        assertThat(stock()).isEqualTo(5);
        assertThat(jdbc.sql("select count(*) from inventory_transactions where transaction_type='RETURN'").query(Long.class).single()).isEqualTo(1);
    }

    private int stock() { return jdbc.sql("select stock_quantity from product_variants where id=:id").param("id",VARIANT).query(Integer.class).single(); }

    @Test void legacyOrderUsesSalesItemSnapshotAndStillRestoresOnlyOnce() {
        UUID order=UUID.randomUUID();
        var items=List.of(new ReservationLine(VARIANT,2));
        service.restoreCancelledOrder(order,items);
        service.restoreCancelledOrder(order,items);
        assertThat(stock()).isEqualTo(7);
        assertThat(jdbc.sql("select count(*) from inventory_transactions where transaction_type='RETURN'").query(Long.class).single()).isEqualTo(1);
    }
}
