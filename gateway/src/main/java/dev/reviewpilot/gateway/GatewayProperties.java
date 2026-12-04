package dev.reviewpilot.gateway;

import java.time.Duration;
import java.util.List;
import java.util.Set;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

@ConfigurationProperties(prefix = "gateway")
public record GatewayProperties(
        @DefaultValue("memory") String store,
        String webhookSecret,
        @DefaultValue("review-jobs") String streamKey,
        @DefaultValue("24h") Duration idempotencyTtl,
        @DefaultValue({"opened", "synchronize", "reopened", "ready_for_review"}) Set<String> acceptedActions,
        @DefaultValue("true") boolean skipDrafts,
        @DefaultValue RateLimit rateLimit,
        String encryptionKey,
        @DefaultValue("http://localhost:3000") List<String> corsOrigins) {

    public record RateLimit(@DefaultValue("20") int capacity, @DefaultValue("10") int refillPerMinute) {
    }

    public boolean webhookSecretConfigured() {
        return webhookSecret != null && !webhookSecret.isBlank();
    }
}
