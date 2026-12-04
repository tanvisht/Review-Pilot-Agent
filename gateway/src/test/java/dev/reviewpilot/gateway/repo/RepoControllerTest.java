package dev.reviewpilot.gateway.repo;

import static org.hamcrest.Matchers.hasSize;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.hamcrest.Matchers;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.web.servlet.MockMvc;

@SpringBootTest(properties = {
        "gateway.store=memory",
        "gateway.webhook-secret=x",
        "gateway.encryption-key=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="})
@AutoConfigureMockMvc
@DirtiesContext
class RepoControllerTest {

    @Autowired
    MockMvc mvc;

    @Autowired
    ObjectMapper mapper;

    @Test
    void connectListAndDisconnectWithoutLeakingTheToken() throws Exception {
        String created = mvc.perform(post("/api/repos")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"owner\":\"acme\",\"name\":\"widgets\",\"token\":\"github_pat_SECRET\",\"writeEnabled\":true}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.owner").value("acme"))
                .andExpect(jsonPath("$.hasToken").value(true))
                .andExpect(jsonPath("$.writeEnabled").value(true))
                .andExpect(jsonPath("$.tokenCiphertext").doesNotExist())
                .andExpect(content().string(Matchers.not(Matchers.containsString("github_pat_SECRET"))))
                .andReturn().getResponse().getContentAsString();
        JsonNode node = mapper.readTree(created);
        String id = node.get("id").asText();

        mvc.perform(post("/api/repos")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"owner\":\"ACME\",\"name\":\"Widgets\"}"))
                .andExpect(status().isConflict());

        mvc.perform(get("/api/repos"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$", hasSize(1)))
                .andExpect(content().string(Matchers.not(Matchers.containsString("github_pat_SECRET"))));

        mvc.perform(delete("/api/repos/" + id)).andExpect(status().isNoContent());
        mvc.perform(delete("/api/repos/" + id)).andExpect(status().isNotFound());
        mvc.perform(get("/api/repos")).andExpect(jsonPath("$", hasSize(0)));
    }

    @Test
    void validatesOwnerAndName() throws Exception {
        mvc.perform(post("/api/repos")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"owner\":\"acme/evil\",\"name\":\"\"}"))
                .andExpect(status().isBadRequest());
    }
}
