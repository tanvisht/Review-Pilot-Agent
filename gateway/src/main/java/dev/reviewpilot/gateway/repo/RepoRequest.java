package dev.reviewpilot.gateway.repo;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

public record RepoRequest(
        @NotBlank @Pattern(regexp = "[\\w.-]+") @Size(max = 100) String owner,
        @NotBlank @Pattern(regexp = "[\\w.-]+") @Size(max = 100) String name,
        @Size(max = 512) String token,
        boolean writeEnabled) {
}
