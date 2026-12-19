package com.dunghaiquyen.identity.domain;

import com.dunghaiquyen.identity.config.IdentityProperties;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.http.HttpStatus;
import org.springframework.mail.MailException;
import org.springframework.mail.SimpleMailMessage;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.stereotype.Component;

@Component
public class PasswordResetDelivery {
    private final JavaMailSender mail; private final IdentityProperties.PasswordReset properties;
    public PasswordResetDelivery(ObjectProvider<JavaMailSender> mailProvider,IdentityProperties.PasswordReset properties){this.mail=mailProvider.getIfAvailable();this.properties=properties;}
    public void requireAvailable() {
        if (!properties.mailEnabled() || mail == null || properties.from() == null
                || properties.from().isBlank() || properties.publicUrl() == null || properties.publicUrl().isBlank()) {
            throw unavailable();
        }
    }

    public void send(String email,String rawToken){
        requireAvailable();
        SimpleMailMessage message = new SimpleMailMessage();
        message.setFrom(properties.from());
        message.setTo(email);
        message.setSubject("Điểm Đến Thể Thao - Đặt lại mật khẩu");
        message.setText("Sử dụng liên kết dưới đây trong vòng 30 phút để đặt lại mật khẩu:\n"
                + properties.publicUrl() + "?token=" + URLEncoder.encode(rawToken, StandardCharsets.UTF_8)
                + "\n\nNếu bạn không yêu cầu đặt lại mật khẩu, hãy bỏ qua email này.");
        try {
            mail.send(message);
        } catch (MailException ex) {
            LoggerFactory.getLogger(PasswordResetDelivery.class).warn("Password reset email delivery failed ({})", ex.getClass().getSimpleName());
            throw unavailable();
        }
    }

    private IdentityService.ApiFailure unavailable() {
        return new IdentityService.ApiFailure(HttpStatus.SERVICE_UNAVAILABLE,
                "Dịch vụ gửi email đặt lại mật khẩu hiện không khả dụng. Vui lòng thử lại sau.");
    }
}
