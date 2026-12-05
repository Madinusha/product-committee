"""Трассировка решений и беседа команды (NLP-2026): журнал, /chat, feedback HITL.

LLM и драматизация мокаются - проверяются контракты, а не генерация.
"""
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from backend.agents import Agent
from backend.core.exceptions import PipelineError
from backend.eval.dramatize import (
    DEFAULT_PERSONAS,
    discussion_log,
    normalize_chat,
    parse_chat,
)
from backend.eval.trace import trace_llm_calls
from backend.services.cache import DecisionCacheManager
from tests.conftest import make_llm_mock

SITUATION = "Отток 8 процентов, цель 5 процентов, срок один месяц"
DRAFT = "Снизить отток с 8% до 5% за 1 месяц (отвечает PM): retention +2.5 п.п."
CRITIC = (
    '{"justification": 9, "feasibility": 8, "risks": 7, "terminology": 9, '
    '"overall_score": 8.0, "suggestions": []}'
)
ADMIN = {"email": "admin@example.com", "username": "admin", "password": "Password1"}


async def _headers(client, email: str) -> dict[str, str]:
    token = (await client.post("/auth/login", json={
        "email": email, "password": "Password1",
    })).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def _admin(client) -> dict[str, str]:
    await client.post("/auth/register", json=ADMIN)
    return await _headers(client, ADMIN["email"])


async def _stub_retriever(monkeypatch):
    from backend.api.routes import decide as decide_module
    from backend.core.state import StateKeys

    class StubRetriever:
        async def fill_context(self, session, state, *, hybrid=True):
            state[StateKeys.RETRIEVAL_BACKEND] = "none"
            return state

    monkeypatch.setattr(decide_module, "get_retriever", lambda: StubRetriever())


async def _decide(client, monkeypatch) -> int:
    """Прогонить решение с моком LLM; вернуть id записи в журнале."""
    monkeypatch.setattr(Agent, "_call_llm", make_llm_mock({"analyst": DRAFT, "critic": CRITIC}))
    await _stub_retriever(monkeypatch)
    headers = await _admin(client)
    assert (await client.post("/decide", json={"situation": SITUATION}, headers=headers)).status_code == 200
    journal = await client.get("/admin/decisions", headers=headers)
    return journal.json()["entries"][0]["id"]


# --- контекст-менеджер трассировки ---

async def test_trace_records_llm_calls(monkeypatch):
    monkeypatch.setattr(Agent, "_call_llm", make_llm_mock({"critic": CRITIC}))
    from backend.agents.critic import Critic

    async with trace_llm_calls() as calls:
        assert await Critic()._call_llm("промпт", system="системный") == CRITIC
    assert calls == [{"agent": "critic", "system": "системный",
                      "prompt": "промпт", "response": CRITIC}]


async def test_trace_patch_restored_after_failure(monkeypatch):
    monkeypatch.setattr(Agent, "_call_llm", make_llm_mock({}))
    original = Agent._call_llm

    with pytest.raises(RuntimeError):
        async with trace_llm_calls():
            raise RuntimeError("сбой внутри блока")
    assert Agent._call_llm is original  # патч снят даже при исключении


# --- журнал и трейс ---

async def test_decide_saves_trace_and_journal_shows_it(client, monkeypatch):
    await _decide(client, monkeypatch)
    journal = await client.get("/admin/decisions", headers=await _admin(client))
    entry = journal.json()["entries"][0]
    assert entry["has_trace"] is True
    assert entry["situation"] == SITUATION


async def test_journal_requires_admin(client):
    await client.post("/auth/register", json=ADMIN)  # первый пользователь - admin
    await client.post("/auth/register", json={
        "email": "plain@example.com", "username": "plain", "password": "Password1",
    })
    response = await client.get("/admin/decisions", headers=await _headers(client, "plain@example.com"))
    assert response.status_code == 403


# --- беседа по сохранённому решению ---

