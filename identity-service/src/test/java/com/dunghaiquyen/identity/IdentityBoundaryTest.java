package com.dunghaiquyen.identity;

import static org.assertj.core.api.Assertions.assertThat;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.springframework.boot.autoconfigure.mail.MailProperties;
import org.springframework.boot.context.properties.bind.Bindable;
import org.springframework.boot.context.properties.bind.Binder;
import org.springframework.boot.env.YamlPropertySourceLoader;
import org.springframework.core.io.FileSystemResource;
import org.springframework.mock.env.MockEnvironment;
import jakarta.mail.Session;
import jakarta.mail.internet.InternetAddress;
import java.util.Properties;

class IdentityBoundaryTest {
    @Test void serviceDoesNotImportLegacyCoreAndMigrationOwnsIdentitySchema() throws Exception {
        Path root=Path.of("").toAbsolutePath(); String source;
        try(var files=Files.walk(root.resolve("src/main/java"))){source=files.filter(p->p.toString().endsWith(".java")).map(p->{try{return Files.readString(p);}catch(Exception e){throw new RuntimeException(e);}}).reduce("",String::concat);}
        String migration=Files.readString(root.resolve("src/main/resources/db/migration/V1__create_identity_schema.sql")).toLowerCase();
        assertThat(source).doesNotContain("com.dunghaiquyen.ecommerce");
        assertThat(migration).doesNotContain("references public.").contains("revoke all on schema public from identity_app");
    }

    @Test void mailSessionUsesConfiguredSenderWithoutResolvingLocalHostname() throws Exception {
        var environment = new MockEnvironment().withProperty("IDENTITY_RESET_MAIL_FROM", "sender@example.com");
        for (var source : new YamlPropertySourceLoader().load("runtime", new FileSystemResource("src/main/resources/application.yml"))) {
            environment.getPropertySources().addLast(source);
        }
        var mail = Binder.get(environment).bind("spring.mail", Bindable.of(MailProperties.class)).get();
        var properties = new Properties();
        properties.putAll(mail.getProperties());
        assertThat(properties.getProperty("mail.from")).isEqualTo("sender@example.com");
        assertThat(InternetAddress.getLocalAddress(Session.getInstance(properties)).getAddress()).isEqualTo("sender@example.com");
    }
}
