package dev.reviewpilot.gateway.ratelimit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.concurrent.atomic.AtomicLong;
import org.junit.jupiter.api.Test;

class TokenBucketRateLimiterTest {

    private final AtomicLong now = new AtomicLong();

    @Test
    void allowsBurstUpToCapacityThenRefills() {
        TokenBucketRateLimiter rl = new TokenBucketRateLimiter(2, 60, now::get); // 1 token / second
        assertThat(rl.tryAcquire("a")).isTrue();
        assertThat(rl.tryAcquire("a")).isTrue();
        assertThat(rl.tryAcquire("a")).isFalse();

        now.addAndGet(500_000_000L); // half a second: not yet a whole token
        assertThat(rl.tryAcquire("a")).isFalse();
        now.addAndGet(600_000_000L);
        assertThat(rl.tryAcquire("a")).isTrue();
        assertThat(rl.tryAcquire("a")).isFalse();
    }

    @Test
    void neverExceedsCapacityAfterLongIdle() {
        TokenBucketRateLimiter rl = new TokenBucketRateLimiter(2, 60, now::get);
        now.addAndGet(3_600_000_000_000L);
        assertThat(rl.tryAcquire("a")).isTrue();
        assertThat(rl.tryAcquire("a")).isTrue();
        assertThat(rl.tryAcquire("a")).isFalse();
    }

    @Test
    void bucketsAreIndependentPerKey() {
        TokenBucketRateLimiter rl = new TokenBucketRateLimiter(1, 0, now::get);
        assertThat(rl.tryAcquire("a")).isTrue();
        assertThat(rl.tryAcquire("a")).isFalse();
        assertThat(rl.tryAcquire("b")).isTrue();
    }

    @Test
    void validatesArguments() {
        assertThatThrownBy(() -> new TokenBucketRateLimiter(0, 1, now::get)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new TokenBucketRateLimiter(1, -1, now::get)).isInstanceOf(IllegalArgumentException.class);
    }
}
