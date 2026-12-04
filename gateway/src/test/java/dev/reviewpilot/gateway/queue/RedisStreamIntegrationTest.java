package dev.reviewpilot.gateway.queue;

import static dev.reviewpilot.gateway.webhook.Webhooks.pullRequest;
import static dev.reviewpilot.gateway.webhook.Webhooks.signed;
import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import dev.reviewpilot.gateway.webhook.Webhooks;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.data.domain.Range;
import org.springframework.data.redis.connection.stream.MapRecord;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.utility.DockerImageName;

/** End-to-end against a real Redis: XADD to the stream and SET NX idempotency. Skipped without Docker. */
@SpringBootTest(properties = {"gateway.store=redis", "gateway.webhook-secret=" + Webhooks.SECRET})
@AutoConfigureMockMvc
@Testcontainers(disabledWithoutDocker = true)
class RedisStreamIntegrationTest {

    @Container
    static final GenericContainer<?> REDIS =
            new GenericContainer<>(DockerImageName.parse("redis:7-alpine")).withExposedPorts(6379);

    @DynamicPropertySource
    static void redisProps(DynamicPropertyRegistry registry) {
        registry.add("spring.data.redis.url", () -> "redis://" + REDIS.getHost() + ":" + REDIS.getMappedPort(6379));
    }

    @Autowired
    MockMvc mvc;

    @Autowired
    StringRedisTemplate redis;

    @Test
    void enqueuesOntoTheStreamExactlyOncePerDelivery() throws Exception {
        String body = pullRequest("opened", "acme", "widgets", 7, "abc123", false);
        mvc.perform(signed("pull_request", "delivery-redis-1", body))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.status").value("accepted"));
        mvc.perform(signed("pull_request", "delivery-redis-1", body))
                .andExpect(jsonPath("$.status").value("duplicate"));

        List<MapRecord<String, Object, Object>> records = redis.opsForStream().range("review-jobs", Range.unbounded());
        assertThat(records).hasSize(1);
        assertThat(records.get(0).getValue())
                .containsEntry("pr_url", "https://github.com/acme/widgets/pull/7")
                .containsEntry("head_sha", "abc123")
                .containsEntry("delivery_id", "delivery-redis-1");
    }
}
