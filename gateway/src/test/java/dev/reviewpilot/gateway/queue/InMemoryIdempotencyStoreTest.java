package dev.reviewpilot.gateway.queue;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;

class InMemoryIdempotencyStoreTest {

    private final AtomicReference<Instant> now = new AtomicReference<>(Instant.parse("2026-01-01T00:00:00Z"));

    private final Clock clock = new Clock() {
        @Override
        public ZoneOffset getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(java.time.ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            return now.get();
        }
    };

    @Test
    void firstCallWinsUntilTtlExpires() {
        InMemoryIdempotencyStore store = new InMemoryIdempotencyStore(clock);
        assertThat(store.markIfFirst("d1", Duration.ofHours(24))).isTrue();
        assertThat(store.markIfFirst("d1", Duration.ofHours(24))).isFalse();
        assertThat(store.markIfFirst("d2", Duration.ofHours(24))).isTrue();

        now.set(now.get().plus(Duration.ofHours(25)));
        assertThat(store.markIfFirst("d1", Duration.ofHours(24))).isTrue();
    }

    @Test
    void releaseForgetsAKey() {
        InMemoryIdempotencyStore store = new InMemoryIdempotencyStore(clock);
        assertThat(store.markIfFirst("d1", Duration.ofMinutes(1))).isTrue();
        store.release("d1");
        assertThat(store.markIfFirst("d1", Duration.ofMinutes(1))).isTrue();
    }
}
