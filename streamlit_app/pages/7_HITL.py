"""Страница 7: HITL-очередь - подтверждение решений продакт-владельцем.

Ревьюер - не кнопка "да/нет": может приложить текстовый комментарий
(обратная связь из задания NLP-2026) и исправленный текст решения.
"""
import streamlit as st
from lib import api_request, auth_guard

st.set_page_config(page_title="HITL-очередь", page_icon=None)
auth_guard()
st.title(" Human-in-the-Loop: очередь подтверждений")

response = api_request("GET", "/hitl/pending")
if response.status_code == 403:
    st.info("Очередь доступна ролям editor/admin.")
    st.stop()
if response.status_code != 200:
    st.error(f"Ошибка API: {response.status_code}")
    st.stop()

entries = response.json()["entries"]
if not entries:
    st.success("Очередь пуста - все решения обработаны.")
    st.stop()

for entry in entries:
    with st.expander(f"#{entry['id']} [{entry['domain']}] score={entry['critic_score']}"):
        st.markdown(f"**Ситуация:** {entry['situation']}")
        st.markdown(f"**Решение:** {entry['decision']}")
        comment = st.text_area(
            "Комментарий ревьюера (что не так / что исправить)",
            key=f"comment-{entry['id']}", height=80,
        )
        edited = st.text_area(
            "Исправленное решение (необязательно; в память пойдёт эта версия)",
            key=f"edited-{entry['id']}", height=120,
        )
        payload = {"comment": comment or None, "decision_text": edited or None}
        col1, col2 = st.columns(2)
        if col1.button("Подтвердить", key=f"approve-{entry['id']}"):
            approve = api_request("POST", f"/hitl/{entry['id']}/approve", json=payload)
            if approve.status_code == 200:
                created = approve.json()["memory_case_created"]
                st.success("Подтверждено. Кейс " + ("добавлен в Decision Memory." if created else "уже был в памяти."))
                st.rerun()
            else:
                st.error(approve.text)
        if col2.button("Отклонить", key=f"reject-{entry['id']}"):
            reject = api_request("POST", f"/hitl/{entry['id']}/reject", json=payload)
            if reject.status_code == 200:
                st.warning("Отклонено - в Decision Memory не попало. Комментарий сохранён.")
                st.rerun()
            else:
                st.error(reject.text)

st.subheader("История")
history = api_request("GET", "/hitl/history")
if history.status_code == 200:
    rows = []
    for e in history.json()["entries"]:
        rows.append({
            "id": e["id"], "статус": e["status"], "домен": e["domain"],
            "ситуация": e["situation"][:60],
            "комментарий": e.get("comment") or "-",
        })
    st.dataframe(rows, use_container_width=True, hide_index=True)
