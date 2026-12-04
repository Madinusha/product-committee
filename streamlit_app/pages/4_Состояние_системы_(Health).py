"""Страница 4: состояние системы - статусы сервисов, статистика кэша, очистка кэша (admin)."""
import streamlit as st
from lib import api_request, auth_guard

st.set_page_config(page_title="Health", page_icon=None, layout="wide", initial_sidebar_state="expanded")
auth_guard()
st.title(" Состояние системы")

st.markdown(
    'Проверка, что всё работает: база, Ollama (модель), Qdrant (поиск по векторам), '
    'Redis. Нажмите «Проверить» — по каждому компоненту будет ok или down.'
)

if st.button("Проверить", type="primary"):
    st.rerun()

# --- статусы сервисов: колонки, под упавшим - причина ---
health = api_request("GET", "/health")
labels = {"app": "Приложение", "db": "База данных", "ollama": "Ollama", "qdrant": "Qdrant", "redis": "Redis"}
errors: dict[str, str] = {}
if health.status_code == 200:
    components = health.json()["components"]
    errors = health.json().get("errors", {})
    st.success("Все компоненты в порядке")
elif health.status_code == 503:
    detail = health.json()["detail"]
    components = detail["components"]
    errors = detail.get("errors", {})
    st.error("Есть упавшие компоненты")
else:
    components = {}
    st.error(f"API недоступен ({health.status_code})")

cols = st.columns(len(labels))
for (key, label), col in zip(labels.items(), cols, strict=True):
    state = components.get(key, "-")
    col.metric(label, {"ok": "ok", "down": "down"}.get(state, state))
    if state == "down":
        col.caption("Причина: " + (errors.get(key) or "неизвестна"))

# --- статистика кэша и очистка (только admin) ---
if st.session_state.get("user", {}).get("role") != "admin":
    st.info("Статистика и очистка кэша доступны роли admin.")
    st.stop()

st.subheader("Кэш решений")
stats = api_request("GET", "/admin/cache/stats")
if stats.status_code == 200:
    data = stats.json()
    c1, c2, c3 = st.columns(3)
    c1.metric("Записей в кэше", data["entries"])
    c2.metric("Попаданий суммарно", data["total_hits"])
    c3.metric("Средний score", data["avg_critic_score"] or "-")
else:
    st.error(f"Ошибка API: {stats.status_code}")

st.markdown("Очистка кэша: можно удалить весь кэш или только записи одного домена и/или режима.")
DOMAINS = ["All", "general", "b2b_saas", "marketplace", "fintech", "media"]
MODES = ["All", "baseline", "glossary", "tm", "tm_hybrid", "agents_only", "tm_hybrid_critic",
         "tm_hybrid_editor", "full"]
cd, cm = st.columns(2)
domain = cd.selectbox("Домен", DOMAINS)
mode = cm.selectbox("Ablation-режим", MODES)
if domain == "All" and mode == "All":
    st.warning("Выбраны все домены и все режимы: будет удалена каждая запись кэша.")
confirm = st.checkbox("Понимаю, что действие нельзя отменить", key="clear_cache_confirm")
if st.button("Очистить кэш", type="primary", disabled=not confirm):
    params = {k: v for k, v in (("domain", domain), ("eval_mode", mode)) if v != "All"}
    cleared = api_request("DELETE", "/admin/cache", params=params or None)
    if cleared.status_code == 200:
        st.success(f"Удалено записей: {cleared.json()['deleted']}")
        st.session_state["clear_cache_confirm"] = False
        st.rerun()
    else:
        st.error(f"Ошибка API: {cleared.text[:200]}")
