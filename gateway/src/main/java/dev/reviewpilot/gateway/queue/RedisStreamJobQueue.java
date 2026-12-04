package dev.reviewpilot.gateway.queue;

import org.springframework.data.redis.connection.stream.RecordId;
import org.springframework.data.redis.core.StringRedisTemplate;

/** {@code XADD review-jobs * field value ...}; the engine worker consumes it with XREADGROUP. */
public final class RedisStreamJobQueue implements JobQueue {

    private final StringRedisTemplate redis;
    private final String streamKey;

    public RedisStreamJobQueue(StringRedisTemplate redis, String streamKey) {
        this.redis = redis;
        this.streamKey = streamKey;
    }

    @Override
    public String enqueue(ReviewJob job) {
        RecordId id = redis.opsForStream().add(streamKey, job.toFields());
        if (id == null) {
            throw new IllegalStateException("XADD returned no id");
        }
        return id.getValue();
    }
}
