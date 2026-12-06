package com.dunghaiquyen.catalog.persistence;

import com.dunghaiquyen.catalog.api.ConflictException;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.stream.Collectors;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class SalesPriorities {
    private static final ZoneId SHOP_ZONE = ZoneId.of("Asia/Ho_Chi_Minh");
    public enum Channel { PROMOTION, CHATBOT, RECOMMENDATION, VISUAL_SEARCH }
    public record Selection(@NotNull UUID productId, @NotEmpty Set<@NotNull Channel> channels) {}
    public record Update(@Positive int revision, @NotNull @Size(max=60) List<@NotNull @Valid Selection> selections) {}
    public record Selected(UUID productId, String name, Set<Channel> channels) {}
    public record Configuration(int revision, List<Selected> selections) {}
    public record Candidate(UUID productId, String name, long available, Instant oldestReceivedAt) {}
    public record Candidates(List<Candidate> items, boolean hasMore) {}
    private record Settings(int revision, List<Selection> selections) {}

    private final JdbcClient jdbc;
    private final ObjectMapper json;

    public SalesPriorities(JdbcClient jdbc, ObjectMapper json) {
        this.jdbc = jdbc;
        this.json = json;
    }

    public Configuration configuration() {
        Settings settings = settings();
        List<UUID> ids = settings.selections().stream().map(Selection::productId).toList();
        Map<UUID, String> names = productNames(ids);
        return new Configuration(settings.revision(), settings.selections().stream()
                .filter(selection -> names.containsKey(selection.productId()))
                .map(selection -> new Selected(selection.productId(), names.get(selection.productId()), selection.channels())).toList());
    }

    public Set<UUID> productIdsForChannel(Channel channel) {
        return settings().selections().stream()
                .filter(selection -> selection.channels().contains(channel))
                .map(Selection::productId)
                .collect(Collectors.toUnmodifiableSet());
    }

    @Transactional
    public Configuration update(Update input) {
        List<UUID> ids = input.selections().stream().map(Selection::productId).toList();
        if (productNames(ids).size() != ids.size()) {
            throw new ConflictException("Kiểm tra lại danh sách sản phẩm ưu tiên. Mỗi sản phẩm chỉ được chọn một lần.");
        }
        int changed = jdbc.sql("""
                update sales_priority_settings set revision=revision+1,selections=cast(:settings as jsonb)
                where singleton and revision=:revision
                """).param("settings", encode(input.selections())).param("revision", input.revision()).update();
        if (changed != 1) throw new ConflictException("Cấu hình đã thay đổi. Hãy tải lại trước khi lưu.");
        return configuration();
    }

    public Candidates candidates(String keyword, int page, LocalDate from, LocalDate through) {
        if (from != null && through != null && through.isBefore(from)) {
            throw new ConflictException("Ngày kết thúc phải từ ngày bắt đầu trở đi.");
        }
        Timestamp start = from == null ? null : Timestamp.from(from.atStartOfDay(SHOP_ZONE).toInstant());
        Timestamp end = through == null ? null : Timestamp.from(through.plusDays(1).atStartOfDay(SHOP_ZONE).toInstant());
        int pageSize = 24;
        int offset = (Math.clamp(page, 1, 10_000) - 1) * pageSize;
        String match = "%" + (keyword == null ? "" : keyword.strip().toLowerCase(Locale.ROOT)) + "%";
        List<Candidate> items = jdbc.sql("""
                select p.id,p.name,s.available,b.oldest
                  from products p
                  cross join lateral (
                    select coalesce(sum(v.stock_quantity-v.reserved_quantity),0) available
                      from product_variants v where v.product_id=p.id and v.status='ACTIVE'
                  ) s
                  cross join lateral (
                    select min(b.received_at) oldest
                      from product_variants v join inventory_batches b on b.variant_id=v.id
                     where v.product_id=p.id and v.status='ACTIVE' and v.stock_quantity>v.reserved_quantity
                       and b.remaining_quantity>0
                       and (cast(:start as timestamptz) is null or b.received_at>=:start)
                       and (cast(:end as timestamptz) is null or b.received_at<:end)
                  ) b
                 where p.status='ACTIVE' and s.available>0 and
                    (lower(p.name) like :match or exists(select 1 from product_variants v
                        where v.product_id=p.id and lower(v.sku) like :match))
                   and (not :dateFiltered or b.oldest is not null)
                 order by b.oldest nulls last,p.name,p.id limit :limit offset :offset
                """).param("match", match).param("start", start).param("end", end)
                .param("dateFiltered", from != null || through != null)
                .param("limit", pageSize+1).param("offset", offset).query((rs, row) -> {
                    var oldest = rs.getTimestamp("oldest");
                    return new Candidate(rs.getObject("id", UUID.class), rs.getString("name"), rs.getLong("available"),
                            oldest == null ? null : oldest.toInstant());
                }).list();
        return new Candidates(items.stream().limit(pageSize).toList(), items.size() > pageSize);
    }

    private Map<UUID, String> productNames(List<UUID> ids) {
        if (ids.isEmpty()) return Map.of();
        return jdbc.sql("select id,name from products where id in (:ids)").param("ids", ids)
                .query((rs, row) -> Map.entry(rs.getObject(1, UUID.class), rs.getString(2))).list().stream()
                .collect(Collectors.toMap(Map.Entry::getKey, Map.Entry::getValue));
    }

    private Settings settings() {
        return jdbc.sql("select revision,selections from sales_priority_settings where singleton")
                .query((rs, row) -> new Settings(rs.getInt(1), decode(rs.getString(2)))).single();
    }

    private String encode(List<Selection> selections) {
        try {
            return json.writeValueAsString(selections);
        } catch (JsonProcessingException error) {
            throw new IllegalStateException("Cannot encode sales priorities", error);
        }
    }

    private List<Selection> decode(String selections) {
        try {
            return json.readValue(selections, new TypeReference<>() {});
        } catch (JsonProcessingException error) {
            throw new IllegalStateException("Cannot decode sales priorities", error);
        }
    }
}
