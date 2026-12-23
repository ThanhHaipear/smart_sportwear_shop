package com.dunghaiquyen.sales.api;

import static com.dunghaiquyen.sales.domain.SalesModels.*;
import com.dunghaiquyen.sales.config.SalesProperties;
import com.dunghaiquyen.sales.domain.SalesDomainService;
import com.dunghaiquyen.sales.domain.CheckoutApplicationService;
import com.dunghaiquyen.sales.identity.IdentityClient;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.validation.Valid;
import jakarta.validation.Validator;
import java.math.BigDecimal;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.jdbc.core.simple.JdbcClient;

@RestController
public class SalesApi {
    private final SalesDomainService service; private final CheckoutApplicationService checkout; private final IdentityClient identity; private final SePaySignatureVerifier signatures; private final SalesProperties properties; private final ObjectMapper json; private final Validator validator; private final JdbcClient jdbc;
    public SalesApi(SalesDomainService service,CheckoutApplicationService checkout,IdentityClient identity,SePaySignatureVerifier signatures,SalesProperties properties,ObjectMapper json,Validator validator,JdbcClient jdbc){this.service=service;this.checkout=checkout;this.identity=identity;this.signatures=signatures;this.properties=properties;this.json=json;this.validator=validator;this.jdbc=jdbc;}
    public record StorefrontOrderRequest(UUID userId,List<@Valid OrderLineRequest> items,PaymentMethod paymentMethod,Map<String,Object> address,
            @jakarta.validation.constraints.PositiveOrZero BigDecimal shippingFee,String note,UUID addressId,List<UUID> cartItemIds,UUID buyNowVariantId,@jakarta.validation.constraints.Positive Integer buyNowQuantity,UUID requestId){}
    @PostMapping("/api/v1/orders") public ResponseEntity<ApiResponse<OrderResponse>> order(@RequestHeader("X-User-Id") UUID user,@Valid @RequestBody StorefrontOrderRequest request){
        if(request.userId()!=null&&!user.equals(request.userId()))throw new SecurityException("Order user does not match authenticated user");
        CheckoutContext context=new CheckoutContext(request.requestId()==null?UUID.randomUUID():request.requestId(),fingerprint(request),request.buyNowVariantId()==null && (request.items()==null||request.items().isEmpty()));
        var previous=service.replay(context,user);
        if(previous.isPresent())return ResponseEntity.status(201).body(ApiResponse.ok(previous.get()));
        List<OrderLineRequest> lines=request.items()!=null&&!request.items().isEmpty()?request.items():checkout.lines(user,request.cartItemIds(),request.buyNowVariantId(),request.buyNowQuantity());
        if(lines.isEmpty()){
            previous=service.replay(context,user);
            if(previous.isPresent())return ResponseEntity.status(201).body(ApiResponse.ok(previous.get()));
            throw new IllegalArgumentException("Cart is empty");
        }
        Map<String,Object> address=request.address()!=null?request.address():identity.address(user,Objects.requireNonNull(request.addressId(),"addressId is required"));
        CreateOrderRequest command=new CreateOrderRequest(user,lines,Objects.requireNonNull(request.paymentMethod(),"paymentMethod is required"),address,request.shippingFee(),request.note(),context);
        return ResponseEntity.status(201).body(ApiResponse.ok(service.createOrder(command)));
    }
    private String fingerprint(StorefrontOrderRequest request){
        try {
            byte[] body=json.copy().enable(com.fasterxml.jackson.databind.SerializationFeature.ORDER_MAP_ENTRIES_BY_KEYS).writeValueAsBytes(request);
            return java.util.HexFormat.of().formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(body));
        }catch(Exception invalid){throw new IllegalArgumentException("Invalid checkout request",invalid);}
    }
    @PostMapping(path="/api/v1/webhooks/sepay",consumes=MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<Map<String,Object>> sepay(@RequestHeader("X-SePay-Signature")String signature,@RequestHeader("X-SePay-Timestamp")String timestamp,@RequestBody byte[] rawBody)throws Exception{
        if(!properties.sepay().webhookEnabled())return ResponseEntity.status(503).body(Map.of("success",false,"error","SEPAY_DISABLED"));
        signatures.verify(signature,timestamp,rawBody); SePayRequest request=json.readValue(rawBody,SePayRequest.class);
        if(!validator.validate(request).isEmpty())throw new IllegalArgumentException("Invalid SePay webhook payload");
        IngestionResult result=service.ingest(request);return ResponseEntity.status(result.alreadyProcessed()?200:201).body(Map.of("success",true,"alreadyProcessed",result.alreadyProcessed(),"matchStatus",result.matchStatus()));
    }
    @PostMapping("/internal/v1/refunds") public ResponseEntity<RefundResponse> refund(@RequestHeader("X-Internal-Service-Token")String token,@RequestHeader("X-Actor-Id")UUID actor,@Valid @RequestBody CreateRefundRequest request){
        if(!MessageDigestSupport.equals(token,properties.internalToken()))throw new SecurityException("Invalid internal service token");
        return ResponseEntity.status(201).body(service.createRefund(request,actor));
    }
    @GetMapping("/internal/v1/reviews/eligibility") public Map<String,Object> reviewEligibility(@RequestHeader("X-Internal-Service-Token")String token,@RequestParam UUID userId,@RequestParam UUID productId,@RequestParam(required=false)UUID orderItemId){
        if(!MessageDigestSupport.equals(token,properties.internalToken()))throw new SecurityException("Invalid internal service token");
        List<UUID> items=jdbc.sql("select oi.id from order_items oi join orders o on o.id=oi.order_id where o.user_ref=:user and oi.product_ref=:product and o.order_status='DELIVERED' and (:item is null or oi.id=:item) order by o.delivered_at desc nulls last")
                .param("user",userId).param("product",productId).param("item",orderItemId).query(UUID.class).list();
        return Map.of("eligible",!items.isEmpty(),"orderItemId",items.isEmpty()?"":items.getFirst().toString());
    }
}
