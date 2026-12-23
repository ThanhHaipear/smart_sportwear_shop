package com.dunghaiquyen.sales;

import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import com.dunghaiquyen.sales.catalog.CatalogClient;
import com.dunghaiquyen.sales.events.InventoryRestorationRelay;
import com.dunghaiquyen.sales.domain.SalesModels.OrderLineRequest;
import java.sql.ResultSet;
import java.sql.Timestamp;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;

class InventoryRestorationRelayTest {
    JdbcTemplate jdbc=mock(JdbcTemplate.class);
    CatalogClient catalog=mock(CatalogClient.class);
    UUID event=UUID.randomUUID(),order=UUID.randomUUID();
    List<OrderLineRequest> items=List.of(new OrderLineRequest(UUID.randomUUID(),2));
    InventoryRestorationRelay relay=new InventoryRestorationRelay(jdbc,catalog);

    @BeforeEach void event() throws Exception {
        ResultSet rs=mock(ResultSet.class);
        when(rs.getObject(1,UUID.class)).thenReturn(event);
        when(rs.getObject(2,UUID.class)).thenReturn(order);
        when(jdbc.query(anyString(),org.mockito.ArgumentMatchers.<RowMapper<Object>>any()))
                .thenAnswer(invocation -> List.of(invocation.<RowMapper<Object>>getArgument(1).mapRow(rs,0)));
        when(jdbc.query(contains("from order_items"),org.mockito.ArgumentMatchers.<RowMapper<OrderLineRequest>>any(),eq(order))).thenReturn(items);
    }
    @Test void marksCompletedOnlyAfterCatalogAcknowledgesRestoration() {
        relay.restore();
        var sequence=inOrder(catalog,jdbc);
        sequence.verify(catalog).restoreCancelledOrder(order,items);
        sequence.verify(jdbc).update(contains("status='PUBLISHED'"),eq(event));
    }
    @Test void connectionFailureRemainsRetryableRatherThanDroppingCompensation() {
        doThrow(new IllegalStateException("Catalog unavailable")).when(catalog).restoreCancelledOrder(order,items);
        relay.restore();
        verify(jdbc).update(contains("status='RETRY'"),eq(1),any(Timestamp.class),eq(event));
        verify(jdbc,never()).update(contains("status='PUBLISHED'"),eq(event));
    }
}