async def test_chat_from_cached_decision_returns_docs_and_lines(client, monkeypatch):
    cache_id = await _decide(client, monkeypatch)
    dramatize = AsyncMock(return_value=[
        {"name": "Аналитик", "text": "Набросал черновик."},
        {"name": "Аналитик", "text": "[прикрепил документ: Черновик решения]"},
    ])
    with patch("backend.api.routes.chat.dramatize", dramatize):
        response = await client.post("/chat", json={"cache_id": cache_id})
    assert response.status_code == 200
    body = response.json()
    assert body["documents"]["Черновик решения"] == DRAFT  # дословно из трейса
    assert body["documents"]["Итоговое решение"].startswith("Снизить отток")
    assert body["situation"] == SITUATION
    assert len(body["messages"]) == 2


async def test_chat_passes_custom_personas_and_facts(client, monkeypatch):
    cache_id = await _decide(client, monkeypatch)
    dramatize = AsyncMock(return_value=[])
    personas = [{"имя": "Марат", "agent": "supervisor", "style": "говорит коротко"}]
    with patch("backend.api.routes.chat.dramatize", dramatize) as mock:
        response = await client.post("/chat", json={"cache_id": cache_id, "personas": personas})
    assert response.status_code == 200
    facts, passed = mock.call_args.args[:2]
    assert passed == personas
    assert facts["черновик_аналитика"] == DRAFT
    # в беседу попадают только документы, реально существующие в трейсе
    assert mock.call_args.args[2] == {"Черновик решения", "Вердикт ревью", "Итоговое решение"}


async def test_chat_without_named_personas_400(client, monkeypatch):
    cache_id = await _decide(client, monkeypatch)
    response = await client.post("/chat", json={"cache_id": cache_id, "personas": [{"имя": ""}]})
    assert response.status_code == 400


async def test_chat_for_traceless_decision_404(client, db_session_factory):
    async with db_session_factory() as session:
        await DecisionCacheManager().save(
            session, situation=SITUATION, domain="general", decision="старое решение",
        )
    headers = await _admin(client)
    entry = (await client.get("/admin/decisions", headers=headers)).json()["entries"][0]
    assert entry["has_trace"] is False
    response = await client.post("/chat", json={"cache_id": entry["id"]})
    assert response.status_code == 404


async def test_chat_without_source_400(client):
    response = await client.post("/chat", json={})
    assert response.status_code == 400


async def test_chat_personas_endpoint_lists_committee(client):
    names = [p["имя"] for p in (await client.get("/chat/personas")).json()]
    assert names == ["Супервайзер", "Аналитик", "Валидатор", "Критик", "Редактор"]


# --- трассировка не меняет коды ошибок /decide ---

async def test_decide_pipeline_error_is_still_503(client, monkeypatch):
    from backend.api.routes import decide as decide_module

    async def broken(*args, **kwargs):
        return None, PipelineError("retrieval не подключён")

    monkeypatch.setattr(decide_module, "safe_perform_decision", broken)
    response = await client.post("/decide", json={"situation": SITUATION}, headers=await _admin(client))
    assert response.status_code == 503


async def test_decide_unknown_mode_is_still_400(client):
    response = await client.post(
        "/decide", json={"situation": SITUATION, "mode": "нет-такого"}, headers=await _admin(client),
    )
    assert response.status_code == 400


# --- обратная связь HITL ---

async def test_hitl_decisions_keep_reviewer_comment(client):
    headers = await _admin(client)
    first = (await client.post("/hitl", json={
        "situation": SITUATION, "decision": "первое решение", "domain": "b2b_saas",
    }, headers=headers)).json()["id"]
    second = (await client.post("/hitl", json={
        "situation": SITUATION + " и ещё", "decision": "второе решение", "domain": "b2b_saas",
    }, headers=headers)).json()["id"]

    approved = await client.post(f"/hitl/{first}/approve", headers=headers,
                                 json={"comment": "Согласен, но сроки уточнить"})
    assert approved.status_code == 200
    rejected = await client.post(f"/hitl/{second}/reject", headers=headers,
                                 json={"comment": "Нет ответственного"})
    assert rejected.status_code == 200

    history = {e["id"]: e for e in
               (await client.get("/hitl/history", headers=headers)).json()["entries"]}
    assert history[first]["comment"] == "Согласен, но сроки уточнить"
    assert history[second]["comment"] == "Нет ответственного"
    assert history[second]["status"] == "rejected"


