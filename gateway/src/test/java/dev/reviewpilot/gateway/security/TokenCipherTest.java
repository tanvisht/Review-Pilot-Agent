package dev.reviewpilot.gateway.security;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.Base64;
import org.junit.jupiter.api.Test;

class TokenCipherTest {

    private static final String KEY = Base64.getEncoder().encodeToString(new byte[32]);

    @Test
    void roundTripsAndUsesAFreshIvEachTime() {
        TokenCipher c = TokenCipher.fromBase64Key(KEY);
        String a = c.encrypt("github_pat_example");
        String b = c.encrypt("github_pat_example");
        assertThat(a).isNotEqualTo(b).doesNotContain("github_pat_example");
        assertThat(c.decrypt(a)).isEqualTo("github_pat_example");
        assertThat(c.decrypt(b)).isEqualTo("github_pat_example");
    }

    @Test
    void detectsTampering() {
        TokenCipher c = TokenCipher.fromBase64Key(KEY);
        byte[] raw = Base64.getDecoder().decode(c.encrypt("secret"));
        raw[raw.length - 1] ^= 1;
        String tampered = Base64.getEncoder().encodeToString(raw);
        assertThatThrownBy(() -> c.decrypt(tampered)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void rejectsWrongKeyLength() {
        String shortKey = Base64.getEncoder().encodeToString(new byte[16]);
        assertThatThrownBy(() -> TokenCipher.fromBase64Key(shortKey)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void disabledWithoutKey() {
        TokenCipher c = TokenCipher.fromBase64Key("");
        assertThat(c.enabled()).isFalse();
        assertThatThrownBy(() -> c.encrypt("x")).isInstanceOf(IllegalStateException.class);
    }
}
