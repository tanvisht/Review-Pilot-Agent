package dev.reviewpilot.gateway.repo;

import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.stereotype.Component;

/** In-process registry. The README data model moves this to Postgres; the controller does not change. */
@Component
public class RepoRegistry {

    private final ConcurrentHashMap<String, Repository> byId = new ConcurrentHashMap<>();

    public Optional<Repository> findByFullName(String fullName) {
        String wanted = fullName.toLowerCase(Locale.ROOT);
        return byId.values().stream().filter(r -> r.fullName().toLowerCase(Locale.ROOT).equals(wanted)).findFirst();
    }

    public Repository save(Repository repo) {
        byId.put(repo.id(), repo);
        return repo;
    }

    public List<Repository> list() {
        return byId.values().stream().sorted(Comparator.comparing(Repository::createdAt)).toList();
    }

    public boolean delete(String id) {
        return byId.remove(id) != null;
    }
}