async def test_hitl_approve_with_edited_text_saves_edited_version(client, db_session_factory):
    from sqlalchemy import select

    from backend.data.importers import case_id
    from backend.db.models import DecisionMemory

    headers = await _admin(client)
    entry_id = (await client.post("/hitl", json={
        "situation": SITUATION, "decision": "исходный текст решения", "domain": "b2b_saas",
    }, headers=headers)).json()["id"]
    response = await client.post(f"/hitl/{entry_id}/approve", headers=headers,
                                 json={"decision_text": "исправленный текст решения"})
    assert response.json()["memory_case_created"] is True

    async with db_session_factory() as session:
        memory_id = case_id(SITUATION, "исправленный текст решения")
        assert (await session.execute(
            select(DecisionMemory.id).where(DecisionMemory.id == memory_id)
        )).scalar_one_or_none() is not None


# --- нормализация речи: регрессия на РЕАЛЬНОМ выводе qwen2.5:7b ---

RAW_MODEL_OUTPUT = """Супервайзер: Доли отказов в платежах выросли с 2% до 4.5%, пользователи жалуются на новые правила 3-D Secure. Команда из 3 человек, нужно вернуть отказы к 2%.
Аналитик: Черновик сгенерирован (engine=ollama). Набросал черновик, поглядите:
[прикрепил документ: Черновик решения]
Валидатор: 2 нарушений. Термин глоссария «MAU» не использован в решении, термин глоссария «Velocity» не использован в решении.
Критик: обоснованность 8 из 10, реализуемость 7, риски 6, терминология 9 - итого 7. Уточните сроки и ресурсы.
Редактор: ОК, сейчас поправлю.
Супервайзер: Запуск (use_critic=True, use_editor=True).
Валидатор: 2 нарушений.
Критик: overall=8.0, замечаний: 2. Согласен с валидатором, добавьте конкретные метрики для каждого шага.
Аналитик: Внес изменения по замечаниям. Вот новая версия.
[прикрепил документ: Доработанное решение]
Валидатор: 0 нарушений.
Супервайзер: Стоп, бюджет исчерпан, итерации 1. Вот финальное решение:
[прикрепил документ: Итоговое решение]
Аналитик: О, обоснованность 8 - сильно, сроки?
Критик: Реализуемость 7, риски 6, тут всё логично. + к общей оценке.
Валидатор: Глоссарий соблюден, всё отлично.
Супервайзер: Принято. Спасибо, команда."""

ALL_DOCS = {"Черновик решения", "Вердикт ревью", "Доработанное решение", "Итоговое решение"}


def _brief(lines):
    return [(line["name"], line["text"]) for line in lines]


def test_parse_chat_attaches_marker_to_previous_line():
    # маркер вложения на отдельной строке не должен становиться "именем автора"
    messages = parse_chat(RAW_MODEL_OUTPUT)
    assert messages[1]["name"] == "Аналитик"
    assert messages[1]["text"].endswith("[прикрепил документ: Черновик решения]")


def test_normalize_chat_real_model_output():
    lines = normalize_chat(parse_chat(RAW_MODEL_OUTPUT), DEFAULT_PERSONAS, ALL_DOCS)
    names = [name for name, _ in _brief(lines)]
    # порядок - ход цикла, а не тот, в котором реплики выдала модель:
    # задача, черновик, замечания, вердикт, правка, реакции, итог.
    # Повтор Валидатора "2 нарушений." снят: это начало его же первой реплики.
    assert names == [
        "Супервайзер", "Аналитик", "Аналитик",
        "Валидатор", "Критик", "Критик",
        "Редактор", "Критик", "Редактор", "Редактор",
        "Валидатор", "Аналитик", "Критик", "Валидатор",
        "Супервайзер", "Супервайзер", "Супервайзер",
    ]
    texts = [text for _, text in _brief(lines)]
    speech = " ".join(t for t in texts if not t.startswith("[прикрепил документ:"))
    for noise in ("engine=", "use_critic", "overall=", "бюджет", "Запуск", "]"):
        assert noise not in speech
    # документы - у реальных авторов (ролей), в хронологии цикла
    assert [line for line in _brief(lines) if line[1].startswith("[прикрепил документ:")] == [
        ("Аналитик", "[прикрепил документ: Черновик решения]"),
        ("Критик", "[прикрепил документ: Вердикт ревью]"),
        ("Редактор", "[прикрепил документ: Доработанное решение]"),
        ("Супервайзер", "[прикрепил документ: Итоговое решение]"),
    ]
    # реакция "0 нарушений" - на исправленную версию, т.е. после документа правки
    assert texts.index("0 нарушений.") > texts.index("[прикрепил документ: Доработанное решение]")
    # итоговое решение закрывает беседу, анонс - непосредственно перед ним
    assert texts[-2:] == ["Вот финальное решение", "[прикрепил документ: Итоговое решение]"]
    # мысль одного автора не повторяется (подстрока другой его реплики)
    assert sum("2 нарушений" in t for t in texts) == 1


