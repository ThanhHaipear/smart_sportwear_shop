package com.dunghaiquyen.catalog.persistence;

import com.dunghaiquyen.catalog.api.ConflictException;
import com.dunghaiquyen.catalog.api.NotFoundException;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.Objects;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class InventoryUnits {
    public enum Unit { BASE, TUBE, CASE }

    public record Packaging(String baseUnit, int unitsPerTube, int tubesPerCase) {
        int factor(Unit unit) {
            return switch (unit) {
                case BASE -> 1;
                case TUBE -> unitsPerTube;
                case CASE -> unitsPerTube * tubesPerCase;
            };
        }
    }

    public record Settings(Packaging packaging, int stockQuantity, int reservedQuantity) {}
    public record Update(@NotBlank @Size(max = 24) String baseUnit, @Positive int unitsPerTube,
                         @Positive int tubesPerCase, boolean confirmBaseQuantity, Packaging expected) {}

    private final JdbcClient jdbc;

    public InventoryUnits(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    public Settings get(UUID variantId) {
        return read(variantId, false);
    }

    @Transactional
    public Settings update(UUID variantId, Update input) {
        Settings existing = read(variantId, true);
        Packaging updated = new Packaging(input.baseUnit().strip(), input.unitsPerTube(), input.tubesPerCase());
        if ((long) updated.unitsPerTube() * updated.tubesPerCase() > Integer.MAX_VALUE) {
            throw new ConflictException("Số lượng quy đổi của một thùng vượt giới hạn.");
        }
        if (updated.equals(existing.packaging())) return existing;
        if (!Objects.equals(existing.packaging(), input.expected())) {
            throw new ConflictException("Quy cách đã thay đổi. Hãy tải lại SKU.");
        }
        if (existing.packaging() == null && !input.confirmBaseQuantity()) {
            throw new ConflictException("Hãy xác nhận số lượng đã ghi của SKU được tính theo đơn vị cơ sở.");
        }
        if (existing.packaging() != null && !updated.baseUnit().equals(existing.packaging().baseUnit())) {
            throw new ConflictException("Đơn vị cơ sở đã được dùng để ghi sổ cho SKU này.");
        }
        jdbc.sql("""
                update product_variants set stock_base_unit=:base, stock_units_per_tube=:units,
                    stock_tubes_per_case=:tubes where id=:id
                """).param("id", variantId).param("base", updated.baseUnit())
                .param("units", updated.unitsPerTube()).param("tubes", updated.tubesPerCase()).update();
        return new Settings(updated, existing.stockQuantity(), existing.reservedQuantity());
    }

    private Settings read(UUID variantId, boolean lock) {
        return jdbc.sql("""
                select stock_base_unit, stock_units_per_tube, stock_tubes_per_case, stock_quantity, reserved_quantity
                from product_variants where id=:id
                """ + (lock ? " for update" : "")).param("id", variantId)
                .query((rs, row) -> new Settings(readPackaging(rs), rs.getInt("stock_quantity"), rs.getInt("reserved_quantity")))
                .optional().orElseThrow(() -> new NotFoundException("Không tìm thấy SKU."));
    }

    static Packaging readPackaging(ResultSet rs) throws SQLException {
        String baseUnit = rs.getString("stock_base_unit");
        return baseUnit == null ? null :
                new Packaging(baseUnit, rs.getInt("stock_units_per_tube"), rs.getInt("stock_tubes_per_case"));
    }
}
