package dev.reviewpilot.gateway.webhook;

import com.fasterxml.jackson.databind.JsonNode;

/** The handful of {@code pull_request} webhook fields the gateway needs. */
public record PullRequestEvent(
        String action,
        String owner,
        String repo,
        int number,
        String headSha,
        boolean draft,
        Long installationId) {

    public static PullRequestEvent from(JsonNode root) {
        JsonNode pr = root.path("pull_request");
        JsonNode repository = root.path("repository");
        JsonNode installation = root.path("installation").path("id");
        return new PullRequestEvent(
                root.path("action").asText(""),
                repository.path("owner").path("login").asText(""),
                repository.path("name").asText(""),
                pr.path("number").asInt(root.path("number").asInt(0)),
                pr.path("head").path("sha").asText(""),
                pr.path("draft").asBoolean(false),
                installation.isNumber() ? installation.asLong() : null);
    }

    public boolean complete() {
        return !owner.isBlank() && !repo.isBlank() && number > 0 && !headSha.isBlank();
    }

    public String repository() {
        return owner + "/" + repo;
    }
}
