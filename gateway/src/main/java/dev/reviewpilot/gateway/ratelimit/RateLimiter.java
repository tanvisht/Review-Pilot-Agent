package dev.reviewpilot.gateway.ratelimit;

public interface RateLimiter {

    /** Take one permit for {@code key}; false if the caller is over its budget. */
    boolean tryAcquire(String key);
}
