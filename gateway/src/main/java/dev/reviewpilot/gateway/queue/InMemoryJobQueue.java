package dev.reviewpilot.gateway.queue;

import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicLong;

public final class InMemoryJobQueue implements JobQueue {

    private final List<ReviewJob> jobs = new CopyOnWriteArrayList<>();
    private final AtomicLong seq = new AtomicLong();

    @Override
    public String enqueue(ReviewJob job) {
        jobs.add(job);
        return "mem-" + seq.incrementAndGet();
    }

    public List<ReviewJob> jobs() {
        return List.copyOf(jobs);
    }

    public void clear() {
        jobs.clear();
    }
}