def test_normalize_chat_adds_missing_documents_from_trace():
    # модель прислала только реплики - документы всё равно попадают в беседу
    lines = normalize_chat(
        [{"name": "Аналитик", "text": "Набросал черновик, поглядите."},
         {"name": "Критик", "text": "Итог семь, сроки уточнить."}],
        DEFAULT_PERSONAS, ALL_DOCS,
    )
    assert _brief(lines) == [
        ("Аналитик", "Набросал черновик, поглядите."),
        ("Аналитик", "[прикрепил документ: Черновик решения]"),
        ("Критик", "Итог семь, сроки уточнить."),
        ("Критик", "[прикрепил документ: Вердикт ревью]"),
        ("Редактор", "[прикрепил документ: Доработанное решение]"),
        ("Супервайзер", "[прикрепил документ: Итоговое решение]"),
    ]


def test_normalize_chat_puts_task_first_if_model_skipped_it():
    lines = normalize_chat(
        [{"name": "Критик", "text": "Итог семь, сроки уточнить."}],
        DEFAULT_PERSONAS, ALL_DOCS, "Отток вырос до восьми процентов",
    )
    assert lines[0] == {"name": "Супервайзер", "text": "Отток вырос до восьми процентов"}


def test_normalize_chat_ignores_invented_document_but_keeps_real_ones():
    # "Валidации" в трейсе нет - вложение игнорируется, реплика остаётся чистой;
    # реальные документы из трейса всё равно попадают в беседу
    lines = normalize_chat(
        [{"name": "Валидатор", "text": "Смотрю глоссарий. [прикрепил документ: Валidации]"}],
        DEFAULT_PERSONAS, ALL_DOCS,
    )
    assert _brief(lines) == [
        ("Аналитик", "[прикрепил документ: Черновик решения]"),
        ("Валидатор", "Смотрю глоссарий."),
        ("Критик", "[прикрепил документ: Вердикт ревью]"),
        ("Редактор", "[прикрепил документ: Доработанное решение]"),
        ("Супервайзер", "[прикрепил документ: Итоговое решение]"),
    ]
    assert not any("Валidации" in text for _, text in _brief(lines))


def test_normalize_chat_gives_document_announcement_to_its_owner():
    # модель подписала анонс правки Аналитиком - говорит её Редактор
    lines = normalize_chat(
        [{"name": "Аналитик", "text": "Внес изменения по замечаниям.\n"
                                      "[прикрепил документ: Доработанное решение]"}],
        DEFAULT_PERSONAS, {"Доработанное решение"},
    )
    assert _brief(lines) == [
        ("Редактор", "Внес изменения по замечаниям."),
        ("Редактор", "[прикрепил документ: Доработанное решение]"),
    ]


