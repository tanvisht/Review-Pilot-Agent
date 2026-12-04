package dev.reviewpilot.gateway.webhook;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;

import dev.reviewpilot.gateway.security.SignatureVerifier;
import java.nio.charset.StandardCharsets;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;

/** Builds signed webhook requests for tests. */
public final class Webhooks {

    public static final String SECRET = "test-secret";

    private Webhooks() {
    }

    public static String pullRequest(String action, String owner, String repo, int number, String sha, boolean draft) {
        return """
                {"action":"%s","number":%d,
                 "pull_request":{"number":%d,"draft":%s,"head":{"sha":"%s"},"base":{"sha":"base"}},
                 "repository":{"name":"%s","full_name":"%s/%s","owner":{"login":"%s"}},
                 "installation":{"id":42}}
                """.formatted(action, number, number, draft, sha, repo, owner, repo, owner);
    }

    public static MockHttpServletRequestBuilder signed(String event, String delivery, String body) {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        MockHttpServletRequestBuilder req = post("/webhooks/github")
                .contentType(MediaType.APPLICATION_JSON)
                .content(bytes)
                .header("X-GitHub-Event", event)
                .header("X-Hub-Signature-256", new SignatureVerifier(SECRET).sign(bytes));
        return delivery == null ? req : req.header("X-GitHub-Delivery", delivery);
    }
}
