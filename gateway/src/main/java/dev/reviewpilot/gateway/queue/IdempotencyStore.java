package dev.reviewpilot.gateway.queue;

import java.time.Duration;

public interface IdempotencyStore {

    /** Atomically record {@code key}; true only for the first caller within {@code ttl}. */
    boolean markIfFirst(String key, Duration ttl);

    /** Forget {@code key} so a later redelivery is processed (used when the request was not accepted). */
    void release(String key);
}