def test_normalize_chat_drops_repeated_lines():
    # РЕАЛЬНЫЙ сбой генерации: модель повторила реплику того же автора
    # целиком ("Набросал черновик решения." x2) и первым предложением
    lines = normalize_chat(
        [{"name": "Аналитик", "text": "Набросал черновик решения."},
         {"name": "Аналитик", "text": "Набросал черновик решения."},
         {"name": "Критик", "text": "Вот мой вердикт. Обоснованность 8 из 10 - итого 7."},
         {"name": "Критик", "text": "Обоснованность 8 из 10 - итого 7."},
         {"name": "Валидатор", "text": "По нашему глоссарию нет терминов."}],
        DEFAULT_PERSONAS,
    )
    assert _brief(lines) == [
        ("Аналитик", "Набросал черновик решения."),
        ("Критик", "Вот мой вердикт. Обоснованность 8 из 10 - итого 7."),
        # Валидатор заговорил в выводе после Критика - и не переносится раньше него
        ("Валидатор", "По нашему глоссарию нет терминов."),
    ]


def test_normalize_chat_without_trace_documents_keeps_speech_only():
    # expected пуст: документов нет в трейсе - в чат ничего не выдумывается
    lines = normalize_chat(parse_chat(RAW_MODEL_OUTPUT), DEFAULT_PERSONAS)
    assert lines and not any(t.startswith("[прикрепил документ:") for _, t in _brief(lines))


def test_discussion_log_has_no_tech_flags():
    success = discussion_log([{"agent": "analyst"}, {"agent": "critic"}],
                             ["Supervisor: стоп success, итераций 1"])
    budget = discussion_log([{"agent": "analyst"}],
                            ["Supervisor: стоп budget_exhausted, итераций 1"])
    assert success == {"шаги": ["Аналитик подготовил черновик решения", "Критик выдал вердикт"],
                       "завершение": "обсуждение завершено, решение принято командой"}
    assert budget["завершение"] == "время на обсуждение вышло, зафиксировали лучшую версию решения"


async def test_chat_api_returns_normalized_speech(client, monkeypatch):
    cache_id = await _decide(client, monkeypatch)
    generate = AsyncMock(return_value=RAW_MODEL_OUTPUT)
    with patch("backend.api.routes.chat._ollama_generate", generate):
        response = await client.post("/chat", json={"cache_id": cache_id})
    assert response.status_code == 200
    body = response.json()
    assert body["messages"][-1] == {
        "name": "Супервайзер", "text": "[прикрепил документ: Итоговое решение]",
    }
    assert body["documents"]["Черновик решения"] == DRAFT
    # модель получила факты из трейса - и без сырого reasoning_log с тех-флагами
    prompt = generate.call_args.args[0]
    assert DRAFT in prompt and SITUATION in prompt
    assert "(engine=" not in prompt and "запуск (use_critic" not in prompt.lower()


async def test_ollama_generate_maps_connection_error_to_503(respx_mock):
    from fastapi import HTTPException

    from backend.api.routes.chat import _ollama_generate

    respx_mock.post("http://localhost:11434/api/generate").mock(
        side_effect=httpx.ConnectError("connection refused"))
    with pytest.raises(HTTPException) as exc:
        await _ollama_generate("промпт", "системный")
    assert exc.value.status_code == 503



async def _admin_headers(client):
    import httpx

    token = httpx.post  # noqa: F841 - заглушка, чтобы импорт не считался неиспользуемым
    reg = await client.post("/auth/register", json={
        "email": "boss@vpc.dev", "username": "boss", "password": "Boss-2026!!",
    })
    login = await client.post("/auth/login", json={"email": "boss@vpc.dev", "password": "Boss-2026!!"})
    assert reg.status_code in (201, 409) and login.status_code == 200, (reg.text, login.text)
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _seed_traced(client, db_session_factory, chat_json=None):
    import json

    from backend.db.models import DecisionCache

    async with db_session_factory() as session:
        session.add(DecisionCache(
            situation_hash="c" * 64, domain="general", decision_type="unknown", eval_mode="full",
            engine="ollama", model="m", decision="Решение по ситуации", critic_score=8.0,
            situation="Ситуация для беседы команды", trace_json=json.dumps({"calls": []}),
            chat_json=chat_json,
        ))
        await session.commit()


