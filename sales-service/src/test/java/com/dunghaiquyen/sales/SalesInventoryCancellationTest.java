package com.dunghaiquyen.sales;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;
import com.dunghaiquyen.sales.identity.IdentityClient;
import com.dunghaiquyen.sales.persistence.*;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;

class SalesInventoryCancellationTest {
    @Test void statusEndpointDelegatesCancellationToWorkflowInsteadOfBypassingCompensation() {
        var jdbc=mock(JdbcClient.class);
        var workflow=mock(SalesWorkflowRepository.class);
        var repo=new SalesAdminRepository(jdbc,mock(SalesQueryRepository.class),workflow,mock(IdentityClient.class));
        UUID order=UUID.randomUUID(),actor=UUID.randomUUID();
        var request=new SalesWorkflowRepository.CancelRequest("cancel",null,null,null,null);
        when(workflow.cancelOrderByStaff(order,actor,request)).thenReturn(Map.of("id",order));
        assertThat(repo.status(order,"CANCELLED","cancel",actor)).containsEntry("id",order);
        verify(workflow).cancelOrderByStaff(order,actor,request);
        verifyNoInteractions(jdbc);
    }
    @Test void shippedOrderCannotBeCancelledAndRestockedBeforePhysicalReturn() {
        var jdbc=mock(JdbcClient.class,RETURNS_DEEP_STUBS);
        UUID order=UUID.randomUUID(),owner=UUID.randomUUID();
        when(jdbc.sql("select * from orders where id=:id and user_ref=:user for update").param("id",order).param("user",owner).query().listOfRows())
                .thenReturn(List.of(Map.of("order_status","SHIPPING")));
        var repo=new SalesWorkflowRepository(jdbc);
        assertThatThrownBy(()->repo.cancelOrder(order,owner,null)).isInstanceOf(IllegalStateException.class);
    }
    @Test void cancelledOrderCannotBeReopenedAfterStockWasReturned() {
        var jdbc=mock(JdbcClient.class,RETURNS_DEEP_STUBS);
        UUID order=UUID.randomUUID();
        when(jdbc.sql("select order_status from orders where id=:id for update").param("id",order).query(String.class).single()).thenReturn("CANCELLED");
        var repo=new SalesAdminRepository(jdbc,mock(SalesQueryRepository.class),mock(SalesWorkflowRepository.class),mock(IdentityClient.class));
        assertThatThrownBy(()->repo.status(order,"CONFIRMED",null,UUID.randomUUID())).isInstanceOf(IllegalStateException.class);
    }
}
