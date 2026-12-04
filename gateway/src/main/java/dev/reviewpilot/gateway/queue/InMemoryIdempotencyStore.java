package dev.reviewpilot.gateway.queue;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.concurrent.ConcurrentHashMap;

public final class InMemoryIdempotencyStore implements IdempotencyStore {

    private final ConcurrentHashMap<String, Instant> expiries = new ConcurrentHashMap<>();
    private final Clock clock;

    public InMemoryIdempotencyStore(Clock clock) {
        this.clock = clock;
    }

    @Override
    public boolean markIfFirst(String key, Duration ttl) {
        Instant now = clock.instant();
        boolean[] first = {false};
        expiries.compute(key, (k, existing) -> {
            if (existing == null || !existing.isAfter(now)) {
                first[0] = true;
                return now.plus(ttl);
            }
            return existing;
        });
        if (expiries.size() > 10_000) {
            expiries.entrySet().removeIf(e -> !e.getValue().isAfter(now));
        }
        return first[0];
    }

    @Override
    public void release(String key) {
        expiries.remove(key);
    }
}
