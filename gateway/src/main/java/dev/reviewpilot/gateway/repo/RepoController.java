package dev.reviewpilot.gateway.repo;

import dev.reviewpilot.gateway.security.TokenCipher;
import jakarta.validation.Valid;
import java.time.Clock;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/repos")
public class RepoController {

    private final RepoRegistry registry;
    private final TokenCipher cipher;
    private final Clock clock;

    public RepoController(RepoRegistry registry, TokenCipher cipher, Clock clock) {
        this.registry = registry;
        this.cipher = cipher;
        this.clock = clock;
    }

    @GetMapping
    public List<Repository> list() {
        return registry.list();
    }

    @PostMapping
    public ResponseEntity<?> connect(@Valid @RequestBody RepoRequest req) {
        String fullName = req.owner() + "/" + req.name();
        if (registry.findByFullName(fullName).isPresent()) {
            return ResponseEntity.status(HttpStatus.CONFLICT).body(Map.of("status", "already_connected"));
        }
        String ciphertext = null;
        if (req.token() != null && !req.token().isBlank()) {
            if (!cipher.enabled()) {
                return ResponseEntity.badRequest().body(Map.of("status", "encryption_not_configured"));
            }
            ciphertext = cipher.encrypt(req.token().trim());
        }
        Repository repo = new Repository(UUID.randomUUID().toString(), req.owner(), req.name(), ciphertext,
                req.writeEnabled(), clock.instant());
        return ResponseEntity.status(HttpStatus.CREATED).body(registry.save(repo));
    }

    @DeleteMapping("/{id}")
    public ResponseEntity<Void> disconnect(@PathVariable String id) {
        return registry.delete(id) ? ResponseEntity.noContent().build() : ResponseEntity.notFound().build();
    }
}
