package dev.reviewpilot.gateway.repo;

import com.fasterxml.jackson.annotation.JsonIgnore;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;

/** A connected repository. The token is held only as AES-GCM ciphertext and never serialised. */
public record Repository(
        String id,
        String owner,
        String name,
        @JsonIgnore String tokenCiphertext,
        boolean writeEnabled,
        Instant createdAt) {

    @JsonProperty("hasToken")
    public boolean hasToken() {
        return tokenCiphertext != null;
    }

    public String fullName() {
        return owner + "/" + name;
    }
}
