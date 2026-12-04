# Виртуальный продуктовый комитет (VPC)

Мультиагентная система принятия продуктовых решений с RAG: на вход - описание
продуктовой ситуации (продукт, метрики, цель, ограничения), на выход -
обоснованное решение, прошедшее цикл согласования виртуальной командой
(Validator → Critic → Editor) под управлением Supervisor.

## Тема

**Моделирование продуктовой разработки: принятие решений с помощью
мультиагентной системы.** Система имитирует работу продуктовой команды:
черновик решения готовится с опорой на глоссарий продукт-менеджмента и память
прошлых кейсов (Decision Memory, гибридный поиск BM25 + векторный через RRF),
проверяется правилами (Validator), оценивается LLM-судьёй (Critic),
дорабатывается (Editor) - итеративно, с адаптивным бюджетом и rollback при
регрессии качества. Человек (продакт-владелец) подтверждает решение через
Human-in-the-Loop, и оно попадает в Decision Memory (active learning).

## Команда и роли

| Участник | Роль | Зона ответственности |
|---|---|---|
| Мадина | Backend/Decision Core | Каркас, auth, мультиагентное ядро (Validator/Critic/Editor/Supervisor), LLM-бэкенды, pipeline с 8 ablation-режимами, decide-роуты, кэш, HITL-confirm, Celery, Streamlit (стр. 1-4) |
| Коля | ML/RAG (Knowledge) | Глоссарий и Decision Memory, эмбеддинги, BM25, Qdrant, RRF, retrieval-эксперименты (Recall/MRR, калибровка), eval (bootstrap, таблицы, leak detector), admin CRUD, Docker/nginx, e2e-тест, отчёт, Streamlit (стр. 5-8) |

## Стек

Python 3.12+ (Poetry) · FastAPI · SQLAlchemy 2.0 async (PostgreSQL/SQLite) ·
JWT + bcrypt · Ollama (qwen2.5:7b) + HuggingFace Transformers (fallback) +
внешние API (OpenAI-совместимые, Anthropic) · rank-bm25 +
sentence-transformers + Qdrant · Redis + Celery · Streamlit + Plotly ·
sacrebleu / rouge-score / nltk (текстовые метрики) · Docker Compose ·
GitHub Actions (CI: ruff + pytest) · pytest (покрытие ≥ 70 %)

> Агентные фреймворки (LangChain/LangGraph/CrewAI) **не используются** -
> агенты реализованы самостоятельно на asyncio, по требованиям задания.

## Движки LLM

`LLM_ENGINE` в `.env`: `auto` (Ollama → fallback HF) · `ollama` · `huggingface`
· `openai` (любой OpenAI-совместимый API: OpenAI, OpenRouter, DeepSeek, Groq -
меняется только `LLM_API_BASE`) · `anthropic`. Ключи - только через env.

## Архитектура (агентный конвейер)

```
Ситуация → [RAG: глоссарий + похожие кейсы] → черновик решения
        → Validator (rule-based) → Critic (LLM-as-a-Judge, 0–10)
        → Editor (доработка) → ... цикл Supervisor'а (бюджет 3/2/1/0, rollback)
        → решение + reasoning_log → HITL → Decision Memory
```

## Запуск (dev)

```bash
poetry install
cp .env.example .env          # при первом запуске
python run.py                 # http://localhost:8000, docs: /docs
```

Если база создана более ранней версией проекта - добавить недостающие колонки
(на свежей базе не нужно, их создаёт `init_db`):

```bash
python scripts/migrate_add_columns.py   # идемпотентно: SQLite и PostgreSQL
```

## Запуск одной командой (Docker)

```bash
cp .env.example .env
docker compose up --build     # nginx :80, init-контейнер тянет qwen2.5:7b
```

## Примеры curl

```bash
# регистрация (первый пользователь - admin)
curl -X POST localhost:8000/auth/register -H "Content-Type: application/json" \
  -d '{"email": "pm@example.com", "username": "pm", "password": "Password1"}'

# решение (сначала получив токен)
TOKEN=$(curl -s -X POST localhost:8000/auth/login -H "Content-Type: application/json" \
  -d '{"email": "pm@example.com", "password": "Password1"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

curl -X POST localhost:8000/decide -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"situation": "Отток 8%/мес, цель 5%, команда 2 человека, срок 1 месяц", "domain": "general", "mode": "full"}'

# повторный вызов того же запроса вернёт cached=true (кэш решений)

# perspective: одна ситуация - решения с позиций нескольких доменов
curl -X POST localhost:8000/decide/multi -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"situation": "Отток 8%/мес, цель 5%", "domains": ["general", "b2b_saas"]}'

# HITL: подтвердить решение (editor/admin), кейс попадает в Decision Memory.
# Текстовая обратная связь ревьюера (комментарий и/или исправленный текст):
curl -X POST localhost:8000/hitl/1/approve -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"comment": "Согласен, но сроки уточнить", "decision_text": "исправленный текст решения"}'
# отклонение с комментарием (в Decision Memory не попадает, отзыв сохраняется)
curl -X POST localhost:8000/hitl/2/reject -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"comment": "Нет ответственного"}'

# readiness всех компонентов
curl localhost:8000/health

# оценка качества решения текстовыми метриками против эталона (NLP-2026)
curl -X POST localhost:8000/evaluate -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"mode": "full", "sample_size": 5}'
# -> {"metrics": {"bleu": .., "chrf": .., "rouge_l": .., "meteor": .., "exact_match": ..}}

# история оценок / сравнение режимов
curl localhost:8000/evaluate/history -H "Authorization: Bearer $TOKEN"
curl "localhost:8000/evaluate/compare?models=baseline,full&sample_size=20" -H "Authorization: Bearer $TOKEN"

# трассировка рассуждений: промпты и сырые ответы каждого агента
curl -X POST localhost:8000/trace -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"situation": "Отток 8%/мес, цель 5%", "domain": "b2b_saas", "mode": "full"}'

# журнал готовых решений (admin); has_trace=true - у решения сохранён трейс
curl "localhost:8000/admin/decisions?limit=20" -H "Authorization: Bearer $TOKEN"

# беседа команды по сохранённому решению: трейс из кэша -> реплики + документы
curl -X POST localhost:8000/chat -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"cache_id": 5}'
# -> {"messages": [{name, text}], "documents": {"Черновик решения": ..}, "decision": ..}
# свои участники: "personas": [{"имя": "Марат", "agent": "supervisor", "style": "говорит коротко"}]
```

