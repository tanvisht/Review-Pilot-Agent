package dev.reviewpilot.gateway.webhook;

import static dev.reviewpilot.gateway.webhook.Webhooks.pullRequest;
import static dev.reviewpilot.gateway.webhook.Webhooks.signed;
import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import dev.reviewpilot.gateway.queue.InMemoryJobQueue;
import dev.reviewpilot.gateway.queue.ReviewJob;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

@SpringBootTest(properties = {
        "gateway.webhook-secret=" + Webhooks.SECRET,
        "gateway.store=memory",
        "gateway.rate-limit.capacity=3",
        "gateway.rate-limit.refill-per-minute=0"})
@AutoConfigureMockMvc
class WebhookControllerTest {

    @Autowired
    MockMvc mvc;

    @Autowired
    InMemoryJobQueue queue;

    @BeforeEach
    void reset() {
        queue.clear();
    }

    private static String delivery() {
        return UUID.randomUUID().toString();
    }

    @Test
    void acceptsAndEnqueuesOpenedPullRequest() throws Exception {
        String d = delivery();
        mvc.perform(signed("pull_request", d, pullRequest("opened", "acme", "widgets", 7, "abc123", false)))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.status").value("accepted"))
                .andExpect(jsonPath("$.job_id").exists());

        assertThat(queue.jobs()).hasSize(1);
        ReviewJob job = queue.jobs().get(0);
        assertThat(job.repository()).isEqualTo("acme/widgets");
        assertThat(job.prNumber()).isEqualTo(7);
        assertThat(job.headSha()).isEqualTo("abc123");
        assertThat(job.deliveryId()).isEqualTo(d);
        assertThat(job.installationId()).isEqualTo(42L);
        assertThat(job.toFields()).containsEntry("pr_url", "https://github.com/acme/widgets/pull/7");
    }

    @Test
    void rejectsBadSignature() throws Exception {
        mvc.perform(post("/webhooks/github")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(pullRequest("opened", "acme", "widgets", 7, "abc", false))
                        .header("X-GitHub-Event", "pull_request")
                        .header("X-GitHub-Delivery", delivery())
                        .header("X-Hub-Signature-256", "sha256=" + "0".repeat(64)))
                .andExpect(status().isUnauthorized());
        assertThat(queue.jobs()).isEmpty();
    }

    @Test
    void rejectsMissingSignature() throws Exception {
        mvc.perform(post("/webhooks/github")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}")
                        .header("X-GitHub-Event", "pull_request"))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void rejectsBodyTamperedAfterSigning() throws Exception {
        String original = pullRequest("opened", "acme", "widgets", 7, "abc", false);
        String sig = new dev.reviewpilot.gateway.security.SignatureVerifier(Webhooks.SECRET)
                .sign(original.getBytes(java.nio.charset.StandardCharsets.UTF_8));
        mvc.perform(post("/webhooks/github")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(original.replace("widgets", "gadgets"))
                        .header("X-GitHub-Event", "pull_request")
                        .header("X-GitHub-Delivery", delivery())
                        .header("X-Hub-Signature-256", sig))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void answersPing() throws Exception {
        mvc.perform(signed("ping", delivery(), "{\"zen\":\"Keep it logically awesome.\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("pong"));
    }

    @Test
    void ignoresOtherEvents() throws Exception {
        mvc.perform(signed("issues", delivery(), "{\"action\":\"opened\"}"))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.status").value("ignored"));
        assertThat(queue.jobs()).isEmpty();
    }

    @Test
    void ignoresUninterestingActions() throws Exception {
        mvc.perform(signed("pull_request", delivery(), pullRequest("closed", "acme", "widgets", 7, "abc", false)))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.status").value("ignored"));
        mvc.perform(signed("pull_request", delivery(), pullRequest("labeled", "acme", "widgets", 7, "abc", false)))
                .andExpect(jsonPath("$.status").value("ignored"));
        assertThat(queue.jobs()).isEmpty();
    }

    @Test
    void ignoresDrafts() throws Exception {
        mvc.perform(signed("pull_request", delivery(), pullRequest("opened", "acme", "drafts", 1, "abc", true)))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.reason").value("draft"));
        assertThat(queue.jobs()).isEmpty();
    }

    @Test
    void deduplicatesRedeliveries() throws Exception {
        String d = delivery();
        String body = pullRequest("synchronize", "acme", "dedupe", 3, "def456", false);
        mvc.perform(signed("pull_request", d, body)).andExpect(jsonPath("$.status").value("accepted"));
        mvc.perform(signed("pull_request", d, body))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.status").value("duplicate"));
        assertThat(queue.jobs()).hasSize(1);
    }

    @Test
    void rateLimitsPerRepositoryAndReleasesTheDeliveryId() throws Exception {
        for (int i = 0; i < 3; i++) {
            mvc.perform(signed("pull_request", delivery(), pullRequest("synchronize", "acme", "busy", 9, "s" + i, false)))
                    .andExpect(status().isAccepted());
        }
        String limited = delivery();
        String body = pullRequest("synchronize", "acme", "busy", 9, "s3", false);
        mvc.perform(signed("pull_request", limited, body))
                .andExpect(status().isTooManyRequests())
                .andExpect(header().string("Retry-After", "60"));

        // another repository is unaffected
        mvc.perform(signed("pull_request", delivery(), pullRequest("opened", "acme", "quiet", 1, "q", false)))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.status").value("accepted"));

        // the limited delivery was not remembered, so a redelivery is not treated as a duplicate
        mvc.perform(signed("pull_request", limited, body)).andExpect(status().isTooManyRequests());
        assertThat(queue.jobs()).hasSize(4);
    }

    @Test
    void rejectsMalformedPayloads() throws Exception {
        mvc.perform(signed("pull_request", delivery(), "not json"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value("malformed_payload"));
        mvc.perform(signed("pull_request", delivery(), "{\"action\":\"opened\",\"pull_request\":{}}"))
                .andExpect(status().isBadRequest());
    }

    @Test
    void requiresDeliveryId() throws Exception {
        mvc.perform(signed("pull_request", null, pullRequest("opened", "acme", "widgets", 7, "abc", false)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value("missing_delivery_id"));
    }
}
