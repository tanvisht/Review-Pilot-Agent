from review_pilot.settings import Settings


def test_blank_provider_falls_back_to_key_detection(monkeypatch):
    # docker compose passes unset variables through as empty strings
    monkeypatch.setenv("LLM_PROVIDER", "  ")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert Settings.from_env().llm_provider == "heuristic"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert Settings.from_env().llm_provider == "anthropic"


def test_explicit_provider_wins(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert Settings.from_env().llm_provider == "openai"
