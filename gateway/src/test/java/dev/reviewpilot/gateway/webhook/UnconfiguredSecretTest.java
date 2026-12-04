package dev.reviewpilot.gateway.webhook;

import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.web.servlet.MockMvc;

@SpringBootTest(properties = {"gateway.webhook-secret=", "gateway.store=memory"})
@AutoConfigureMockMvc
class UnconfiguredSecretTest {

    @Autowired
    MockMvc mvc;

    @Test
    void refusesEverythingWithoutASecret() throws Exception {
        mvc.perform(Webhooks.signed("pull_request", "d-1",
                        Webhooks.pullRequest("opened", "acme", "widgets", 1, "abc", false)))
                .andExpect(status().isServiceUnavailable())
                .andExpect(jsonPath("$.status").value("misconfigured"));
    }

    @Test
    void healthIsUp() throws Exception {
        mvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get("/actuator/health"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("UP"));
    }
}
