package dev.reviewpilot.gateway.queue;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;

/** A review request as placed on the {@code review-jobs} stream. Field names are the wire contract with the engine worker. */
public record ReviewJob(
        String deliveryId,
        String owner,
        String repo,
        int prNumber,
        String headSha,
        String action,
        Long installationId,
        Instant receivedAt) {

    public String repository() {
        return owner + "/" + repo;
    }

    public String prUrl() {
        return "https://github.com/" + owner + "/" + repo + "/pull/" + prNumber;
    }

    public Map<String, String> toFields() {
        Map<String, String> fields = new LinkedHashMap<>();
        fields.put("delivery_id", deliveryId);
        fields.put("repository", repository());
        fields.put("pr_number", Integer.toString(prNumber));
        fields.put("pr_url", prUrl());
        fields.put("head_sha", headSha);
        fields.put("action", action);
        if (installationId != null) {
            fields.put("installation_id", Long.toString(installationId));
        }
        fields.put("received_at", receivedAt.toString());
        return fields;
    }
}
