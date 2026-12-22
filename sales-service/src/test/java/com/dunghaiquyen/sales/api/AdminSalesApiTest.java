package com.dunghaiquyen.sales.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.dunghaiquyen.sales.persistence.SalesAdminRepository;
import com.dunghaiquyen.sales.persistence.SalesQueryRepository;
import com.dunghaiquyen.sales.persistence.SalesWorkflowRepository;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;

class AdminSalesApiTest {
    @Test
    void salesStaffGetsStatusCountsAcrossMatchingPages() {
        SalesAdminRepository repository = mock(SalesAdminRepository.class);
        Map<String,Long> counts = Map.of("PENDING_CONFIRMATION", 23L, "SHIPPING", 4L);
        when(repository.salesOrders(20, 20, "0901234", "PENDING_CONFIRMATION", null, null, null, null))
                .thenReturn(new SalesAdminRepository.SalesOrderPage(List.of(), 23, counts));

        var result = new AdminSalesApi(repository).orders(2, 20, "0901234", "PENDING_CONFIRMATION", null, null, null, null, "SALES_STAFF");

        assertThat(result.meta()).isEqualTo(Map.of("page", 2, "limit", 20, "total", 23L, "totalPages", 2L, "statusCounts", counts));
        verify(repository, never()).includeRefunds(anyList());
    }

    @Test
    void warehouseStaffGetsWorkQueueCountsAndGlobalPrintableCount() {
        SalesAdminRepository repository = mock(SalesAdminRepository.class);
        Map<String,Long> counts = Map.of("CONFIRMED", 2L, "PACKING", 3L, "SHIPPING", 4L, "CANCELLED", 1L);
        when(repository.warehouseOrders(20, 0, "DHQ", "WORK_QUEUE", null, null, null))
                .thenReturn(new SalesAdminRepository.SalesOrderPage(List.of(), 5, counts));
        when(repository.orderCount(null, "CONFIRMED", null, null, null, null, true)).thenReturn(8L);

        var result = new AdminSalesApi(repository).orders(1, 20, "DHQ", "WORK_QUEUE", null, null, null, null, "WAREHOUSE_STAFF");

        assertThat(result.meta()).isEqualTo(Map.of("page", 1, "limit", 20, "total", 5L, "totalPages", 1L,
                "statusCounts", counts, "printableCount", 8L));
        verify(repository, never()).includeRefunds(anyList());
    }

    @Test
    void warehouseBatchSkipsOrdersThatAreNoLongerPrintable() {
        SalesAdminRepository repository = mock(SalesAdminRepository.class);
        UUID confirmed = UUID.randomUUID();
        UUID cancelled = UUID.randomUUID();
        UUID unavailable = UUID.randomUUID();
        Map<String,Object> active = Map.of("id", confirmed, "orderStatus", "CONFIRMED");
        when(repository.order(confirmed, true)).thenReturn(active);
        when(repository.order(cancelled, true)).thenReturn(Map.of("orderStatus", "CANCELLED"));
        when(repository.order(unavailable, true)).thenThrow(new ResponseStatusException(HttpStatus.NOT_FOUND));

        var result = new AdminSalesApi(repository).packingSlips(
                new AdminSalesApi.OrderIds(List.of(confirmed, cancelled, unavailable, confirmed)), "WAREHOUSE_STAFF");

        assertThat(result.data()).containsExactly(active);
    }

    @Test
    void staffCancellationReturnsTheAdminOrderShape() {
        var workflows = mock(SalesWorkflowRepository.class);
        var orders = mock(SalesAdminRepository.class);
        var orderId = UUID.randomUUID();
        var actor = UUID.randomUUID();
        var request = new SalesWorkflowRepository.CancelRequest("Customer request", null, null, null, null);
        when(workflows.cancelOrderByStaff(orderId, actor, request, "SALES_STAFF"))
                .thenReturn(Map.of("order_status", "CANCELLED"));
        Map<String, Object> detail = Map.of("id", orderId, "orderStatus", "CANCELLED", "items", List.of());
        when(orders.order(orderId)).thenReturn(detail);

        assertThat(new SalesWorkflowApi(workflows, orders, mock(SalesQueryRepository.class)).adminCancel(actor, "SALES_STAFF", orderId, request).data())
                .isEqualTo(detail);
        verify(workflows).cancelOrderByStaff(orderId, actor, request, "SALES_STAFF");
    }

    @Test
    void forwardsRevenueGranularityAndDateRange() {
        SalesAdminRepository repository = mock(SalesAdminRepository.class);
        LocalDate from = LocalDate.of(2026, 1, 1);
        LocalDate to = LocalDate.of(2026, 11, 14);
        Map<String, Object> report = Map.of("granularity", "YEAR", "points", java.util.List.of());
        when(repository.revenueReport("YEAR", from, to)).thenReturn(report);

        AdminSalesApi api = new AdminSalesApi(repository);

        assertThat(api.revenue(AdminSalesApi.RevenueGranularity.YEAR, from, to).data()).isSameAs(report);
        verify(repository).revenueReport("YEAR", from, to);
    }

    @Test
    void forwardsReportPaginationAndFilters() {
        SalesAdminRepository repository = mock(SalesAdminRepository.class);
        LocalDate from = LocalDate.of(2026, 11, 1);
        LocalDate to = LocalDate.of(2026, 11, 14);
        when(repository.customerReport(2, 5, from, to)).thenReturn(Map.of("customers", List.of()));
        when(repository.productReport(3, 4, from, to)).thenReturn(Map.of("bestSelling", List.of()));
        AdminSalesApi api = new AdminSalesApi(repository);

        Map<String, Object> overview=Map.of("totalOrders", 1);
        when(repository.overview(from,to)).thenReturn(overview);
        assertThat(api.overview(from,to).data()).isSameAs(overview);
        api.customers(2, 5, from, to);
        api.products(3, 4, from, to);

        verify(repository).customerReport(2, 5, from, to);
        verify(repository).productReport(3, 4, from, to);
        verify(repository).overview(from,to);
    }

    @Test
    void forwardsOrderAndReturnFilters() {
        SalesAdminRepository repository = mock(SalesAdminRepository.class);
        UUID customerId = UUID.randomUUID();
        UUID productId = UUID.randomUUID();
        when(repository.orderCount("DHQ", "DELIVERED", customerId, null, null, productId)).thenReturn(0L);
        when(repository.orders(20, 0, "DHQ", "DELIVERED", customerId, null, null, productId)).thenReturn(List.of());
        when(repository.returnCount("RECEIVED")).thenReturn(0L);
        when(repository.returns(10, 0, "RECEIVED")).thenReturn(List.of());
        AdminSalesApi api = new AdminSalesApi(repository);

        api.orders(1, 20, "DHQ", "DELIVERED", customerId, null, null, productId, "ADMIN");
        api.returns(1, 10, "RECEIVED");

        verify(repository).orderCount("DHQ", "DELIVERED", customerId, null, null, productId);
        verify(repository).orders(20, 0, "DHQ", "DELIVERED", customerId, null, null, productId);
        verify(repository).includeRefunds(List.of());
        verify(repository).returnCount("RECEIVED");
        verify(repository).returns(10, 0, "RECEIVED");
    }
}
