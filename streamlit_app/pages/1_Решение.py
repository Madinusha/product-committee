"""Страница 1: принятие решения - главная функция системы + пакетный импорт из файла."""
import hashlib
import json

import streamlit as st
from lib import api_request, auth_guard

st.set_page_config(page_title="Решение", page_icon=None, layout="wide", initial_sidebar_state="expanded")
auth_guard()
st.title(" Принятие решения")
st.markdown(
    "Главная страница. Опишите продуктовую проблему — виртуальная команда агентов "
    "(Аналитик, Валидатор, Критик, Редактор) обсудит её и выдаст готовое решение с оценкой. "
    "Заполните поля и нажмите «Принять решение»: на обычном процессоре это 5–8 минут."
)

with st.expander("Подсказка: что писать в каждом поле"):
    st.markdown(
        "**Ситуация** — свободным текстом: какой продукт, что с метриками, чего хотим "
        "и чем ограничены (люди, сроки, бюджет). Чем конкретнее, тем предметнее решение."
    )
    st.markdown(
        "**Домен** — сфера продукта. От неё зависит, какие термины глоссария, "
        "похожие кейсы и примеры для Критика подберёт система:"
    )
    st.markdown(
        "- `general` — универсальный, если продукт не попадает в список ниже;\n"
        "- `b2b_saas` — B2B-сервис по подписке (рабочие чаты, CRM, "
        "таск-трекеры);\n- `marketplace` — маркетплейс, платформа с покупателями и продавцами;\n"
        "- `fintech` — банк, платежи, страховка;\n- `media` — медиа, контент, стриминг."
    )
    st.markdown(
        "**Ablation-режим** — кто входит в «команду» и какие материалы ей дают. Так сравнивают, "
        "что именно улучшает решение:"
    )
    st.markdown(
        "- `full` — всё: глоссарий, похожие кейсы, Критик и Редактор;\n"
        "- `baseline` — только модель, без глоссария, кейсов, Критика и Редактора;\n"
        "- `glossary` — модель + термины глоссария;\n"
        "- `tm` — глоссарий + похожие кейсы (поиск по словам);\n"
        "- `tm_hybrid` — глоссарий + похожие кейсы (поиск по словам и по смыслу);\n"
        "- `agents_only` — Критик и Редактор, но без глоссария и кейсов;\n"
        "- `tm_hybrid_critic` — глоссарий + кейсы + Критик, без Редактора;\n"
        "- `tm_hybrid_editor` — глоссарий + кейсы + Редактор, без Критика."
    )
    st.markdown(
        "Режимы с Критиком и Редактором дольше: решение проходит несколько кругов правок."
    )
    st.markdown(
        "**Тип решения** — необязательная метка одной фразой, например «приоритизация», «launch», «growth», "
        "«retention». Она попадает в кэш и журнал и ни на что больше не влияет: "
        "агенты её не читают. Можно оставить пустым."
    )

# одной строкой под списком - что выбрал пользователь
MODE_HELP = {
    "full": "Вся команда: глоссарий, похожие кейсы, Критик и Редактор",
    "baseline": "Только модель, без всего",
    "glossary": "Модель + термины глоссария",
    "tm": "Глоссарий + похожие кейсы (поиск по словам)",
    "tm_hybrid": "Глоссарий + похожие кейсы (по словам и по смыслу)",
    "agents_only": "Критик и Редактор, без глоссария и кейсов",
    "tm_hybrid_critic": "Глоссарий + кейсы + Критик, без Редактора",
    "tm_hybrid_editor": "Глоссарий + кейсы + Редактор, без Критика",
}
NO_JOURNAL_NOTE = " · в журнал и кэш попадают только решения домена general"
DOMAIN_HELP = {
    "general": "Универсальный домен",
    "b2b_saas": "B2B-сервис по подписке",
    "marketplace": "Маркетплейс, платформа продавцов и покупателей",
    "fintech": "Банк, платежи, страховка",
    "media": "Медиа, контент, стриминг",
}
MODES = list(MODE_HELP)
DOMAINS = list(DOMAIN_HELP)

