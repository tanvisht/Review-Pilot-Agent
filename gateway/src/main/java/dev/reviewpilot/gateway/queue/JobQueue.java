package dev.reviewpilot.gateway.queue;

public interface JobQueue {

    /** Enqueue a job and return its queue id. */
    String enqueue(ReviewJob job);
}
