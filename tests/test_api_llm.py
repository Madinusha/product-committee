"""Тесты внешних API LLM (NLP-2026): OpenAI-совместимый и Anthropic.

HTTP мокается respx'ом - никаких реальных вызовов и ключей.
"""
import pytest

from backend.core.exceptions import EngineUnavailableError


async def test_openai_compatible_generate_ok(respx_mock, monkeypatch):
    from backend.core.config import get_settings
    from backend.utils.api_llm import openai_compatible_generate

    monkeypatch.setattr(get_settings(), "LLM_API_KEY", "test-key", raising=False)
    route = respx_mock.post("https://api.openai.com/v1/chat/completions").respond(
        json={"choices": [{"message": {"content": "решение готово"}}]}
    )
    out = await openai_compatible_generate("ситуация", system="ты аналитик")
    assert out == "решение готово"
    sent = route.calls.last.request.read()
    assert b"seed" in sent  # детерминизм передаётся


async def test_openai_generate_without_key_raises(monkeypatch):
    from backend.utils.api_llm import openai_compatible_generate

    with pytest.raises(EngineUnavailableError):
        await openai_compatible_generate("ситуация")


async def test_openai_generate_http_error_wrapped(respx_mock, monkeypatch):
    from backend.core.config import get_settings
    from backend.utils.api_llm import openai_compatible_generate

    monkeypatch.setattr(get_settings(), "LLM_API_KEY", "k", raising=False)
    respx_mock.post("https://api.openai.com/v1/chat/completions").respond(status_code=429)
    with pytest.raises(EngineUnavailableError):
        await openai_compatible_generate("ситуация")


async def test_anthropic_generate_ok(respx_mock, monkeypatch):
    from backend.core.config import get_settings
    from backend.utils.api_llm import anthropic_generate

    monkeypatch.setattr(get_settings(), "ANTHROPIC_API_KEY", "sk-ant", raising=False)
    respx_mock.post("https://api.anthropic.com/v1/messages").respond(
        json={"content": [{"type": "text", "text": "вердикт: 7"}]}
    )
    out = await anthropic_generate("решение", system="ты критик")
    assert out == "вердикт: 7"


async def test_agent_engine_openai_routing(respx_mock, monkeypatch):
    """engine=openai уходит в API, а не в Ollama/HF (NLP-2026: несколько моделей)."""
    from backend.agents.critic import Critic
    from backend.core.config import get_settings

    monkeypatch.setattr(get_settings(), "LLM_API_KEY", "k", raising=False)
    monkeypatch.setattr(get_settings(), "LLM_API_BASE", "https://fake.api/v1", raising=False)
    respx_mock.post("https://fake.api/v1/chat/completions").respond(
        json={"choices": [{"message": {"content": "из API"}}]}
    )
    agent = Critic(engine="openai")  # конкретный агент: Agent - ABC
    state = {}
    out = await agent._call_llm("промпт", system="sys")
    assert out == "из API"
    agent.mark_engine_state(state)
    assert state["engine_used"] == "openai"
    assert state["engine_fallback"] is False


def test_unknown_engine_rejected():
    from backend.agents.critic import Critic

    with pytest.raises(ValueError, match="Неизвестный движок"):
        Critic(engine="gpt-telegram")