with st.form("decide"):
    situation = st.text_area(
        "Опишите продуктовую ситуацию (продукт, метрики, цель, ограничения)",
        height=140,
        placeholder="Отток 8%/мес, цель 5%, команда 2 человека, срок 1 месяц",
    )
    col1, col2, col3 = st.columns(3)
    with col1:
        domain = st.selectbox("Домен", DOMAINS)
        st.caption(DOMAIN_HELP[domain] + ("" if domain == "general" else NO_JOURNAL_NOTE))
    with col2:
        mode = st.selectbox("Ablation-режим (состав команды)", MODES)
        st.caption(MODE_HELP[mode])
    with col3:
        decision_type = st.text_input(
            "Тип решения (необязательно)", placeholder="приоритизация, launch, growth…",
        )
        st.caption("Метка для журнала, можно оставить пустым")
        variants = col3.slider(
            "Вариантов решения", 1, 5, 1,
            help="1 - обычное решение. 2-5 - ансамбль: команда сформулирует несколько "
                 "независимых решений, а вы увидите лучший по оценке Критика и все остальные. "
                 "Каждый вариант - отдельный полный цикл, время растёт пропорционально.",
        )
    submitted = st.form_submit_button("Принять решение", type="primary", use_container_width=True)

if submitted:
    if variants == 1:
        if len(situation.strip()) < 10:
            st.error("Опишите ситуацию подробнее (минимум 10 символов)")
            st.stop()
        with st.spinner("Виртуальная команда работает: Analyst -> Validator -> Critic -> Editor..."):
            response = api_request("POST", "/decide", json={
                "situation": situation.strip(),
                "domain": domain,
                "mode": mode,
                "decision_type": decision_type or None,
            })
        if response.status_code != 200:
            st.error(f"Ошибка API ({response.status_code}): {response.text}")
            st.stop()

        body = response.json()
        badge = " из кэша" if body["cached"] else f" {body['iterations']} итераций"
        st.success(f"Решение ({badge}, канал: {body['retrieval_backend']})")
        st.markdown(body["decision"])

        col1, col2, col3 = st.columns(3)
        col1.metric("Оценка Critic'а", f"{body['critic_score']}/10" if body["critic_score"] is not None else "-")
        col2.metric("Валидация", "пройдена" if body["validation_passed"] else "с нарушениями")
        col3.metric("Стоп-причина", body["stopped_reason"])

        with st.expander(" reasoning_log - как команда пришла к решению"):
            for line in body["reasoning_log"]:
                st.markdown(f"- {line}")

        with st.expander(" Реплики агентов: Validator и Critic"):
            errors = body.get("validator_errors") or []
            st.markdown("**Validator (rule-based):** " + (
                "пройдено, нарушений нет" if body.get("validation_passed") and not errors
                else "; ".join(f"{e.get('code')}: {e.get('message')}" for e in errors) or "есть нарушения"
            ))
            st.markdown(f"**Critic (оценка {body.get('critic_score')}/10) требует доработать:**")
            for i, s in enumerate(body.get("critic_suggestions") or [], 1):
                st.markdown(f"{i}. {s}")
            if not (body.get("critic_suggestions") or []):
                st.markdown("_замечаний нет (режим без Critic или оценка из кэша)_")

        if body["engine_fallback"]:
            st.warning("Ollama была недоступна - использован HuggingFace fallback.")
    else:
        if len(situation.strip()) < 10:
            st.error("Опишите ситуацию подробнее (минимум 10 символов)")
            st.stop()
        with st.spinner(f"Ансамбль: {variants} независимых решений (по 5–8 минут каждое on CPU)..."):
            response = api_request("POST", "/decide/ensemble", json={
                "situation": situation.strip(),
                "domain": domain,
                "mode": mode,
                "decision_type": decision_type or None,
                "variants": variants,
            })
        if response.status_code != 200:
            st.error(f"Ошибка API ({response.status_code}): {response.text}")
            st.stop()
        body = response.json()
        st.success("Лучший вариант - по самой высокой оценке Критика")
        st.markdown(body["best"]["decision"])
        st.metric("Оценка Critic'а (лучший)", f"{body['best']['critic_score']}/10")
        st.subheader(f"Все варианты ({variants})")
        best_score = body["best"]["critic_score"]
        for i, v in enumerate(body["variants"], 1):
            with st.expander(
                f"Вариант {i} · оценка {v['critic_score']}/10"
                + (" · лучший" if v["critic_score"] == best_score else ""),
                expanded=v["critic_score"] == best_score,
            ):
                st.markdown(v["decision"])


