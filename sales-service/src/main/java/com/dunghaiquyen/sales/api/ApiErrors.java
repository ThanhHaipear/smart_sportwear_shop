package com.dunghaiquyen.sales.api;
import java.util.Map;import org.springframework.http.*;import org.springframework.web.bind.annotation.*;
@RestControllerAdvice public class ApiErrors{
 @ExceptionHandler(org.springframework.web.bind.MethodArgumentNotValidException.class) ResponseEntity<Map<String,Object>> validation(org.springframework.web.bind.MethodArgumentNotValidException e){return ResponseEntity.badRequest().body(Map.of("error","INVALID_REQUEST","message","Invalid checkout input"));}
 @ExceptionHandler(IllegalStateException.class) ResponseEntity<Map<String,Object>> conflict(IllegalStateException e){return ResponseEntity.status(409).body(Map.of("error","CONFLICT","message",e.getMessage()));}
 @ExceptionHandler(SecurityException.class) ResponseEntity<Map<String,Object>> security(SecurityException e){return ResponseEntity.status(401).body(Map.of("error","UNAUTHORIZED","message",e.getMessage()));}
 @ExceptionHandler(IllegalArgumentException.class) ResponseEntity<Map<String,Object>> bad(IllegalArgumentException e){return ResponseEntity.unprocessableEntity().body(Map.of("error","BUSINESS_RULE","message",e.getMessage()));}
}
