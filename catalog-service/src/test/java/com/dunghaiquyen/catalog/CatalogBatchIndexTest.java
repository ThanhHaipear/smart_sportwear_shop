package com.dunghaiquyen.catalog;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;
import com.dunghaiquyen.catalog.api.CatalogApi;
import com.dunghaiquyen.catalog.config.InternalSecurityFilter;
import com.dunghaiquyen.catalog.domain.InventoryReservationService;
import com.dunghaiquyen.catalog.persistence.CatalogRepository;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.http.MediaType;

class CatalogBatchIndexTest {
    @Test void batchPreservesSingleContractOrderAndCurrentStock(){
        var source=new DriverManagerDataSource("jdbc:h2:mem:batch"+UUID.randomUUID()+";DB_CLOSE_DELAY=-1","sa","");
        var sql=new JdbcTemplate(source);
        sql.execute("create table categories(id uuid,name varchar,slug varchar)");
        sql.execute("create table brands(id uuid,name varchar,slug varchar)");
        sql.execute("create table products(id uuid,name varchar,status varchar,description varchar,version bigint,attributes varchar,category_id uuid,brand_id uuid)");
        sql.execute("create table product_variants(product_id uuid,id uuid,sku varchar,size_label varchar,color_label varchar,price numeric,stock_quantity integer,reserved_quantity integer,status varchar)");
        sql.execute("""
                create table product_images(product_id uuid,id uuid,secure_url varchar,sort_order integer,
                    public_id varchar,asset_version varchar,width integer,height integer,asset_format varchar,
                    asset_bytes bigint,checksum varchar,source_kind varchar,license_code varchar,
                    source_uri varchar,source_group_code varchar)
                """);
        UUID first=UUID.randomUUID(),second=UUID.randomUUID(),variant=UUID.randomUUID();
        sql.update("insert into products(id,name,status,version) values(?,'First','ACTIVE',1),(?,'Second','ACTIVE',2)",first,second);
        sql.update("insert into product_variants values(?,?, 'SKU-1','M','Black',100000,10,3,'ACTIVE')",first,variant);
        sql.update("insert into product_images(product_id,id,public_id,asset_version,width) values(?,?,?,?,?)",
                first, UUID.randomUUID(), "public-image", "v1", 480);
        var repo=new CatalogRepository(JdbcClient.create(sql),new ObjectMapper());
        var batch=repo.findIndexDocuments(List.of(second,first,first,UUID.randomUUID()));
        assertThat(batch).hasSize(2);
        assertThat(batch.get(0).get("productId")).isEqualTo(second);
        assertThat(batch.get(1)).isEqualTo(repo.findIndexDocument(first).orElseThrow());
        var images = (List<?>) batch.get(1).get("images");
        var image = (java.util.Map<?, ?>) images.get(0);
        assertThat(image.get("publicId")).isEqualTo("public-image");
        assertThat(image.get("assetVersion")).isEqualTo("v1");
        assertThat(image.get("width")).isEqualTo(480);
        var variants=(List<?>)batch.get(1).get("variants");
        assertThat(((java.util.Map<?,?>)variants.get(0)).get("availableQuantity")).isEqualTo(7);
        sql.update("update product_variants set reserved_quantity=8 where id=?",variant);
        var updated=(List<?>)repo.findIndexDocuments(List.of(first)).get(0).get("variants");
        assertThat(((java.util.Map<?,?>)updated.get(0)).get("availableQuantity")).isEqualTo(2);
    }

    @Test void batchRequiresInternalTokenAndRejectsEmptyList() throws Exception{
        var mapper=new ObjectMapper();
        var controller=new CatalogApi(mock(CatalogRepository.class),mock(InventoryReservationService.class));
        var filter=new InternalSecurityFilter("secret",mapper);
        var mvc=MockMvcBuilders.standaloneSetup(controller).addFilters(filter).build();
        mvc.perform(post("/internal/v1/products/index-documents").contentType(MediaType.APPLICATION_JSON).content("{\"productIds\":[]}"))
            .andExpect(status().isUnauthorized());
        mvc.perform(post("/internal/v1/products/index-documents").header("X-Internal-Service-Token","secret").contentType(MediaType.APPLICATION_JSON).content("{\"productIds\":[]}"))
            .andExpect(status().isBadRequest());
    }
}
