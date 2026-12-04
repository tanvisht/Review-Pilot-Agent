package dev.reviewpilot.gateway;

import dev.reviewpilot.gateway.queue.InMemoryIdempotencyStore;
import dev.reviewpilot.gateway.queue.InMemoryJobQueue;
import dev.reviewpilot.gateway.queue.RedisIdempotencyStore;
import dev.reviewpilot.gateway.queue.RedisStreamJobQueue;
import dev.reviewpilot.gateway.ratelimit.RateLimiter;
import dev.reviewpilot.gateway.ratelimit.TokenBucketRateLimiter;
import dev.reviewpilot.gateway.security.SignatureVerifier;
import dev.reviewpilot.gateway.security.TokenCipher;
import java.time.Clock;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.web.servlet.config.annotation.CorsRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

@Configuration
public class GatewayConfig {

    @Bean
    SignatureVerifier signatureVerifier(GatewayProperties props) {
        return new SignatureVerifier(props.webhookSecret());
    }

    @Bean
    RateLimiter rateLimiter(GatewayProperties props) {
        return new TokenBucketRateLimiter(props.rateLimit().capacity(), props.rateLimit().refillPerMinute(),
                System::nanoTime);
    }

    @Bean
    TokenCipher tokenCipher(GatewayProperties props) {
        return TokenCipher.fromBase64Key(props.encryptionKey());
    }

    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }

    @Bean
    @ConditionalOnProperty(name = "gateway.store", havingValue = "memory", matchIfMissing = true)
    InMemoryIdempotencyStore inMemoryIdempotencyStore(Clock clock) {
        return new InMemoryIdempotencyStore(clock);
    }

    @Bean
    @ConditionalOnProperty(name = "gateway.store", havingValue = "memory", matchIfMissing = true)
    InMemoryJobQueue inMemoryJobQueue() {
        return new InMemoryJobQueue();
    }

    @Bean
    @ConditionalOnProperty(name = "gateway.store", havingValue = "redis")
    RedisIdempotencyStore redisIdempotencyStore(StringRedisTemplate redis) {
        return new RedisIdempotencyStore(redis);
    }

    @Bean
    @ConditionalOnProperty(name = "gateway.store", havingValue = "redis")
    RedisStreamJobQueue redisStreamJobQueue(StringRedisTemplate redis, GatewayProperties props) {
        return new RedisStreamJobQueue(redis, props.streamKey());
    }

    @Bean
    WebMvcConfigurer corsConfigurer(GatewayProperties props) {
        return new WebMvcConfigurer() {
            @Override
            public void addCorsMappings(CorsRegistry registry) {
                registry.addMapping("/api/**")
                        .allowedOrigins(props.corsOrigins().toArray(String[]::new))
                        .allowedMethods("GET", "POST", "DELETE");
            }
        };
    }
}
