package com.dunghaiquyen.sales.security;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Collections;
import java.util.Enumeration;
import java.util.List;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

@Component
public class SalesAccessFilter extends OncePerRequestFilter {
    private final AccessTokenVerifier tokens;
    private final ObjectMapper json;
    private final String internalToken;
    public SalesAccessFilter(AccessTokenVerifier tokens,ObjectMapper json,@Value("${sales.internal-token}") String internalToken){this.tokens=tokens;this.json=json;this.internalToken=internalToken;}

    @Override protected void doFilterInternal(HttpServletRequest request,HttpServletResponse response,FilterChain chain) throws IOException,ServletException {
        String path=request.getRequestURI();
        if(path.startsWith("/internal/")) {
            String supplied=request.getHeader("X-Internal-Service-Token");
            if(supplied==null || !MessageDigest.isEqual(supplied.getBytes(StandardCharsets.UTF_8),internalToken.getBytes(StandardCharsets.UTF_8))){deny(response,401);return;}
            chain.doFilter(request,response);return;
        }
        if(!path.startsWith("/api/v1/")){chain.doFilter(request,response);return;}
        var claims=tokens.verify(request.getHeader("Authorization"));
        boolean publicPath=path.equals("/api/v1/settings/public") || path.equals("/api/v1/webhooks/sepay") || path.equals("/api/v1/cart") || path.startsWith("/api/v1/cart/");
        if(claims==null && (!publicPath || request.getHeader("Authorization")!=null)){deny(response,401);return;}
        if((path.equals("/api/v1/admin") || path.startsWith("/api/v1/admin/")) && (claims==null || !"ADMIN".equals(claims.role()))){deny(response,403);return;}
        // Never trust caller-supplied identity headers, including guest-cart requests.
        chain.doFilter(new HttpServletRequestWrapper(request){
            @Override public String getHeader(String name){
                if("X-User-Id".equalsIgnoreCase(name))return claims==null?null:claims.userId().toString();
                if("X-User-Role".equalsIgnoreCase(name))return claims==null?null:claims.role();
                return super.getHeader(name);
            }
            @Override public Enumeration<String> getHeaders(String name){
                if("X-User-Id".equalsIgnoreCase(name)||"X-User-Role".equalsIgnoreCase(name))return Collections.enumeration(getHeader(name)==null?List.of():List.of(getHeader(name)));
                return super.getHeaders(name);
            }
        },response);
    }
    private void deny(HttpServletResponse response,int status) throws IOException {
        response.setStatus(status);response.setContentType("application/json");
        json.writeValue(response.getOutputStream(),Map.of("status",status,"message",status==401?"Authentication required":"Admin role required"));
    }
}
