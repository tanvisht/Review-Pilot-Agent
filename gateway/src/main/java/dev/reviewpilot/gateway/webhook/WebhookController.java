package dev.reviewpilot.gateway.webhook;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import dev.reviewpilot.gateway.GatewayProperties;
import dev.reviewpilot.gateway.queue.IdempotencyStore;
import dev.reviewpilot.gateway.queue.JobQueue;
import dev.reviewpilot.gateway.queue.ReviewJob;
import dev.reviewpilot.gateway.ratelimit.RateLimiter;
import dev.reviewpilot.gateway.security.SignatureVerifier;
import java.io.IOException;
import java.time.Clock;
import java.util.Locale;
import java.util.Map;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * GitHub webhook ingress. Acks in milliseconds; all slow work happens in the engine worker.
 *
 * <pre>
 * verify HMAC -> filter event/action -> dedupe delivery id -> per-repo rate limit -> XADD
 * </pre>
 */
@RestController
@RequestMapping("/webhooks")
public class WebhookController {

    private static final Logger log = LoggerFactory.getLogger(WebhookController.class);

    private final GatewayProperties props;
    private final SignatureVerifier verifier;
    private final IdempotencyStore idempotency;
    private final RateLimiter rateLimiter;
    private final JobQueue queue;
    private final ObjectMapper mapper;
    private final Clock clock;

    public WebhookController(GatewayProperties props, SignatureVerifier verifier, IdempotencyStore idempotency,
            RateLimiter rateLimiter, JobQueue queue, ObjectMapper mapper, Clock clock) {
        this.props = props;
        this.verifier = verifier;
        this.idempotency = idempotency;
        this.rateLimiter = rateLimiter;
        this.queue = queue;
        this.mapper = mapper;
        this.clock = clock;
    }

    @PostMapping("/github")
    public ResponseEntity<Map<String, Object>> github(
            @RequestBody(required = false) byte[] body,
            @RequestHeader(value = "X-Hub-Signature-256", required = false) String signature,
            @RequestHeader(value = "X-GitHub-Event", required = false) String event,
            @RequestHeader(value = "X-GitHub-Delivery", required = false) String delivery) {

        if (!verifier.configured()) {
            return respond(HttpStatus.SERVICE_UNAVAILABLE, "misconfigured", "webhook secret is not set");
        }
        byte[] raw = body == null ? new byte[0] : body;
        if (!verifier.isValid(raw, signature)) {
            return respond(HttpStatus.UNAUTHORIZED, "invalid_signature", null);
        }
        if ("ping".equals(event)) {
            return respond(HttpStatus.OK, "pong", null);
        }
        if (!"pull_request".equals(event)) {
            return respond(HttpStatus.ACCEPTED, "ignored", "event " + event);
        }
        if (delivery == null || delivery.isBlank()) {
            return respond(HttpStatus.BAD_REQUEST, "missing_delivery_id", null);
        }

        PullRequestEvent pr;
        try {
            JsonNode root = mapper.readTree(raw);
            if (root == null || !root.isObject()) {
                return respond(HttpStatus.BAD_REQUEST, "malformed_payload", null);
            }
            pr = PullRequestEvent.from(root);
        } catch (IOException e) {
            return respond(HttpStatus.BAD_REQUEST, "malformed_payload", null);
        }
        if (!props.acceptedActions().contains(pr.action().toLowerCase(Locale.ROOT))) {
            return respond(HttpStatus.ACCEPTED, "ignored", "action " + pr.action());
        }
        if (props.skipDrafts() && pr.draft()) {
            return respond(HttpStatus.ACCEPTED, "ignored", "draft");
        }
        if (!pr.complete()) {
            return respond(HttpStatus.BAD_REQUEST, "malformed_payload", "missing repository/number/head sha");
        }

        String idemKey = "delivery:" + delivery;
        if (!idempotency.markIfFirst(idemKey, props.idempotencyTtl())) {
            return respond(HttpStatus.ACCEPTED, "duplicate", null);
        }
        if (!rateLimiter.tryAcquire(pr.repository())) {
            idempotency.release(idemKey);
            return ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS)
                    .header(HttpHeaders.RETRY_AFTER, "60")
                    .body(Map.of("status", "rate_limited"));
        }

        ReviewJob job = new ReviewJob(delivery, pr.owner(), pr.repo(), pr.number(), pr.headSha(), pr.action(),
                pr.installationId(), clock.instant());
        String jobId;
        try {
            jobId = queue.enqueue(job);
        } catch (RuntimeException e) {
            idempotency.release(idemKey);
            log.error("enqueue failed for {}#{}", pr.repository(), pr.number(), e);
            return respond(HttpStatus.SERVICE_UNAVAILABLE, "queue_unavailable", null);
        }
        log.info("queued review {} for {}#{} @ {}", jobId, pr.repository(), pr.number(), pr.headSha());
        return ResponseEntity.accepted().body(Map.of("status", "accepted", "job_id", jobId));
    }

    private static ResponseEntity<Map<String, Object>> respond(HttpStatus status, String code, String reason) {
        Map<String, Object> body = reason == null ? Map.of("status", code) : Map.of("status", code, "reason", reason);
        return ResponseEntity.status(status).body(body);
    }
}