# --- пакетный режим: несколько ситуаций из JSON-файла, каждая - та же форма, что выше ---
st.divider()
st.subheader("Несколько ситуаций из файла")
st.markdown(
    "Загрузите JSON-файл со списком ситуаций — под каждым элементом файла появится "
    "такая же форма, как выше, с заполненными полями. Поля можно поправить перед запуском."
)
BATCH_EXAMPLE = json.dumps([
    {"situation": "Отток 8%/мес, цель 5%, команда 2 человека, срок 1 месяц",
     "domain": "b2b_saas", "mode": "full", "decision_type": "retention"},
    {"situation": "Нужно поднять конверсию в подписку с 3% до 4%, бюджет 500 тыс.",
     "domain": "fintech", "mode": "tm_hybrid", "variants": 2},
], ensure_ascii=False, indent=2)
with st.expander("Формат файла и пример"):
    st.markdown("Список объектов; обязательное поле — `situation`, остальные подставятся по умолчанию "
                "(`general`, `full`, без типа, 1 вариант). `variants` от 2 до 5 включает ансамбль. "
                "Не более 20 ситуаций.")
    st.code(BATCH_EXAMPLE, language="json")
    st.download_button("Скачать пример файла", BATCH_EXAMPLE, file_name="situations.json",
                       mime="application/json")
uploaded = st.file_uploader("JSON-файл с ситуациями", type=["json"], key="batch-file")

BATCH_LIMIT = 20


def parse_batch(raw: bytes) -> tuple[list[dict], str | None]:
    """Сырые байты файла -> (элементы, ошибка); проверяет тип и лимит, не проверяет значения полей."""
    try:
        items = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [], f"Файл не читается как JSON: {exc}"
    if isinstance(items, dict) and "situation" in items:
        items = [items]
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        return [], "В файле должен быть список объектов вида {\"situation\": ..., \"domain\": ..., \"mode\": ...}"
    if not items:
        return [], "Файл пустой: список ситуаций пуст"
    if len(items) > BATCH_LIMIT:
        return [], f"Слишком много ситуаций: {len(items)}, лимит — {BATCH_LIMIT}"
    return items, None


