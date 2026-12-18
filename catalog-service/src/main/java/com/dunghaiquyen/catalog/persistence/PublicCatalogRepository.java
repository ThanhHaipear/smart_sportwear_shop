package com.dunghaiquyen.catalog.persistence;

import com.dunghaiquyen.catalog.api.ConflictException;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.math.BigDecimal;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class PublicCatalogRepository {
    private static final TypeReference<Map<String, Object>> JSON_MAP = new TypeReference<>() {};
    private final JdbcClient jdbc;
    private final ObjectMapper json;
    private final InventoryLedger ledger;

    public PublicCatalogRepository(JdbcClient jdbc, ObjectMapper json, InventoryLedger ledger) {
        this.jdbc = jdbc;
        this.json = json;
        this.ledger = ledger;
    }

    public List<Map<String, Object>> categories() {
        return jdbc.sql("""
                select c.id,c.name,c.slug,c.description,c.status,c.parent_id,p.name parent_name,
                       p.slug parent_slug,c.sort_order
                  from categories c left join categories p on p.id=c.parent_id
                 where c.status='ACTIVE' order by c.sort_order,c.name
                """).query((rs, row) -> category(rs)).list();
    }

    public Optional<Map<String, Object>> category(String slugOrId) {
        return jdbc.sql("""
                select c.id,c.name,c.slug,c.description,c.status,c.parent_id,p.name parent_name,
                       p.slug parent_slug,c.sort_order
                  from categories c left join categories p on p.id=c.parent_id
                 where c.status='ACTIVE' and (c.slug=:value or cast(c.id as text)=:value)
                """).param("value", slugOrId).query((rs, row) -> category(rs)).optional();
    }

    public List<Map<String, Object>> brands() {
        return jdbc.sql("""
                select id,name,slug,description,status from brands
                 where status='ACTIVE' order by name
                """).query((rs, row) -> map(
                "id", uuid(rs, "id"), "name", rs.getString("name"), "slug", rs.getString("slug"),
                "description", rs.getString("description"), "status", rs.getString("status"))).list();
    }

    public List<Map<String, Object>> activePromotions() {
        return jdbc.sql("""
                select r.id,r.name,r.slug,r.description,r.type,r.scope,r.discount_percent "discountPercent",
                       r.discount_amount "discountAmount",r.starts_at "startsAt",r.ends_at "endsAt",
                       r.status,r.flash_sale "flashSale"
                  from promotions r
                 where r.scheduled_pricing and r.status='ACTIVE'
                   and r.starts_at<=statement_timestamp() and r.ends_at>statement_timestamp()
                   and exists(select 1 from effective_variant_prices v where r.id=any(v.promotion_ids) and v.stock_quantity>v.reserved_quantity)
                 order by r.flash_sale desc,r.ends_at,r.id
                """).query().listOfRows();
    }

    public List<Map<String, Object>> suggestions(String query) {
        String normalized = query == null ? "" : query.trim();
        if (normalized.length() < 2) return List.of();
        return jdbc.sql("""
                select p.id,p.name,p.slug,
                       (select i.secure_url from product_images i where i.product_id=p.id
                         order by i.is_primary desc,i.sort_order,i.id limit 1) thumbnail
                  from products p where p.status='ACTIVE' and %s like %s
                 order by case when %s like %s then 0 else 1 end,p.name limit 8
                """.formatted(foldSql("p.name"), foldSql(":query"), foldSql("p.name"), foldSql(":prefix")))
                .param("query", "%" + normalized + "%").param("prefix", normalized + "%")
                .query((rs, row) -> map("id", uuid(rs, "id"), "name", rs.getString("name"),
                        "slug", rs.getString("slug"), "thumbnail", rs.getString("thumbnail"))).list();
    }

    // PostgreSQL's translate is available without requiring an extension on the database.
    private static String foldSql(String expression) {
        return "translate(lower(normalize(" + expression + ", NFC)), 'àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ', 'aaaaaaaaaaaaaaaaaeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyyd')";
    }

    public record ProductFilters(String query, String categorySlug, String brandSlug, String gender, String sportType,
                                 Boolean featured, String size, String color, BigDecimal minPrice, BigDecimal maxPrice,
                                 String discount, UUID promotion) {
        boolean filtersVariants() {
            return !clean(size).isEmpty() || !clean(color).isEmpty() || minPrice != null || maxPrice != null
                    || !clean(discount).isEmpty() || promotion != null;
        }
    }

    public enum ProductSort {
        UPDATED("p.updated_at desc"), NEWEST("p.created_at desc"), OLDEST("p.created_at asc"),
        PRICE_ASC("card.effective_price asc nulls last"), PRICE_DESC("card.effective_price desc nulls last"),
        BESTSELLING("""
                (select coalesce(sum(t.quantity),0)
                   from inventory_transactions t join product_variants sold on sold.id=t.variant_id
                  where sold.product_id=p.id and t.ledger_entry
                    and t.transaction_type in ('STORE_SALE','ONLINE_SALE')) desc
                """);

        private final String orderBy;

        ProductSort(String orderBy) {
            this.orderBy = orderBy;
        }

        public static ProductSort from(String sort, String sortBy, String sortOrder) {
            boolean ascending = "asc".equalsIgnoreCase(sortOrder);
            return switch (clean(sort)) {
                case "newest" -> NEWEST;
                case "bestselling" -> BESTSELLING;
                case "price_asc" -> PRICE_ASC;
                case "price_desc" -> PRICE_DESC;
                default -> switch (clean(sortBy)) {
                    case "createdAt" -> ascending ? OLDEST : NEWEST;
                    case "price" -> ascending ? PRICE_ASC : PRICE_DESC;
                    default -> UPDATED;
                };
            };
        }
    }

    private static final ProductFilters UNFILTERED = new ProductFilters(
            null, null, null, null, null, null, null, null, null, null, "", null);

    private static final String MATCHING_VARIANT = """
                 (cast(:promotion as uuid) is null or (cast(:promotion as uuid)=any(v.promotion_ids) and v.stock_quantity>v.reserved_quantity))
                 and (:size='' or upper(trim(v.size_label))=:size)
                 and (:color='' or lower(trim(v.color_label))=:color
                      or (:colorPattern<>'' and lower(v.color_label) ~ :colorPattern))
                 and (cast(:minPrice as numeric) is null or v.effective_price>=:minPrice)
                 and (cast(:maxPrice as numeric) is null or v.effective_price<=:maxPrice)
                 and (:discount='' or (v.promotion_id is not null and case :discount
                   when 'any' then true
                   when 'lt30' then round((v.price-v.effective_price)*100/v.price)<30
                   when '30to50' then round((v.price-v.effective_price)*100/v.price) between 30 and 50
                   when 'gt50' then round((v.price-v.effective_price)*100/v.price)>50
                   else false end))
                """;

    private static final String PUBLIC_FILTER = """
                 where p.status='ACTIVE'
                   and (:query='' or %s like %s or %s like %s)
                   and (:category='' or c.slug=:category) and (:brand='' or b.slug=:brand)
                   and (:gender='' or upper(p.attributes->>'gender')=:gender)
                   and (:sportType='' or upper(p.attributes->>'sportType')=:sportType
                        or jsonb_exists(p.attributes->'sportCodes',:sportType))
                   and (cast(:featured as boolean) is null
                        or (coalesce(lower(p.attributes->>'isFeatured'),'false')='true')=:featured)
                """.formatted(foldSql("p.name"), foldSql(":queryLike"),
                    foldSql("coalesce(p.description,'')"), foldSql(":queryLike"));

    public long productCount(ProductFilters filters) {
        return productFilters(jdbc.sql("""
                select count(*) from products p
                  left join categories c on c.id=p.category_id left join brands b on b.id=p.brand_id
                """ + PUBLIC_FILTER + """
                 and (not :variantFiltered or exists (
                   select 1 from effective_variant_prices v where v.product_id=p.id and v.status='ACTIVE' and
                """ + MATCHING_VARIANT + "))"), filters)
                .query(Long.class).single();
    }

    private static final String PRODUCT_CARD_SQL = """
                select p.id,p.name,p.slug,p.description,p.status,p.attributes,
                       b.id brand_id,b.name brand_name,c.id category_id,c.name category_name,
                       (select i.secure_url from product_images i where i.product_id=p.id
                         order by i.is_primary desc,i.sort_order,i.id limit 1) thumbnail,
                       card.min_price,card.max_price,card.effective_price sale_price,
                       card.pre_promotion_price,coalesce(card.available_quantity,0) available_quantity
                  from products p left join categories c on c.id=p.category_id left join brands b on b.id=p.brand_id
                  left join lateral (
                    select v.effective_price,case when v.promotion_id is not null then v.price end pre_promotion_price,
                           min(v.effective_price) over() min_price,max(v.effective_price) over() max_price,
                           sum(v.stock_quantity-v.reserved_quantity) over() available_quantity
                      from effective_variant_prices v where v.product_id=p.id and v.status='ACTIVE' and
                """ + MATCHING_VARIANT + """
                     order by v.effective_price, v.id limit 1
                  ) card on true
                """;

    public List<Map<String, Object>> products(ProductFilters filters, ProductSort sort, int limit, long offset) {
        String sql = PRODUCT_CARD_SQL + PUBLIC_FILTER + """
                   and (not :variantFiltered or card.effective_price is not null)
                 order by
                """ + sort.orderBy + ", p.updated_at desc, p.id limit :limit offset :offset";
        return productFilters(jdbc.sql(sql), filters)
                .param("limit",limit).param("offset",offset).query((rs,row)->productListItem(rs)).list();
    }

    private JdbcClient.StatementSpec productFilters(JdbcClient.StatementSpec statement, ProductFilters filters) {
        return variantFilters(statement, filters)
                .param("query", clean(filters.query())).param("queryLike", "%" + clean(filters.query()) + "%")
                .param("category", clean(filters.categorySlug())).param("brand", clean(filters.brandSlug()))
                .param("gender", clean(filters.gender()).toUpperCase(Locale.ROOT))
                .param("sportType", clean(filters.sportType()).toUpperCase(Locale.ROOT))
                .param("featured", filters.featured()).param("variantFiltered", filters.filtersVariants());
    }

    private JdbcClient.StatementSpec variantFilters(JdbcClient.StatementSpec statement, ProductFilters filters) {
        String color = clean(filters.color()).toLowerCase(Locale.ROOT);
        return statement.param("size", clean(filters.size()).toUpperCase(Locale.ROOT))
                .param("color", color).param("colorPattern", colorPattern(color))
                .param("minPrice", filters.minPrice()).param("maxPrice", filters.maxPrice())
                .param("discount", clean(filters.discount())).param("promotion", filters.promotion());
    }

    private static String colorPattern(String color) {
        String names = switch (color) {
            case "black" -> "black|đen";
            case "white" -> "white|trắng";
            case "blue" -> "blue|navy|cobalt|xanh dương|xanh biển|xanh da trời";
            case "yellow" -> "yellow|vàng|solar";
            case "pink" -> "pink|hồng";
            case "red" -> "red|đỏ";
            case "gray" -> "gray|grey|xám";
            case "brown" -> "brown|nâu";
            case "green" -> "green|xanh lá|xanh lục";
            case "orange" -> "orange|cam";
            case "purple" -> "purple|violet|tím";
            default -> "";
        };
        return names.isEmpty() ? "" : "(^|[^[:alnum:]])(" + names + ")($|[^[:alnum:]])";
    }

    public Map<UUID, Map<String, Object>> productCards(List<UUID> productIds) {
        Map<UUID, Map<String, Object>> cards = new LinkedHashMap<>();
        if (!productIds.isEmpty()) {
            variantFilters(jdbc.sql(PRODUCT_CARD_SQL + " where p.status='ACTIVE' and p.id in (:ids)"), UNFILTERED)
                    .param("ids",productIds)
                    .query((rs,row)->productListItem(rs)).list()
                    .forEach(card -> cards.put((UUID)card.get("id"),card));
        }
        return cards;
    }

    public record VisualSearchImage(UUID productId, String url) {}

    public Map<UUID, VisualSearchImage> visualSearchImages(List<UUID> imageIds) {
        if (imageIds.isEmpty()) {
            return Map.of();
        }
        return jdbc.sql("select id,product_id,secure_url from product_images where id in (:ids)")
                .param("ids", imageIds).query(rs -> {
                    Map<UUID, VisualSearchImage> images = new LinkedHashMap<>();
                    while (rs.next()) {
                        images.put(uuid(rs, "id"), new VisualSearchImage(uuid(rs, "product_id"), rs.getString("secure_url")));
                    }
                    return images;
                });
    }

    public Optional<Map<String, Object>> product(String slugOrId) {
        return product(slugOrId,true);
    }
    public Optional<Map<String,Object>> adminProduct(String slugOrId){return product(slugOrId,false);}
    private Optional<Map<String,Object>> product(String slugOrId,boolean activeOnly) {
        Optional<Map<String, Object>> product = jdbc.sql("""
                select p.id,p.name,p.slug,p.description,p.status,p.attributes,
                       b.id brand_id,b.name brand_name,c.id category_id,c.name category_name
                  from products p left join categories c on c.id=p.category_id left join brands b on b.id=p.brand_id
                 where (:active=false or p.status='ACTIVE') and (p.slug=:value or cast(p.id as text)=:value)
                """).param("active",activeOnly).param("value", slugOrId).query((rs, row) -> {
                    Map<String, Object> result = map(
                            "id", uuid(rs, "id"), "name", rs.getString("name"), "slug", rs.getString("slug"),
                            "shortDescription", shortDescription(rs.getString("description")),
                            "description", rs.getString("description"), "gender", attribute(rs, "gender"),
                            "sportType", attribute(rs, "sportType"), "productType", attribute(rs, "productType"),
                            "brand", reference(rs, "brand_id", "brand_name"),
                            "category", reference(rs, "category_id", "category_name"),
                            "status", rs.getString("status"), "isFeatured", booleanAttribute(rs, "isFeatured"),
                            "attributes", attributes(rs));
                    return result;
                }).optional();
        product.ifPresent(value -> {
            UUID id = (UUID) value.get("id");
            value.put("images", images(id));
            value.put("variants", variants(id,activeOnly));
            value.put("reviewSummary", reviewSummary(id));
            value.put("relatedProducts", List.of());
        });
        return product;
    }

    @Transactional public Map<String,Object> createCategory(Map<String,Object> body){
        UUID id=UUID.randomUUID();String slug=String.valueOf(body.get("slug"));jdbc.sql("""
                insert into categories(id,parent_id,code,name,slug,description,status,sort_order)
                values(:id,:parent,:code,:name,:slug,:description,:status,:sort)
                """).param("id",id).param("parent",uuidValue(body.get("parentId"))).param("code",code(slug))
                .param("name",body.get("name")).param("slug",slug).param("description",body.get("description"))
                .param("status",body.getOrDefault("status","ACTIVE")).param("sort",number(body.get("sortOrder"),0)).update();
        return category(String.valueOf(id)).orElseThrow();
    }
    @Transactional public Map<String,Object> updateCategory(UUID id,Map<String,Object> body){
        jdbc.sql("""
                update categories set name=coalesce(:name,name),slug=coalesce(:slug,slug),description=coalesce(:description,description),
                status=coalesce(:status,status),parent_id=coalesce(:parent,parent_id),sort_order=coalesce(:sort,sort_order),updated_at=current_timestamp where id=:id
                """)
                .param("name",body.get("name")).param("slug",body.get("slug")).param("description",body.get("description"))
                .param("status",body.get("status")).param("parent",uuidValue(body.get("parentId"))).param("sort",body.get("sortOrder")).param("id",id).update();
        return category(String.valueOf(id)).orElseThrow();
    }
    @Transactional public void deleteCategory(UUID id){jdbc.sql("delete from categories where id=:id").param("id",id).update();}
    @Transactional public Map<String,Object> createBrand(Map<String,Object> body){
        UUID id=UUID.randomUUID();String slug=String.valueOf(body.get("slug"));jdbc.sql("insert into brands(id,code,name,slug,description,status) values(:id,:code,:name,:slug,:description,:status)")
                .param("id",id).param("code",code(slug)).param("name",body.get("name")).param("slug",slug)
                .param("description",body.get("description")).param("status",body.getOrDefault("status","ACTIVE")).update();return brand(id);
    }
    @Transactional public Map<String,Object> updateBrand(UUID id,Map<String,Object> body){jdbc.sql("update brands set name=coalesce(:name,name),slug=coalesce(:slug,slug),description=coalesce(:description,description),status=coalesce(:status,status),updated_at=current_timestamp where id=:id")
                .param("name",body.get("name")).param("slug",body.get("slug")).param("description",body.get("description")).param("status",body.get("status")).param("id",id).update();return brand(id);}
    @Transactional public void deleteBrand(UUID id){jdbc.sql("delete from brands where id=:id").param("id",id).update();}
    private Map<String,Object> brand(UUID id){return jdbc.sql("select id,name,slug,description,status from brands where id=:id").param("id",id).query((rs,row)->map("id",uuid(rs,"id"),"name",rs.getString("name"),"slug",rs.getString("slug"),"description",rs.getString("description"),"status",rs.getString("status"))).single();}

    @Transactional public Map<String,Object> createProduct(Map<String,Object> body){
        UUID id=UUID.randomUUID();Map<String,Object> attrs=productAttributes(body);jdbc.sql("""
                insert into products(id,category_id,brand_id,name,slug,description,attributes,status)
                values(:id,:category,:brand,:name,:slug,:description,cast(:attributes as jsonb),:status)
                """).param("id",id).param("category",uuidValue(body.get("categoryId"))).param("brand",uuidValue(body.get("brandId")))
                .param("name",body.get("name")).param("slug",body.get("slug")).param("description",body.get("description"))
                .param("attributes",jsonString(attrs)).param("status",body.getOrDefault("status","DRAFT")).update();return adminProduct(String.valueOf(id)).orElseThrow();
    }
    @Transactional public Map<String,Object> updateProduct(UUID id,Map<String,Object> body){
        Map<String,Object> attrs=productAttributes(body);jdbc.sql("""
                update products set name=coalesce(:name,name),slug=coalesce(:slug,slug),
                description=coalesce(:description,description),category_id=coalesce(:category,category_id),brand_id=coalesce(:brand,brand_id),
                status=coalesce(:status,status),attributes=attributes||cast(:attributes as jsonb),version=version+1,updated_at=current_timestamp where id=:id
                """)
                .param("name",body.get("name")).param("slug",body.get("slug")).param("description",body.get("description"))
                .param("category",uuidValue(body.get("categoryId"))).param("brand",uuidValue(body.get("brandId"))).param("status",body.get("status"))
                .param("attributes",jsonString(attrs)).param("id",id).update();return adminProduct(String.valueOf(id)).orElseThrow();
    }
    @Transactional public void deleteProduct(UUID id){jdbc.sql("update products set status='INACTIVE',version=version+1,updated_at=current_timestamp where id=:id").param("id",id).update();}
    @Transactional public Map<String,Object> createVariant(UUID productId,Map<String,Object> body){
        UUID id=UUID.randomUUID();
        int stock=number(body.get("stockQuantity"),0);
        jdbc.sql("""
            insert into product_variants(id,product_id,sku,size_label,color_label,price,stock_quantity,status)
            values(:id,:product,:sku,:size,:color,:price,:stock,:status)""").param("id",id).param("product",productId)
            .param("sku",body.get("sku")).param("size",body.get("size")).param("color",body.get("color")).param("price",body.get("price"))
            .param("stock",stock).param("status",body.getOrDefault("status","ACTIVE")).update();
        ledger.opening(id,stock);
        return variant(id);}
    @Transactional public Map<String,Object> updateVariant(UUID id,Map<String,Object> body){jdbc.sql("""
            update product_variants set size_label=coalesce(:size,size_label),color_label=coalesce(:color,color_label),price=coalesce(:price,price),status=coalesce(:status,status),version=version+1,updated_at=current_timestamp where id=:id
            """)
            .param("size",body.get("size")).param("color",body.get("color")).param("price",body.get("price")).param("status",body.get("status")).param("id",id).update();return variant(id);}
    private Map<String,Object> variant(UUID id) {
        return jdbc.sql("""
                select id,sku,size_label,color_label,price,stock_quantity-reserved_quantity available_quantity,status
                  from product_variants where id=:id
                """).param("id",id).query((rs,row)->variantDetails(rs)).single();
    }
    @Transactional
    public Map<String, Object> addImage(UUID productId, Map<String, Object> body) {
        UUID id = UUID.randomUUID();
        boolean primary = Boolean.TRUE.equals(body.get("isPrimary"));
        if (primary) {
            jdbc.sql("update product_images set is_primary=false where product_id=:product")
                    .param("product", productId).update();
        }
        jdbc.sql("""
                insert into product_images(id,product_id,secure_url,alt_text,sort_order,is_primary)
                values(:id,:product,:url,:alt,:sort,:primary)
                """).param("id", id).param("product", productId).param("url", body.get("imageUrl"))
                .param("alt", body.get("altText")).param("sort", number(body.get("sortOrder"), 0))
                .param("primary", primary).update();
        requestImageReindex(productId);
        return image(id);
    }

    @Transactional
    public List<Map<String, Object>> deleteImage(UUID productId, UUID imageId) {
        int deleted = jdbc.sql("delete from product_images where id=:id and product_id=:product")
                .param("id", imageId).param("product", productId).update();
        if (deleted > 0) {
            requestImageReindex(productId);
        }
        return images(productId);
    }

    private void requestImageReindex(UUID productId) {
        // The Catalog product trigger writes the reindex event in this transaction.
        jdbc.sql("update products set version=version+1,updated_at=current_timestamp where id=:id")
                .param("id", productId).update();
    }
    @Transactional public List<Map<String,Object>> primaryImage(UUID productId,UUID imageId){jdbc.sql("update product_images set is_primary=(id=:id) where product_id=:product").param("id",imageId).param("product",productId).update();return images(productId);}
    private Map<String,Object> image(UUID id){return jdbc.sql("select id,secure_url,alt_text,is_primary,sort_order from product_images where id=:id").param("id",id).query((rs,row)->map("id",uuid(rs,"id"),"imageUrl",rs.getString("secure_url"),"publicId",null,"altText",rs.getString("alt_text"),"color",null,"isPrimary",rs.getBoolean("is_primary"),"sortOrder",rs.getInt("sort_order"))).single();}

    @Transactional
    public Map<String,Object> wishlist(UUID userId){
        UUID id=jdbc.sql("select id from wishlists where user_ref=:user").param("user",userId).query(UUID.class).optional()
                .orElseGet(()->{UUID created=UUID.randomUUID();jdbc.sql("insert into wishlists(id,user_ref) values(:id,:user)")
                        .param("id",created).param("user",userId).update();return created;});
        List<Map<String,Object>> items=jdbc.sql("""
                select wi.product_id,p.name,
                       (select i.secure_url from product_images i where i.product_id=p.id order by i.is_primary desc,i.sort_order,i.id limit 1) thumbnail,
                       wi.created_at from wishlist_items wi join products p on p.id=wi.product_id
                 where wi.wishlist_id=:id order by wi.created_at desc
                """).param("id",id).query((rs,row)->map("id",uuid(rs,"product_id"),"productId",uuid(rs,"product_id"),
                        "productName",rs.getString("name"),"thumbnail",rs.getString("thumbnail"),
                        "createdAt",rs.getTimestamp("created_at").toInstant())).list();
        return map("id",id,"items",items);
    }

    @Transactional
    public Map<String,Object> addWishlist(UUID userId,UUID productId){
        if(jdbc.sql("select count(*) from products where id=:id and status='ACTIVE'").param("id",productId).query(Long.class).single()==0)
            throw new IllegalArgumentException("Product not found");
        UUID wishlist=(UUID)wishlist(userId).get("id");
        jdbc.sql("insert into wishlist_items(wishlist_id,product_id) values(:wishlist,:product) on conflict do nothing")
                .param("wishlist",wishlist).param("product",productId).update();return wishlist(userId);
    }

    @Transactional
    public Map<String,Object> removeWishlist(UUID userId,UUID productId){
        jdbc.sql("delete from wishlist_items where wishlist_id=(select id from wishlists where user_ref=:user) and product_id=:product")
                .param("user",userId).param("product",productId).update();return wishlist(userId);
    }

    public long adminProductCount(){return jdbc.sql("select count(*) from products").query(Long.class).single();}
    public List<Map<String,Object>> adminProducts(int limit,int offset){
        return jdbc.sql("""
                select p.id,p.name,p.slug,p.status,p.attributes,b.id brand_id,b.name brand_name,c.id category_id,c.name category_name,
                       (select i.secure_url from product_images i where i.product_id=p.id order by i.is_primary desc,i.sort_order,i.id limit 1) thumbnail,
                       (select min(v.price) from product_variants v where v.product_id=p.id) min_price,
                       (select max(v.price) from product_variants v where v.product_id=p.id) max_price,
                       (select v.sku from product_variants v where v.product_id=p.id order by v.id limit 1) representative_sku,
                       (select coalesce(sum(v.stock_quantity-v.reserved_quantity),0) from product_variants v where v.product_id=p.id) available_quantity
                  from products p left join brands b on b.id=p.brand_id left join categories c on c.id=p.category_id
                 order by p.updated_at desc,p.id limit :limit offset :offset
                """).param("limit",limit).param("offset",offset).query((rs,row)->map(
                "id",uuid(rs,"id"),"name",rs.getString("name"),"slug",rs.getString("slug"),"status",rs.getString("status"),
                "isFeatured",booleanAttribute(rs,"isFeatured"),"brand",reference(rs,"brand_id","brand_name"),
                "category",reference(rs,"category_id","category_name"),"thumbnail",rs.getString("thumbnail"),
                "minPrice",rs.getBigDecimal("min_price"),"maxPrice",rs.getBigDecimal("max_price"),
                "representativeSku",rs.getString("representative_sku"),"availableQuantity",rs.getInt("available_quantity"))).list();
    }

    public long inventoryCount(String keyword){String q=clean(keyword);return jdbc.sql("""
            select count(*) from product_variants v join products p on p.id=v.product_id
             where (:q='' or lower(v.sku) like lower(:like) or lower(p.name) like lower(:like)
                    or lower(v.size_label) like lower(:like) or lower(v.color_label) like lower(:like))
            """).param("q",q).param("like","%"+q+"%").query(Long.class).single();}
    public List<Map<String,Object>> inventory(String keyword,int limit,int offset){String q=clean(keyword);return jdbc.sql("""
            select v.id variant_id,p.id product_id,p.name product_name,p.attributes->>'productType' product_type,v.sku,v.size_label,v.color_label,
                   v.stock_quantity,v.reserved_quantity,v.stock_quantity-v.reserved_quantity available_quantity,
                   v.stock_base_unit,v.stock_units_per_tube,v.stock_tubes_per_case,
                   (select i.secure_url from product_images i where i.product_id=p.id order by i.is_primary desc,i.sort_order,i.id limit 1) thumbnail
              from product_variants v join products p on p.id=v.product_id
             where (:q='' or lower(v.sku) like lower(:like) or lower(p.name) like lower(:like)
                    or lower(v.size_label) like lower(:like) or lower(v.color_label) like lower(:like))
             order by p.name,v.sku limit :limit offset :offset
            """).param("q",q).param("like","%"+q+"%").param("limit",limit).param("offset",offset).query((rs,row)->map(
            "variantId",uuid(rs,"variant_id"),"productId",uuid(rs,"product_id"),"productName",rs.getString("product_name"),"productType",rs.getString("product_type"),
            "thumbnail",rs.getString("thumbnail"),"sku",rs.getString("sku"),"size",rs.getString("size_label"),
            "color",rs.getString("color_label"),"stockQuantity",rs.getInt("stock_quantity"),
            "reservedQuantity",rs.getInt("reserved_quantity"),"availableQuantity",rs.getInt("available_quantity"),
            "packaging",InventoryUnits.readPackaging(rs))).list();}

    public long inventoryTransactionCount(){return jdbc.sql("select count(*) from inventory_transactions").query(Long.class).single();}
    public List<Map<String,Object>> inventoryTransactions(int limit,int offset){return jdbc.sql("""
            select t.*,v.sku from inventory_transactions t join product_variants v on v.id=t.variant_id
             order by t.created_at desc,t.id limit :limit offset :offset
            """).param("limit",limit).param("offset",offset).query((rs,row)->map(
            "id",uuid(rs,"id"),"variantId",uuid(rs,"variant_id"),"sku",rs.getString("sku"),"orderId",uuid(rs,"order_ref"),
            "type",rs.getString("transaction_type"),"quantity",rs.getInt("quantity"),
            "beforeStockQuantity",rs.getInt("before_stock_quantity"),"afterStockQuantity",rs.getInt("after_stock_quantity"),
            "beforeReservedQuantity",rs.getInt("before_reserved_quantity"),"afterReservedQuantity",rs.getInt("after_reserved_quantity"),
            "note",rs.getString("reason"),"createdById",uuid(rs,"actor_ref"),"createdByName",null,
            "createdAt",rs.getTimestamp("created_at").toInstant())).list();}

    @Transactional public Map<String,Object> changeStock(UUID requestId,UUID variantId,int quantity,String type,String note,UUID actor,UUID batchId){
        if (quantity<=0 || type==null) throw new ConflictException("Invalid inventory operation");
        int delta=switch(type){
            case "IMPORT","ADJUSTMENT_UP" -> quantity;
            case "EXPORT","ADJUSTMENT_DOWN" -> -quantity;
            default -> throw new ConflictException("Unsupported inventory type");
        };
        String key="admin-stock:"+(requestId==null?UUID.randomUUID():requestId);
        ledger.record(ledger.lock(variantId),new InventoryLedger.Movement(key,type,delta,0,Instant.now(),
                null,null,null,actor,note),batchId);
        return inventoryItem(variantId);
    }
    private Map<String,Object> inventoryItem(UUID variantId){return jdbc.sql("""
            select v.id variant_id,p.id product_id,p.name product_name,v.sku,v.size_label,v.color_label,v.stock_quantity,v.reserved_quantity,
                   v.stock_quantity-v.reserved_quantity available_quantity,(select i.secure_url from product_images i where i.product_id=p.id order by i.is_primary desc,i.sort_order,i.id limit 1) thumbnail
              from product_variants v join products p on p.id=v.product_id where v.id=:id
            """).param("id",variantId).query((rs,row)->map("variantId",uuid(rs,"variant_id"),"productId",uuid(rs,"product_id"),"productName",rs.getString("product_name"),"thumbnail",rs.getString("thumbnail"),"sku",rs.getString("sku"),"size",rs.getString("size_label"),"color",rs.getString("color_label"),"stockQuantity",rs.getInt("stock_quantity"),"reservedQuantity",rs.getInt("reserved_quantity"),"availableQuantity",rs.getInt("available_quantity"))).single();}

    private List<Map<String, Object>> images(UUID productId) {
        return jdbc.sql("""
                select id,secure_url,alt_text,is_primary,sort_order from product_images
                 where product_id=:id order by is_primary desc,sort_order,id
                """).param("id", productId).query((rs, row) -> map(
                "id", uuid(rs, "id"), "imageUrl", rs.getString("secure_url"), "publicId", null,
                "altText", rs.getString("alt_text"), "color", null,
                "isPrimary", rs.getBoolean("is_primary"), "sortOrder", rs.getInt("sort_order"))).list();
    }

    private List<Map<String, Object>> variants(UUID productId, boolean publicPrice) {
        return jdbc.sql("""
                select v.id,v.sku,v.size_label,v.color_label,
                       case when :publicPrice then v.effective_price else v.price end price,
                       case when v.promotion_id is not null then v.price end pre_promotion_price,
                       v.stock_quantity-v.reserved_quantity available_quantity,v.status,
                       v.promotion_id,v.promotion_ends_at
                  from effective_variant_prices v where v.product_id=:id and v.status='ACTIVE' order by price,id
                """).param("id", productId).param("publicPrice",publicPrice).query((rs, row) -> {
            var variant = variantDetails(rs);
            if (publicPrice) {
                variant.put("compareAtPrice", rs.getBigDecimal("pre_promotion_price"));
                variant.put("promotionId", uuid(rs,"promotion_id"));
                variant.put("promotionEndsAt", rs.getObject("promotion_ends_at",java.time.OffsetDateTime.class));
            }
            return variant;
        }).list();
    }

    private Map<String,Object> variantDetails(ResultSet rs) throws SQLException {
        return map(
                "id", uuid(rs, "id"), "sku", rs.getString("sku"), "size", rs.getString("size_label"),
                "color", rs.getString("color_label"), "price", rs.getBigDecimal("price"),
                "availableQuantity", rs.getInt("available_quantity"), "status", rs.getString("status"));
    }

    private Map<String, Object> reviewSummary(UUID productId) {
        return jdbc.sql("""
                select coalesce(avg(rating),0) average_rating,count(*) review_count
                  from product_reviews where product_id=:id and status='APPROVED'
                """).param("id", productId).query((rs, row) -> map(
                "averageRating", rs.getDouble("average_rating"), "reviewCount", rs.getLong("review_count"))).single();
    }

    private Map<String, Object> category(ResultSet rs) throws SQLException {
        return map("id", uuid(rs, "id"), "name", rs.getString("name"), "slug", rs.getString("slug"),
                "description", rs.getString("description"), "status", rs.getString("status"),
                "parentId", uuid(rs, "parent_id"), "parentName", rs.getString("parent_name"),
                "parentSlug", rs.getString("parent_slug"), "nodeType", "CATEGORY",
                "sortOrder", rs.getInt("sort_order"));
    }

    private Map<String, Object> productListItem(ResultSet rs) throws SQLException {
        BigDecimal sale = rs.getBigDecimal("sale_price");
        BigDecimal compare = rs.getBigDecimal("pre_promotion_price");
        Integer discount = null;
        if (sale != null && compare != null && compare.signum() > 0 && compare.compareTo(sale) > 0) {
            discount = compare.subtract(sale).multiply(BigDecimal.valueOf(100)).divide(compare, 0, java.math.RoundingMode.HALF_UP).intValue();
        }
        return map("id", uuid(rs, "id"), "name", rs.getString("name"), "slug", rs.getString("slug"),
                "shortDescription", shortDescription(rs.getString("description")),
                "brand", reference(rs, "brand_id", "brand_name"),
                "category", reference(rs, "category_id", "category_name"), "thumbnail", rs.getString("thumbnail"),
                "minPrice", rs.getBigDecimal("min_price"), "maxPrice", rs.getBigDecimal("max_price"),
                "salePrice", sale, "compareAtPrice", compare, "discountPercent", discount,
                "availableQuantity", rs.getInt("available_quantity"), "status", rs.getString("status"),
                "productType", attribute(rs, "productType"));
    }

    private Map<String, Object> reference(ResultSet rs, String idColumn, String nameColumn) throws SQLException {
        UUID id = uuid(rs, idColumn);
        return id == null ? null : map("id", id, "name", rs.getString(nameColumn));
    }

    private Map<String, Object> attributes(ResultSet rs) throws SQLException {
        String raw = rs.getString("attributes");
        if (raw == null || raw.isBlank()) return new LinkedHashMap<>();
        try { return new LinkedHashMap<>(json.readValue(raw, JSON_MAP)); }
        catch (Exception ignored) { return new LinkedHashMap<>(); }
    }

    private Object attribute(ResultSet rs, String key) throws SQLException { return attributes(rs).get(key); }
    private boolean booleanAttribute(ResultSet rs, String key) throws SQLException {
        Object value = attributes(rs).get(key);
        return value instanceof Boolean b ? b : Boolean.parseBoolean(String.valueOf(value));
    }
    private static UUID uuid(ResultSet rs, String column) throws SQLException { return rs.getObject(column, UUID.class); }
    private static String clean(String value) { return value == null ? "" : value.trim(); }
    private static String shortDescription(String value) {
        return value == null || value.length() <= 500 ? value : value.substring(0, 500);
    }
    @SuppressWarnings("unchecked") private Map<String,Object> productAttributes(Map<String,Object> body){
        Map<String,Object> result=new LinkedHashMap<>();Object supplied=body.get("attributes");if(supplied instanceof Map<?,?> map)map.forEach((k,v)->result.put(String.valueOf(k),v));
        for(String key:List.of("shortDescription","gender","sportType","productType","isFeatured"))if(body.containsKey(key))result.put(key,body.get(key));return result;
    }
    private String jsonString(Map<String,Object> value){try{return json.writeValueAsString(value);}catch(Exception error){throw new IllegalArgumentException("Invalid attributes",error);}}
    private static UUID uuidValue(Object value){return value==null||String.valueOf(value).isBlank()?null:UUID.fromString(String.valueOf(value));}
    private static int number(Object value,int fallback){return value instanceof Number number?number.intValue():value==null?fallback:Integer.parseInt(String.valueOf(value));}
    private static String code(String slug){return slug.replace('-','_').toUpperCase(java.util.Locale.ROOT);}
    private static Map<String, Object> map(Object... values) {
        Map<String, Object> result = new LinkedHashMap<>();
        for (int i = 0; i < values.length; i += 2) result.put(String.valueOf(values[i]), values[i + 1]);
        return result;
    }
}