## UI (Streamlit, 12 страниц)

Логин → сайдбар: 1 Решение · 2 Batch · 3 Ensemble · 4 Health · 5 Глоссарий ·
6 Кейсы · 7 HITL · 8 Evaluation · **9 Качество решений** (текстовые метрики,
Plotly-графики, CSV-экспорт) · **10 Лог рассуждений** (трассировка LLM-вызовов
агентов - промпты и сырые ответы, "аналог LangSmith") · **11 Журнал решений**
(принятые решения, у новых - кнопка "Показать беседу") · **12 Беседа команды**
(рассуждения агентов в форме рабочего чата: реплики + документы-вложения из трейса;
конструктор участников - имя, роль, характер).

После входа Streamlit сворачивает длинное меню - внизу сайдбара кнопка "View N more".

Обратная связь в HITL (стр. 7): ревьюер не ограничен "да/нет" - пишется комментарий,
а при подтверждении можно передать исправленный текст решения (именно он попадёт
в Decision Memory).

Скриншоты:

| Страница | Скриншот |
|---|---|
| Решение (форма + метрики + реплики агентов) | [docs/screenshots/01-решение.png](docs/screenshots/01-решение.png) |
| Глоссарий (просмотр + admin-импорт) | [docs/screenshots/05-глоссарий.png](docs/screenshots/05-глоссарий.png) |
| HITL (очередь подтверждений) | [docs/screenshots/07-hitl.png](docs/screenshots/07-hitl.png) |
| Качество решений (метрики + графики) | [docs/screenshots/09-качество-решений.png](docs/screenshots/09-качество-решений.png) |
| Лог рассуждений (трейс агентов) | [docs/screenshots/10-лог-рассуждений.png](docs/screenshots/10-лог-рассуждений.png) |
| Журнал решений (принятые решения, переход в беседу) | [docs/screenshots/11-журнал-решений.png](docs/screenshots/11-журнал-решений.png) |
| Беседа команды (рабочий чат агентов) | [docs/screenshots/12-беседа-команды.png](docs/screenshots/12-беседа-команды.png) |

## Структура

```
backend/
  core/      config, constants, exceptions, logging, state-контракт агентов
  api/       FastAPI, deps, routes: health, auth, decide/batch/ensemble (Мадина), admin (Коля)
  db/        async engine (Мадина), модели: users; glossary, decision_memory, cache, hitl (Коля)
  services/  auth (bcrypt + JWT)
  agents/    base, validator, critic, editor, supervisor
  utils/     async_utils, http_client, hf_llm, llm_processing
  retrieval/ data/ eval/   <- Коля: гибридный поиск, импорт, эксперименты
  hitl/ worker/            <- confirm (Мадина), Celery-воркер (Мадина)
streamlit_app/   <- этап 12: стр. 1-4 (Мадина), стр. 5-8 (Коля)
scripts/         <- идемпотентные скрипты импорта (Коля)
tests/           <- пишутся вместе с кодом
infrastructure/  <- Docker, nginx, compose (Коля)
```

## Статус по этапам

- [x] Этап 1: тема, окружение, структура, первый коммит
- [x] Этап 2: config, исключения, логирование, FastAPI + /healthz
- [x] Этап 3: БД (7 таблиц: + evaluation_results, model_comparisons), модели
- [x] Этап 4: аутентификация
- [x] Этап 5: мультиагентное ядро
- [x] Этап 6: данные - глоссарий 506, кейсы 1300, идемпотентный импорт (SHA-256 id)
- [x] Этап 7: RAG - BM25 + Qdrant + RRF k=60, деградация до BM25, similarity-хук
- [x] Этап 8: интеграция LLM (Ollama + HF + внешние API), seed=42
- [x] Этап 9: pipeline с 8 режимами, кэш, decide-роуты
- [x] Этап 10: HITL и active learning (confirm → кейс в памяти)
- [x] Этап 11: Celery (batch, переиндексация, очистка, оценка)
- [x] Этап 12: Streamlit (12 страниц), Docker Compose, nginx, e2e
- [x] NLP-2026 доп.: текстовые метрики (BLEU/chrF/ROUGE-L/METEOR/EM),
      сетка 20/50/100, eval-API + Celery-задачи, Plotly, трассировка
      рассуждений (стр. 10), внешние API LLM, CI (GitHub Actions), CSV-экспорт
