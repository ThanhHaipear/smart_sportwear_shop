package com.dunghaiquyen.sales.persistence;

import com.dunghaiquyen.sales.identity.IdentityClient;
import com.dunghaiquyen.sales.catalog.CatalogClient;
import com.dunghaiquyen.sales.domain.SalesModels.VariantSnapshot;
import java.math.BigDecimal;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class SalesAdminRepository {
    private static final String WAREHOUSE_SCOPE = " and (o.order_status in ('CONFIRMED','PACKING','SHIPPING','DELIVERED') or (o.order_status='CANCELLED' and o.warehouse_handed_over_at is not null))";
    private final JdbcClient jdbc; private final SalesQueryRepository queries; private final SalesWorkflowRepository workflows; private final IdentityClient identity;
    private final OrderWarehouse warehouse;
    private final CatalogClient catalog;
    public SalesAdminRepository(JdbcClient jdbc,SalesQueryRepository queries,SalesWorkflowRepository workflows,IdentityClient identity,OrderWarehouse warehouse,CatalogClient catalog){this.jdbc=jdbc;this.queries=queries;this.workflows=workflows;this.identity=identity;this.warehouse=warehouse;this.catalog=catalog;}
    public long orderCount(String keyword,String status,UUID customerId,LocalDate dateFrom,LocalDate dateTo,UUID productId){
        return orderCount(keyword, status, customerId, dateFrom, dateTo, productId, false);
    }
    public long orderCount(String keyword, String status, UUID customerId, LocalDate dateFrom, LocalDate dateTo, UUID productId, boolean warehouseOnly) {
        String scope = warehouseOnly ? WAREHOUSE_SCOPE : "";
        return bindOrderFilters(jdbc.sql("select count(*) from orders o where "+orderFilters(keyword,status,customerId,dateFrom,dateTo,productId)+scope),keyword,status,customerId,dateFrom,dateTo,productId).query(Long.class).single();
    }
    public List<Map<String,Object>> orders(int limit,int offset,String keyword,String status,UUID customerId,LocalDate dateFrom,LocalDate dateTo,UUID productId){
        return orders(limit, offset, keyword, status, customerId, dateFrom, dateTo, productId, false);
    }
    public List<Map<String,Object>> orders(int limit, int offset, String keyword, String status, UUID customerId, LocalDate dateFrom, LocalDate dateTo, UUID productId, boolean warehouseOnly) {
        String scope = warehouseOnly ? WAREHOUSE_SCOPE : "";
        JdbcClient.StatementSpec statement=bindOrderFilters(jdbc.sql("select o.id from orders o where "+orderFilters(keyword,status,customerId,dateFrom,dateTo,productId)+scope+" order by o.placed_at desc,o.id limit :limit offset :offset"),keyword,status,customerId,dateFrom,dateTo,productId)
                .param("limit",limit).param("offset",offset);
        return statement.query(UUID.class).list().stream().map(id -> order(id, warehouseOnly)).toList();
    }

    public record SalesOrderPage(List<Map<String,Object>> items, long total, Map<String,Long> statusCounts) {}

    public SalesOrderPage warehouseOrders(int limit, int offset, String keyword, String status, LocalDate dateFrom, LocalDate dateTo, UUID productId) {
        String filters = orderFilters(keyword, null, null, dateFrom, dateTo, productId) + WAREHOUSE_SCOPE;
        var countsQuery = bindOrderFilters(jdbc.sql("select o.order_status, count(*) total from orders o where " + filters + " group by o.order_status"),
                keyword, null, null, dateFrom, dateTo, productId);
        Map<String,Long> counts = countsQuery.query((rs, row) -> Map.entry(rs.getString("order_status"), rs.getLong("total")))
                .list().stream().collect(Collectors.toMap(Map.Entry::getKey, Map.Entry::getValue));
        boolean workQueue = "WORK_QUEUE".equals(status);
        String singleStatus = workQueue ? null : status;
        long total = workQueue ? counts.getOrDefault("CONFIRMED", 0L) + counts.getOrDefault("PACKING", 0L)
                : singleStatus == null || singleStatus.isBlank() ? counts.values().stream().mapToLong(Long::longValue).sum()
                : counts.getOrDefault(singleStatus, 0L);
        if (total == 0) return new SalesOrderPage(List.of(), total, counts);

        String statusFilter = workQueue ? " and o.order_status in ('CONFIRMED','PACKING')"
                : singleStatus == null || singleStatus.isBlank() ? "" : " and o.order_status=:status";
        String sort = workQueue ? " order by case when o.order_status='PACKING' then 0 else 1 end, o.placed_at, o.id"
                : " order by o.placed_at desc,o.id";
        var pageQuery = bindOrderFilters(jdbc.sql("select o.id from orders o where " + filters + statusFilter + sort + " limit :limit offset :offset"),
                keyword, singleStatus, null, dateFrom, dateTo, productId);
        List<Map<String,Object>> items = pageQuery.param("limit", limit).param("offset", offset)
                .query(UUID.class).list().stream().map(id -> order(id, true)).toList();
        return new SalesOrderPage(items, total, counts);
    }

    public SalesOrderPage salesOrders(int limit, int offset, String keyword, String status, UUID customerId,
                                      LocalDate dateFrom, LocalDate dateTo, UUID productId) {
        String term = keyword == null ? "" : keyword.trim();
        List<UUID> customerMatches = term.isEmpty() ? List.of() : identity.matchingCustomerIds(term);
        String filters = orderFilters(null, null, customerId, dateFrom, dateTo, productId);
        if (!term.isEmpty()) {
            filters += """
                     and (lower(o.order_code) like lower(:search) escape '!'
                       or lower(coalesce(o.address_snapshot_json->>'receiverName','')) like lower(:search) escape '!'
                       or coalesce(o.address_snapshot_json->>'phone','') like :search escape '!'
                       or (:phoneSearch<>'' and regexp_replace(coalesce(o.address_snapshot_json->>'phone',''), '[^0-9]', '', 'g') like :phoneSearch)
                       or o.user_ref = any(cast(:matchedCustomerIds as uuid[])))
                    """;
        }
        var countsQuery = bindOrderFilters(jdbc.sql("select o.order_status, count(*) total from orders o where " + filters + " group by o.order_status"),
                null, null, customerId, dateFrom, dateTo, productId);
        Map<String,Long> counts = bindSalesKeyword(countsQuery, term, customerMatches)
                .query((rs, row) -> Map.entry(rs.getString("order_status"), rs.getLong("total")))
                .list().stream().collect(Collectors.toMap(Map.Entry::getKey, Map.Entry::getValue));
        boolean filteredStatus = status != null && !status.isBlank();
        long total = filteredStatus ? counts.getOrDefault(status, 0L) : counts.values().stream().mapToLong(Long::longValue).sum();
        if (total == 0) return new SalesOrderPage(List.of(), total, counts);

        String statusFilter = filteredStatus ? " and o.order_status=:status" : "";
        var pageQuery = bindOrderFilters(jdbc.sql("select o.id from orders o where " + filters + statusFilter
                        + " order by o.placed_at desc,o.id limit :limit offset :offset"),
                null, status, customerId, dateFrom, dateTo, productId);
        List<Map<String,Object>> items = bindSalesKeyword(pageQuery, term, customerMatches)
                .param("limit", limit).param("offset", offset).query(UUID.class).list().stream().map(this::order).toList();
        return new SalesOrderPage(items, total, counts);
    }

    private JdbcClient.StatementSpec bindSalesKeyword(JdbcClient.StatementSpec statement, String keyword, List<UUID> customerMatches) {
        if (keyword.isEmpty()) return statement;
        String pattern = "%" + keyword.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%";
        String digits = keyword.matches("[+0-9(). -]+") ? keyword.replaceAll("[^0-9]", "") : "";
        String ids = customerMatches.stream().map(UUID::toString).collect(Collectors.joining(",", "{", "}"));
        return statement.param("search", pattern).param("phoneSearch", digits.isEmpty() ? "" : "%" + digits + "%")
                .param("matchedCustomerIds", ids);
    }
    public Map<String,Object> order(UUID id){
        return order(id, false);
    }
    public Map<String,Object> order(UUID id, boolean warehouseOnly) {
        Map<String,Object> result=new LinkedHashMap<>(queries.order(new UUID(0,0),id,true).orElseThrow(()->new IllegalArgumentException("Order not found")));
        @SuppressWarnings("unchecked") Map<String,Object> address=result.get("shippingAddress") instanceof Map<?,?> value?(Map<String,Object>)value:Map.of();
        if (warehouseOnly) {
            Object status = result.get("orderStatus");
            boolean assigned = List.of("CONFIRMED","PACKING","SHIPPING","DELIVERED").contains(status)
                    || ("CANCELLED".equals(status) && result.get("warehouseHandedOverAt") != null);
            if (!assigned) throw new org.springframework.web.server.ResponseStatusException(org.springframework.http.HttpStatus.NOT_FOUND);
            result.put("customerName", first(address.get("receiverName"), null, ""));
            result.put("customerPhone", address.get("phone"));
            return result;
        }
        UUID customerId=(UUID)result.get("customerId"); Map<String,Object> profile=user(customerId);
        result.put("customerName",first(profile.get("fullName"),address.get("receiverName"),customerId));
        result.put("customerEmail", profile.get("email"));
        result.put("customerPhone",first(profile.get("phone"),address.get("phone"),null));
        return result;
    }

    @SuppressWarnings("unchecked")
    public Map<String,Object> orderDetail(UUID id, boolean warehouseOnly) {
        Map<String,Object> detail = order(id, warehouseOnly);
        List<Map<String,Object>> items = (List<Map<String,Object>>) detail.get("items");
        List<UUID> missingImages = items.stream().filter(item -> item.get("thumbnail") == null || String.valueOf(item.get("thumbnail")).isBlank())
                .map(item -> (UUID)item.get("variantId")).filter(java.util.Objects::nonNull).distinct().toList();
        for (int start = 0; start < missingImages.size(); start += 500) {
            try {
                Map<UUID,VariantSnapshot> snapshots = catalog.snapshots(missingImages.subList(start, Math.min(start + 500, missingImages.size())));
                for (Map<String,Object> item : items) {
                    VariantSnapshot snapshot = snapshots.get(item.get("variantId"));
                    if (snapshot != null && (item.get("thumbnail") == null || String.valueOf(item.get("thumbnail")).isBlank())) {
                        item.put("thumbnail", snapshot.thumbnail());
                    }
                }
            } catch (RuntimeException unavailable) {
                // Image lookup is optional; the historical order remains readable when Catalog is unavailable.
            }
        }
        return detail;
    }
    public Map<String,Object> status(UUID id,String status,String reason,UUID actor,boolean handoverConfirmed){
        warehouse.updateStatus(id,status,reason,actor,handoverConfirmed);
        return order(id);
    }
    public Map<String,Object> status(UUID id, String status, String reason, UUID actor, boolean handoverConfirmed, String role) {
        warehouse.updateStatus(id, status, reason, actor, handoverConfirmed, role);
        return order(id, "WAREHOUSE_STAFF".equals(role));
    }
    public Map<String,Object> overview(){return jdbc.sql("""
            select count(*) orders,
                   count(*) filter(where order_status not in ('DELIVERED','CANCELLED')) active_orders,
                   coalesce((select sum(p.amount) from payments p join orders paid_order on paid_order.id=p.order_id
                              where p.paid_at is not null and p.status in ('PAID','PARTIALLY_REFUNDED','REFUNDED')
                                and paid_order.data_source='REAL'),0) gross_revenue,
                   coalesce((select sum(r.amount) from refunds r join orders refunded_order on refunded_order.id=r.order_id
                              where r.status='COMPLETED' and r.refunded_at is not null
                                and refunded_order.data_source='REAL'),0) completed_refunds,
                   count(distinct user_ref) customers
              from orders where data_source='REAL'
            """).query((rs,row)->{
                BigDecimal gross=rs.getBigDecimal("gross_revenue");
                BigDecimal realized=gross.subtract(rs.getBigDecimal("completed_refunds"));
                long orders=rs.getLong("orders"),activeOrders=rs.getLong("active_orders");
                return map("orders",orders,"activeOrders",activeOrders,"revenue",gross,"customers",rs.getLong("customers"),
                        "grossRevenue",gross,"realizedRevenue",realized,"totalOrders",orders,"pendingOrders",activeOrders,"lowStockCount",0);
            }).single();}
    public Map<String,Object> orderReport(){return map("items",jdbc.sql("select order_status status,count(*) count from orders group by order_status order by order_status").query().listOfRows());}
    public Map<String,Object> revenueReport(String granularity,LocalDate dateFrom,LocalDate dateTo){
        if(dateFrom!=null&&dateTo!=null&&dateFrom.isAfter(dateTo))throw new IllegalArgumentException("dateFrom must not be after dateTo");
        String unit=switch(granularity){case "DAY"->"day";case "MONTH"->"month";case "YEAR"->"year";default->throw new IllegalArgumentException("Unsupported revenue granularity: "+granularity);};
        String labelFormat=switch(granularity){case "DAY"->"DD/MM/YYYY";case "MONTH"->"MM/YYYY";default->"YYYY";};
        StringBuilder sql=new StringBuilder("""
                select to_char(date_trunc('%s',p.paid_at at time zone 'Asia/Ho_Chi_Minh'),'YYYY-MM-DD') date,
                       to_char(date_trunc('%s',p.paid_at at time zone 'Asia/Ho_Chi_Minh'),'%s') label,
                       coalesce(sum(p.amount),0) revenue,count(distinct p.order_id) orders,
                       to_char(min((p.paid_at at time zone 'Asia/Ho_Chi_Minh')::date),'YYYY-MM-DD') period_from,
                       to_char(max((p.paid_at at time zone 'Asia/Ho_Chi_Minh')::date),'YYYY-MM-DD') period_to
                  from payments p join orders o on o.id=p.order_id
                 where p.paid_at is not null and p.status in ('PAID','PARTIALLY_REFUNDED','REFUNDED')
                   and o.data_source='REAL'
                """.formatted(unit,unit,labelFormat));
        if(dateFrom!=null)sql.append(" and (p.paid_at at time zone 'Asia/Ho_Chi_Minh')::date>=:dateFrom");
        if(dateTo!=null)sql.append(" and (p.paid_at at time zone 'Asia/Ho_Chi_Minh')::date<=:dateTo");
        sql.append(" group by date_trunc('").append(unit).append("',p.paid_at at time zone 'Asia/Ho_Chi_Minh') order by 1");
        JdbcClient.StatementSpec statement=jdbc.sql(sql.toString());
        if(dateFrom!=null)statement=statement.param("dateFrom",dateFrom);
        if(dateTo!=null)statement=statement.param("dateTo",dateTo);
        List<Map<String,Object>> points=statement.query().listOfRows();
        String first=dateFrom==null?(points.isEmpty()?"":String.valueOf(points.getFirst().get("period_from"))):dateFrom.toString();
        String last=dateTo==null?(points.isEmpty()?"":String.valueOf(points.getLast().get("period_to"))):dateTo.toString();
        points.forEach(point->{point.remove("period_from");point.remove("period_to");});
        return map("granularity",granularity,"dateFrom",first,"dateTo",last,"points",points);
    }
    public Map<String,Object> productReport(int page,int limit,LocalDate dateFrom,LocalDate dateTo){
        String dateSql=reportDateFilters("o.delivered_at",dateFrom,dateTo);
        long total=bindDates(jdbc.sql("select count(distinct i.product_ref) from order_items i join orders o on o.id=i.order_id where o.order_status='DELIVERED' and o.data_source='REAL'"+dateSql),dateFrom,dateTo).query(Long.class).single();
        JdbcClient.StatementSpec statement=bindDates(jdbc.sql("""
            select i.product_ref product_id,max(i.product_name_snapshot) product_name,sum(i.quantity) total_quantity_sold,
                   sum(i.net_line_amount) total_revenue
              from order_items i join orders o on o.id=i.order_id
             where o.order_status='DELIVERED' and o.data_source='REAL'
            """+dateSql+" group by i.product_ref order by total_quantity_sold desc limit :limit offset :offset"),dateFrom,dateTo)
                .param("limit",limit).param("offset",(page-1)*limit);
        List<Map<String,Object>> items=statement.query((rs,row)->map("productId",uuid(rs,"product_id"),"productName",rs.getString("product_name"),"totalQuantitySold",rs.getLong("total_quantity_sold"),"totalRevenue",rs.getBigDecimal("total_revenue"))).list();
        return map("dateFrom",dateFrom==null?null:dateFrom.toString(),"dateTo",dateTo==null?null:dateTo.toString(),"bestSelling",items,"meta",meta(page,limit,total));
    }
    public Map<String,Object> customerReport(int page,int limit,LocalDate dateFrom,LocalDate dateTo){
        String dateSql=reportDateFilters("o.placed_at",dateFrom,dateTo);
        String base=" from orders o where o.order_status<>'CANCELLED' and o.data_source='REAL'"+dateSql;
        long total=bindDates(jdbc.sql("select count(distinct o.user_ref)"+base),dateFrom,dateTo).query(Long.class).single();
        JdbcClient.StatementSpec statement=bindDates(jdbc.sql("select o.user_ref customer_id,count(*) total_orders,sum(o.total_amount) total_revenue"+base+" group by o.user_ref order by total_revenue desc limit :limit offset :offset"),dateFrom,dateTo)
                .param("limit",limit).param("offset",(page-1)*limit);
        List<Map<String,Object>> customers=statement.query((rs,row)->{
            UUID id=uuid(rs,"customer_id");Map<String,Object> profile=user(id);
            return map("customerId",id,"customerName",first(profile.get("fullName"),null,id),"email",first(profile.get("email"),null,""),"totalOrders",rs.getLong("total_orders"),"totalRevenue",rs.getBigDecimal("total_revenue"));
        }).list();
        return map("dateFrom",dateFrom==null?null:dateFrom.toString(),"dateTo",dateTo==null?null:dateTo.toString(),"customers",customers,"meta",meta(page,limit,total));
    }
    public Map<String,Object> inventoryReport(){return map("message","Inventory report is owned by catalog-service","items",List.of());}
    public long returnCount(String status){JdbcClient.StatementSpec statement=jdbc.sql("select count(*) from returns where (:all=true or status=:status)").param("all",status==null).param("status",status==null?"":status);return statement.query(Long.class).single();}
    public List<Map<String,Object>> returns(int limit,int offset,String status){return jdbc.sql("select id from returns where (:all=true or status=:status) order by requested_at desc,id limit :limit offset :offset")
            .param("all",status==null).param("status",status==null?"":status).param("limit",limit).param("offset",offset).query(UUID.class).list().stream().map(id->workflows.returnDetail(id,null,true)).toList();}
    public Map<String,Object> returnDetail(UUID id){return workflows.returnDetail(id,null,true);}
    @Transactional public Map<String,Object> returnStatus(UUID id,String status,UUID actor){jdbc.sql("update returns set status=:status,handled_by_ref=:actor,updated_at=current_timestamp where id=:id").param("status",status).param("actor",actor).param("id",id).update();return returnDetail(id);}
    public List<Map<String,Object>> refunds(UUID orderId){return jdbc.sql("select * from refunds where order_id=:id order by created_at desc").param("id",orderId).query().listOfRows()
            .stream().map(SalesWorkflowRepository::refundView).toList();}
    public void includeRefunds(List<Map<String,Object>> orders) {
        if (orders.isEmpty()) return;
        List<UUID> orderIds = orders.stream().map(order -> (UUID) order.get("id")).toList();
        var refundRows = jdbc.sql("select * from refunds where order_id in (:ids) order by created_at desc")
                .param("ids", orderIds).query().listOfRows();
        Map<UUID,List<Map<String,Object>>> byOrder = new LinkedHashMap<>();
        for (var row : refundRows) {
            byOrder.computeIfAbsent((UUID) row.get("order_id"), id -> new ArrayList<>())
                    .add(SalesWorkflowRepository.refundView(row));
        }
        orders.forEach(order -> order.put("refunds", byOrder.getOrDefault((UUID) order.get("id"), List.of())));
    }
    public List<Map<String,Object>> settings(){return jdbc.sql("select setting_key key,setting_value value,value_type type,description,is_public from site_settings order by setting_key").query().listOfRows();}
    @Transactional public Map<String,Object> setting(String key,Object value,String type,String description,boolean isPublic,UUID actor){
        jdbc.sql("""
                insert into site_settings(id,setting_key,setting_value,value_type,description,is_public,updated_by_ref)
                values(:id,:key,:value,:type,:description,:public,:actor) on conflict(setting_key) do update set setting_value=excluded.setting_value,
                value_type=excluded.value_type,description=excluded.description,is_public=excluded.is_public,updated_by_ref=excluded.updated_by_ref,updated_at=current_timestamp
                """)
                .param("id",UUID.randomUUID()).param("key",key).param("value",String.valueOf(value)).param("type",type==null?"STRING":type)
                .param("description",description).param("public",isPublic).param("actor",actor).update();return jdbc.sql("select setting_key key,setting_value value,value_type type,description,is_public from site_settings where setting_key=:key").param("key",key).query().singleRow();}
    public long auditCount(){return jdbc.sql("select count(*) from audit_logs").query(Long.class).single();}
    public List<Map<String,Object>> audits(int limit,int offset){return jdbc.sql("select * from audit_logs order by created_at desc,id limit :limit offset :offset").param("limit",limit).param("offset",offset).query().listOfRows();}
    private String orderFilters(String keyword,String status,UUID customerId,LocalDate dateFrom,LocalDate dateTo,UUID productId){
        StringBuilder sql=new StringBuilder("o.data_source='REAL'");
        if(keyword!=null&&!keyword.isBlank())sql.append(" and lower(o.order_code) like lower(:keyword)");
        if(status!=null&&!status.isBlank())sql.append(" and o.order_status=:status");
        if(customerId!=null)sql.append(" and o.user_ref=:customerId");
        if(dateFrom!=null)sql.append(" and (o.placed_at at time zone 'Asia/Ho_Chi_Minh')::date>=:dateFrom");
        if(dateTo!=null)sql.append(" and (o.placed_at at time zone 'Asia/Ho_Chi_Minh')::date<=:dateTo");
        if(productId!=null)sql.append(" and exists(select 1 from order_items i where i.order_id=o.id and i.product_ref=:productId)");
        return sql.toString();
    }
    private JdbcClient.StatementSpec bindOrderFilters(JdbcClient.StatementSpec statement,String keyword,String status,UUID customerId,LocalDate dateFrom,LocalDate dateTo,UUID productId){
        if(keyword!=null&&!keyword.isBlank())statement=statement.param("keyword","%"+keyword.trim()+"%");
        if(status!=null&&!status.isBlank())statement=statement.param("status",status);
        if(customerId!=null)statement=statement.param("customerId",customerId);
        if(productId!=null)statement=statement.param("productId",productId);
        return bindDates(statement,dateFrom,dateTo);
    }
    private String reportDateFilters(String column,LocalDate dateFrom,LocalDate dateTo){return (dateFrom==null?"":" and ("+column+" at time zone 'Asia/Ho_Chi_Minh')::date>=:dateFrom")+(dateTo==null?"":" and ("+column+" at time zone 'Asia/Ho_Chi_Minh')::date<=:dateTo");}
    private JdbcClient.StatementSpec bindDates(JdbcClient.StatementSpec statement,LocalDate dateFrom,LocalDate dateTo){if(dateFrom!=null)statement=statement.param("dateFrom",dateFrom);if(dateTo!=null)statement=statement.param("dateTo",dateTo);return statement;}
    private Map<String,Object> user(UUID id){if(id==null)return Map.of();try{Map<String,Object> value=identity.user(id);return value==null?Map.of():value;}catch(RuntimeException ignored){return Map.of();}}
    private Object first(Object primary,Object secondary,Object fallback){if(primary!=null&&!String.valueOf(primary).isBlank())return primary;if(secondary!=null&&!String.valueOf(secondary).isBlank())return secondary;return fallback;}
    private Map<String,Object> meta(int page,int limit,long total){return map("page",page,"limit",limit,"total",total,"totalPages",total==0?0:(total+limit-1)/limit);}
    private static UUID uuid(ResultSet rs,String column)throws SQLException{return rs.getObject(column,UUID.class);}
    private static Map<String,Object> map(Object... values){Map<String,Object> result=new LinkedHashMap<>();for(int i=0;i<values.length;i+=2)result.put(String.valueOf(values[i]),values[i+1]);return result;}
}
