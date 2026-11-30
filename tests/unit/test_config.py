import pytest

from secqa.config import AppConfig, Settings, load_config


@pytest.mark.unit
def test_committed_config_matches_the_brief_defaults():
    assert load_config("config.yaml") == AppConfig()


@pytest.mark.unit
def test_missing_keys_fall_back_to_defaults(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("retrieval:\n  per_company: false\n", encoding="utf-8")
    config = load_config(cfg)
    assert config.retrieval.per_company is False
    assert config.retrieval.k_single == 6


@pytest.mark.unit
def test_settings_defaults_are_safe(monkeypatch):
    for key in ("LLM_MODE", "VISITOR_DAILY_CAP", "MAX_QUESTION_CHARS", "SEC_USER_AGENT"):
        monkeypatch.delenv(key, raising=False)
    settings = Settings(_env_file=None)
    assert settings.llm_mode == "replay"  # never calls a model unless asked to
    assert settings.visitor_daily_cap == 20 and settings.max_question_chars == 500
    assert settings.sec_user_agent == ""
