package dev.reviewpilot.gateway.security;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.Test;

class SignatureVerifierTest {

    private final SignatureVerifier verifier = new SignatureVerifier("It's a Secret to Everybody");
    private final byte[] body = "Hello, World!".getBytes(StandardCharsets.UTF_8);

    @Test
    void matchesGithubDocumentedExample() {
        // Test vector from GitHub's "Validating webhook deliveries" documentation.
        String expected = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17";
        assertThat(verifier.sign(body)).isEqualTo(expected);
        assertThat(verifier.isValid(body, expected)).isTrue();
    }

    @Test
    void acceptsUppercaseHex() {
        String sig = verifier.sign(body);
        assertThat(verifier.isValid(body, "sha256=" + sig.substring(7).toUpperCase())).isTrue();
    }

    @Test
    void rejectsWrongMissingOrMalformedSignatures() {
        String sig = verifier.sign(body);
        assertThat(verifier.isValid("Hello, World?".getBytes(StandardCharsets.UTF_8), sig)).isFalse();
        assertThat(verifier.isValid(body, null)).isFalse();
        assertThat(verifier.isValid(body, sig.substring(7))).isFalse();
        assertThat(verifier.isValid(body, "sha1=" + sig.substring(7))).isFalse();
        assertThat(verifier.isValid(body, "sha256=zz")).isFalse();
        assertThat(verifier.isValid(body, "sha256=abc")).isFalse();
        assertThat(verifier.isValid(body, sig.substring(0, sig.length() - 2))).isFalse();
    }

    @Test
    void unconfiguredVerifierRejectsEverything() {
        SignatureVerifier empty = new SignatureVerifier("");
        assertThat(empty.configured()).isFalse();
        assertThat(empty.isValid(body, verifier.sign(body))).isFalse();
        assertThat(new SignatureVerifier(null).configured()).isFalse();
    }
}
