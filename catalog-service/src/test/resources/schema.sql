drop all objects;
create table inventory_transactions(id uuid primary key,variant_id uuid,order_ref uuid,transaction_type varchar(40),quantity integer,idempotency_key varchar(200) unique,before_stock_quantity integer,after_stock_quantity integer,before_reserved_quantity integer,after_reserved_quantity integer,actor_ref uuid,reason varchar(1000),created_at timestamp default current_timestamp);
create table categories(id uuid primary key,name varchar(150),slug varchar(180));
create table brands(id uuid primary key,name varchar(150),slug varchar(180));
create table products(id uuid primary key,category_id uuid,brand_id uuid,name varchar(255),slug varchar(300),status varchar(20),description varchar(1000),attributes varchar(4000) default '{}',version bigint);
create table product_variants(id uuid primary key,product_id uuid not null,sku varchar(100),size_label varchar(100),color_label varchar(100),price numeric(14,2),stock_quantity integer,reserved_quantity integer,status varchar(20),version bigint,updated_at timestamp);
create table product_images(id uuid primary key,product_id uuid not null,secure_url varchar(1000),sort_order integer,is_primary boolean);
create table inventory_reservations(id uuid primary key,order_ref uuid,idempotency_key varchar(200) unique,status varchar(20),expires_at timestamp,created_at timestamp default current_timestamp,updated_at timestamp default current_timestamp);
create table inventory_reservation_items(reservation_id uuid,variant_id uuid,quantity integer,primary key(reservation_id,variant_id));
