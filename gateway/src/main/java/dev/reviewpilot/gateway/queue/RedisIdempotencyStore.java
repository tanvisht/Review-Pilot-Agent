package dev.reviewpilot.gateway.queue;

import java.time.Duration;
import org.springframework.data.redis.core.StringRedisTemplate;

/** {@code SET key 1 NX EX ttl}: atomic across gateway instances. */
public final class RedisIdempotencyStore implements IdempotencyStore {

    private static final String PREFIX = "gw:idem:";

    private final StringRedisTemplate redis;

    public RedisIdempotencyStore(StringRedisTemplate redis) {
        this.redis = redis;
    }

    @Override
    public boolean markIfFirst(String key, Duration ttl) {
        return Boolean.TRUE.equals(redis.opsForValue().setIfAbsent(PREFIX + key, "1", ttl));
    }

    @Override
    public void release(String key) {
        redis.delete(PREFIX + key);
    }
}