async def test_chat_is_stored_and_served_from_cache(client, db_session_factory, monkeypatch):
    """Первый вызов собирает беседу и сохраняет; второй отдаёт мгновенно без LLM."""
    from backend.api.routes import chat as chat_route

    await _seed_traced(client, db_session_factory)
    calls = {"n": 0}

    async def fake_dramatize(facts, personas, expected_docs, situation):
        calls["n"] += 1
        return [{"name": "Аналитик", "text": "Собираю черновик решения"}]

    monkeypatch.setattr(chat_route, "dramatize", fake_dramatize)
    first = await client.post("/chat", json={"cache_id": 1})
    assert first.status_code == 200 and first.json()["cached"] is False
    second = await client.post("/chat", json={"cache_id": 1})
    assert second.json()["cached"] is True and calls["n"] == 1
    assert second.json()["messages"] == first.json()["messages"]
    admin = await _admin_headers(client)
    entries = (await client.get("/admin/decisions", headers=admin)).json()["entries"]
    assert entries[0]["has_chat"] is True


async def test_cached_chat_is_bypassed_for_custom_personas_or_force(client, db_session_factory, monkeypatch):
    import json

    from backend.api.routes import chat as chat_route

    await _seed_traced(
        client, db_session_factory,
        chat_json=json.dumps({"messages": [{"name": "А", "text": "Старая реплика"}]}),
    )
    calls = {"n": 0}

    async def fake_dramatize(facts, personas, expected_docs, situation):
        calls["n"] += 1
        return [{"name": "Б", "text": "Новая реплика"}]

    monkeypatch.setattr(chat_route, "dramatize", fake_dramatize)
    assert (await client.post("/chat", json={"cache_id": 1})).json()["cached"] is True
    custom = [{"имя": "Штурман", "agent": "supervisor", "роль": "тимлид", "style": ""}]
    assert (await client.post("/chat", json={"cache_id": 1, "personas": custom})).json()["cached"] is False
    forced = await client.post("/chat", json={"cache_id": 1, "force": True})
    assert forced.json()["cached"] is False and calls["n"] == 2
    assert forced.json()["messages"] == [{"name": "Б", "text": "Новая реплика"}]



async def test_stored_trace_of_decision_is_readable(client, db_session_factory):
    """Лог рассуждений по решению из журнала: вход и выход каждого агента."""
    import json

    admin = await _admin_headers(client)  # первый пользователь становится админом
    await _seed_traced(client, db_session_factory)
    assert (await client.get("/trace/decisions/1")).status_code == 401  # без входа нельзя
    await client.post("/auth/register", json={"email": "plain@vpc.dev", "username": "plain",
                                              "password": "Plain-2026!!"})
    plain = await client.post("/auth/login", json={"email": "plain@vpc.dev", "password": "Plain-2026!!"})
    user_h = {"Authorization": f"Bearer {plain.json()['access_token']}"}
    assert (await client.get("/trace/decisions/1", headers=user_h)).status_code == 403  # юзеру нельзя
    body = (await client.get("/trace/decisions/1", headers=admin)).json()
    assert body["calls"] == [] and body["situation"] == "Ситуация для беседы команды"
    assert body["decision"] == "Решение по ситуации" and body["reasoning_log"] == []
    assert (await client.get("/trace/decisions/999", headers=admin)).status_code == 404

    from backend.db.models import DecisionCache

    async with db_session_factory() as session:
        row = await session.get(DecisionCache, 1)
        row.trace_json = json.dumps({
            "calls": [{"agent": "analyst", "system": "система", "prompt": "вход", "response": "выход"},
                      {"agent": "critic", "system": "судья", "prompt": "примеры", "response": '{"итог": 7}'}],
            "reasoning_log": ["Шаг 1: черновик"], "validator_errors": ["нет метрики"],
        })
        await session.commit()
    body = (await client.get("/trace/decisions/1", headers=admin)).json()
    listed = (await client.get("/trace/decisions", headers=admin)).json()["entries"]
    assert [e["id"] for e in listed] == [1] and listed[0]["situation"] == "Ситуация для беседы команды"
    assert [c["agent"] for c in body["calls"]] == ["analyst", "critic"]
    assert body["calls"][0]["prompt"] == "вход" and body["calls"][1]["response"] == '{"итог": 7}'
    assert body["reasoning_log"] == ["Шаг 1: черновик"] and body["validator_errors"] == ["нет метрики"]

