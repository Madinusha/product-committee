"""Страница 10: лог рассуждений - пошаговый трейс LLM-вызовов агентов (NLP-2026).

Своё место в UI для "аналога LangSmith": промпты, сырые ответы, вердикты
каждого агента по выбранной ситуации. Прогон долгий (CPU) - спиннер честный.
"""
import streamlit as st
from lib import api_request, auth_guard

st.set_page_config(page_title="Лог рассуждений", page_icon=None, layout="wide", initial_sidebar_state="expanded")
auth_guard()
st.title(" Лог рассуждений агентов")

st.markdown(
    'Что делал каждый агент по шагам: какой запрос он получил и что ответил. '
    'Это сырые ответы модели без прикрас — чтобы проверить, что решение не выдумано.')
st.markdown(
    "Пошаговая трассировка: что увидел каждый агент (промпт) и что ответил "
    "(сырой ответ модели). Это фундамент трассировки LLM-вызовов из задания."
)

AGENT_LABELS = {"analyst": "ANALYST", "critic": "CRITIC", "editor": "EDITOR"}
AGENT_HELP = {
    "analyst": "черновик решения (RAG-контекст в промпте)",
    "critic": "LLM-as-a-Judge: вердикт в JSON",
    "editor": "доработка по замечаниям",
}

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
        label = AGENT_LABELS.get(call["agent"], call["agent"].upper())
        help_text = AGENT_HELP.get(call["agent"], "")
        with st.expander(f"{i}. {label} — {help_text}"):
            st.markdown("**Промпт:**")
            st.code(call["prompt"][:3000], language="text")
            st.markdown("**Сырой ответ модели:**")
            st.code(call["response"], language="text")

    st.divider()
    st.subheader("Протокол Supervisor'а")
    for line in body.get("reasoning_log") or []:
        st.markdown(f"- {line}")

    st.subheader("Итоговое решение")
    st.markdown(body.get("decision") or "_пусто_")
