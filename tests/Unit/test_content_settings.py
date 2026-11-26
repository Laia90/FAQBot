"""Unit-Tests für content_settings (Konfigurationsauflösung)."""

from app.config.content_settings import ContentConfig, effective_embedding_instruction


def _settings(env_value: str):
    class S:
        EMBEDDING_QUERY_INSTRUCTION = env_value

    return S()


def _cfg(yaml_value: str) -> ContentConfig:
    return ContentConfig(embedding_query_instruction=yaml_value)


def test_env_overrides_yaml():
    assert effective_embedding_instruction(_cfg("de"), _settings("en")) == "en"


def test_empty_env_falls_back_to_yaml():
    assert effective_embedding_instruction(_cfg("de"), _settings("")) == "de"


def test_both_empty_means_off():
    assert effective_embedding_instruction(_cfg(""), _settings("")) == ""


def test_off_sentinel_beats_yaml(monkeypatch):
    # Sicherstellen, dass der Sentinel nicht case-sensitiv ist/Whitespace trägt.
    assert effective_embedding_instruction(_cfg("de"), _settings("  OFF ")) == ""
