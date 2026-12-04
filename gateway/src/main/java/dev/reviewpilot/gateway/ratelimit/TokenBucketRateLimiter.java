package dev.reviewpilot.gateway.ratelimit;

import java.util.concurrent.ConcurrentHashMap;
import java.util.function.LongSupplier;

/**
 * Per-key token bucket. Single-instance by design: the gateway is the only webhook ingress, and the
 * queue behind it is the shared, durable part. A multi-instance deployment would move this to Redis.
 */
public final class TokenBucketRateLimiter implements RateLimiter {

    private static final double NANOS_PER_MINUTE = 60_000_000_000d;

    private final int capacity;
    private final double refillPerNano;
    private final LongSupplier nanoTime;
    private final ConcurrentHashMap<String, Bucket> buckets = new ConcurrentHashMap<>();

    public TokenBucketRateLimiter(int capacity, int refillPerMinute, LongSupplier nanoTime) {
        if (capacity < 1 || refillPerMinute < 0) {
            throw new IllegalArgumentException("capacity must be >= 1 and refill >= 0");
        }
        this.capacity = capacity;
        this.refillPerNano = refillPerMinute / NANOS_PER_MINUTE;
        this.nanoTime = nanoTime;
    }

    @Override
    public boolean tryAcquire(String key) {
        Bucket bucket = buckets.computeIfAbsent(key, k -> new Bucket(capacity, nanoTime.getAsLong()));
        synchronized (bucket) {
            long now = nanoTime.getAsLong();
            bucket.tokens = Math.min(capacity, bucket.tokens + (now - bucket.lastRefill) * refillPerNano);
            bucket.lastRefill = now;
            if (bucket.tokens >= 1d) {
                bucket.tokens -= 1d;
                return true;
            }
            return false;
        }
    }

    private static final class Bucket {
        private double tokens;
        private long lastRefill;

        private Bucket(double tokens, long lastRefill) {
            this.tokens = tokens;
            this.lastRefill = lastRefill;
        }
    }
}
