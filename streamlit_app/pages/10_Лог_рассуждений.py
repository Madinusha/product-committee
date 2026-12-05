"""Страница 10: лог рассуждений - пошаговый трейс LLM-вызовов агентов (NLP-2026).

Два входа:
  1. По решению из журнала - трейс уже сохранён, открывается мгновенно. Агенты
     перебираются вкладками: у каждого видно, что пришло на вход (системный
     промпт и промпт) и что он ответил (сырой ответ модели).
  2. Новая ситуация - полный прогон комитета с трассировкой (CPU: минуты).

Своё место в UI для "аналога LangSmith": промпты, сырые ответы, вердикты
каждого агента по выбранной ситуации.
"""
import streamlit as st
from lib import api_request, auth_guard

st.set_page_config(page_title="Лог рассуждений", page_icon=None, layout="wide", initial_sidebar_state="expanded")
auth_guard()
st.title(" Лог рассуждений агентов")

st.markdown(
    'Что получил и что ответил каждый агент по шагам. Это сырые запросы и ответы '
    'модели без прикрас — чтобы проверить, что решение не выдумано.')

AGENT_LABELS = {"analyst": "Аналитик", "critic": "Критик", "editor": "Редактор",
                "validator": "Валидатор", "supervisor": "Супервайзер"}
AGENT_HELP = {
    "analyst": "черновик решения (RAG-контекст в промпте)",
    "critic": "LLM-as-a-Judge: вердикт в JSON",
    "editor": "доработка по замечаниям",
    "validator": "проверка стандартов",
    "supervisor": "ведёт цикл",
}
SECTION_JOURNAL, SECTION_NEW = "📚 По решению из журнала", "🆕 Новая ситуация"
section = st.radio("Источник", [SECTION_JOURNAL, SECTION_NEW], horizontal=True,
                   label_visibility="collapsed")


def show_calls(calls: list[dict]) -> None:
    """Вызовы агента: каждый - вход (system + prompt) и выход (response)."""
    for i, call in enumerate(calls, 1):
        if len(calls) > 1:
            st.markdown(f"**Вызов {i} из {len(calls)}**")
        c_in, c_out = st.columns(2)
        with c_in:
            st.markdown("**Пришло на вход**")
            if call.get("system"):
                st.markdown(":gray[Системный промпт]")
                st.code(call["system"], language="text")
            st.markdown(":gray[Промпт]")
            st.code(call.get("prompt") or "", language="text")
        with c_out:
            st.markdown("**Ответил**")
            st.code(call.get("response") or "", language="text")


if section == SECTION_JOURNAL:
    response = api_request("GET", "/trace/decisions")
    if response.status_code != 200:
        st.error(f"Ошибка API ({response.status_code}): {response.text[:200]}")
        st.stop()
    traced = response.json()["entries"]
    if not traced:
        st.info("Нет решений с сохранённым трейсом - примите решение на странице «Решение».")
        st.stop()
    labels = {e["id"]: f"#{e['id']} · {(e.get('situation') or '')[:70]}" for e in traced}
    pick = st.selectbox("Решение", list(labels), key="trace_pick", format_func=lambda i: labels[i])
    trace = api_request("GET", f"/trace/decisions/{pick}")
    if trace.status_code != 200:
        st.error(f"Ошибка API ({trace.status_code}): {trace.text[:200]}")
        st.stop()
    body = trace.json()
    calls = body["calls"]
    c1, c2, c3 = st.columns(3)
    c1.metric("LLM-вызовов", len(calls))
    c2.metric("Оценка критика", f"{body['critic_score']:.0f}/10" if body.get("critic_score")
              is not None else "—")
    c3.metric("Замечаний валидатора", len(body["validator_errors"]))
    with st.expander("Ситуация и итоговое решение", expanded=True):
        st.markdown("**Ситуация**")
        st.write(body["situation"] or "—")
        st.markdown("**Решение**")
        st.markdown(body["decision"] or "_пусто_")

    # вкладка на каждого агента, который реально вызывался; порядок - как в цикле
    order = list(dict.fromkeys(c["agent"] for c in calls))
    if body["reasoning_log"]:
        order.append("supervisor")
    counts = [sum(1 for c in calls if c["agent"] == a) for a in order]
    st.caption("Нажми на агента, чтобы увидеть его вход и выход.")
    tabs = st.tabs([AGENT_LABELS.get(a, a) + (f" ×{n}" if n > 1 else "")
                    for a, n in zip(order, counts, strict=True)])
    for agent, tab in zip(order, tabs, strict=True):
        with tab:
            st.caption(AGENT_HELP.get(agent, agent))
            show_calls([c for c in calls if c["agent"] == agent])
            if agent == "supervisor" and body["reasoning_log"]:
                st.markdown("**Протокол супервайзера** (шаги цикла)")
                for line in body["reasoning_log"]:
                    st.markdown(f"- {line}")
    if body["validator_errors"]:
        st.divider()
        st.markdown("**Замечания валидатора**")
        for err in body["validator_errors"]:
            st.markdown(f"- {err}")

else:
    with st.form("trace"):
        situation = st.text_area(
            "Ситуация", height=110,
            placeholder="Отток 8%/мес, цель 5%, команда 2 человека, срок 1 месяц",
        )
        col1, col2 = st.columns(2)
        domain = col1.selectbox("Домен", ["b2b_saas", "general", "marketplace", "fintech", "media"])
        mode = col2.selectbox("Режим", ["full", "baseline", "tm_hybrid", "agents_only"])
        submitted = st.form_submit_button("Проследить рассуждения", type="primary")

    if submitted:
        if len(situation.strip()) < 10:
            st.error("Опишите ситуацию подробнее (минимум 10 символов)")
            st.stop()
        with st.spinner("Комитет работает, трассирую каждый вызов (CPU: минуты)..."):
            response = api_request("POST", "/trace", json={
                "situation": situation.strip(), "domain": domain, "mode": mode,
            })
        if response.status_code != 200:
            st.error(f"Ошибка API ({response.status_code}): {response.text[:200]}")
            st.stop()
        body = response.json()
        if body.get("error"):
            st.error(f"Pipeline: {body['error']}")
            st.stop()

        st.success(
            f"Цикл завершён: {len(body['trace'])} LLM-вызовов, "
            f"критик {body.get('critic_score')}/10, канал {body.get('retrieval_backend')}"
        )
        for i, call in enumerate(body["trace"], 1):
            label = AGENT_LABELS.get(call["agent"], call["agent"])
            with st.expander(f"{i}. {label} — {AGENT_HELP.get(call['agent'], '')}"):
                show_calls([call])

        st.divider()
        st.subheader("Протокол Supervisor'а")
        for line in body.get("reasoning_log") or []:
            st.markdown(f"- {line}")

        st.subheader("Итоговое решение")
        st.markdown(body.get("decision") or "_пусто_")