if uploaded is not None:
    raw = uploaded.getvalue()
    sid = hashlib.sha1(raw).hexdigest()[:8]  # в ключах виджетов: новый файл = новые значения полей
    if st.session_state.get("batch_sid") != sid:
        items, error = parse_batch(raw)
        st.session_state["batch_sid"] = sid
        st.session_state["batch_items"] = items
        st.session_state["batch_error"] = error
    if st.session_state["batch_error"]:
        st.error(st.session_state["batch_error"])
        st.stop()

    items = st.session_state["batch_items"]
    st.success(f"Загружено ситуаций: {len(items)}. Проверьте поля и запустите.")

    fixed = []  # что пришлось исправить при импорте
    rows = []
    for i, item in enumerate(items):
        situation = str(item.get("situation") or "")
        domain = item.get("domain") or "general"
        mode = item.get("mode") or "full"
        if domain not in DOMAIN_HELP:
            fixed.append(f"№{i + 1}: домен «{domain}» не из списка — заменён на general")
            domain = "general"
        if mode not in MODE_HELP:
            fixed.append(f"№{i + 1}: режим «{mode}» не из списка — заменён на full")
            mode = "full"
        variants = item.get("variants") or 1
        if variants not in (1, 2, 3, 4, 5):
            fixed.append(f"№{i + 1}: вариантов решения «{variants}» не число от 1 до 5 — заменено на 1")
            variants = 1
        with st.container(border=True):
            st.markdown(f"**Ситуация {i + 1} из {len(items)}**")
            situation = st.text_area(
                "Опишите продуктовую ситуацию (продукт, метрики, цель, ограничения)",
                value=situation, height=140, key=f"b{sid}-{i}-situation",
                label_visibility="collapsed",
            )
            c1, c2, c3 = st.columns(3)
            d = c1.selectbox("Домен", DOMAINS, index=DOMAINS.index(domain), key=f"b{sid}-{i}-domain")
            c1.caption(DOMAIN_HELP[d] + ("" if d == "general" else NO_JOURNAL_NOTE))
            m = c2.selectbox("Ablation-режим (состав команды)", MODES, index=MODES.index(mode),
                             key=f"b{sid}-{i}-mode")
            c2.caption(MODE_HELP[m])
            t = c3.text_input("Тип решения (необязательно)", value=str(item.get("decision_type") or ""),
                              key=f"b{sid}-{i}-type", placeholder="приоритизация, launch, growth…")
            c3.caption("Метка для журнала, можно оставить пустым")
            v = c3.slider("Вариантов решения", 1, 5, variants, key=f"b{sid}-{i}-variants",
                          help="1 - обычное решение. 2-5 - ансамбль: несколько независимых "
                               "решений, лучший - по оценке Критика.")
            rows.append({"situation": situation.strip(), "domain": d, "mode": m,
                         "decision_type": t.strip() or None, "variants": v})
    if fixed:
        st.warning("Исправлено при импорте: " + "; ".join(fixed))
    short = [k + 1 for k, r in enumerate(rows) if len(r["situation"]) < 10]
    if short:
        st.error("Слишком короткие ситуации (нужно минимум 10 символов): "
                 + ", ".join(f"№{k}" for k in short))
        st.stop()

    cycles = sum(r["variants"] for r in rows)  # полных прогонов команды: ансамбль = по одному на вариант
    # на CPU один прогон идёт 5-8 минут, страница ждёт ответ максимум 20 минут
    if cycles > 3:
        st.warning(
            f"Суммарно {cycles} полных прогонов команды — это примерно {cycles * 5}–{cycles * 8} минут. "
            "Страница дождётся только первых 20 минут; надёжнее запускать так, чтобы прогонов было не больше трёх."
        )

    if st.button(f"Принять решения по всем {len(rows)} ситуациям", type="primary",
                 use_container_width=True):
        results = []
        progress = st.progress(0.0, text="Готовлюсь")
        for k, r in enumerate(rows):
            progress.progress(
                k / len(rows), f"Ситуация {k + 1} из {len(rows)}"
                + (f" · ансамбль на {r['variants']} вариантов" if r["variants"] > 1 else ""),
            )
            payload = {key: r[key] for key in ("situation", "domain", "mode", "decision_type")}
            if r["variants"] == 1:
                response = api_request("POST", "/decide", json=payload)
            else:
                response = api_request("POST", "/decide/ensemble", json={**payload, "variants": r["variants"]})
            if response.status_code != 200:
                results.append({"kind": "error", "error": f"API {response.status_code}: {response.text[:300]}"})
            else:
                results.append({"kind": "single" if r["variants"] == 1 else "ensemble",
                                "response": response.json()})
        progress.progress(1.0, "Готово")
        st.session_state["batch_results"] = {"sid": sid, "items": rows, "rows": results}

    saved = st.session_state.get("batch_results")
    if saved and saved["sid"] == sid:
        st.divider()
        st.subheader("Результаты")
        for k, r in enumerate(saved["rows"]):
            item = saved["items"][k]
            label = f"№{k + 1} · {item['situation'][:60]}…"
            with st.expander(label + (f" · ансамбль ×{item['variants']}" if item["variants"] > 1 else ""),
                             expanded=True):
                if r["kind"] == "error":
                    st.error(f"Ошибка: {r['error']}")
                    continue
                b = r["response"]
                if r["kind"] == "single":
                    c1, c2, c3 = st.columns(3)
                    c1.metric("Оценка Critic'а", f"{b['critic_score']}/10" if b["critic_score"] is not None else "-")
                    c2.metric("Валидация", "пройдена" if b["validation_passed"] else "с нарушениями")
                    c3.metric("Режим", f"{b['eval_mode']} · " + ("из кэша" if b["cached"]
                                                                 else f"{b['iterations']} итер."))
                    st.markdown(b["decision"])
                    continue
                # ансамбль: лучший вариант + остальные
                best_score = b["best"]["critic_score"]
                st.caption(f"Ансамбль из {len(b['variants'])} вариантов · лучший по оценке Критика")
                st.metric("Оценка Critic'а (лучший)", f"{best_score}/10")
                st.markdown(b["best"]["decision"])
                for n, v in enumerate(b["variants"], 1):
                    with st.expander(
                        f"Вариант {n} · оценка {v['critic_score']}/10"
                        + (" · лучший" if v["critic_score"] == best_score else ""),
                        expanded=False,
                    ):
                        st.markdown(v["decision"])
