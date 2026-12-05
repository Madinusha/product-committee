"""Страница 7: HITL-очередь - подтверждение решений продакт-владельцем.

Ревьюер - не кнопка "да/нет": может приложить текстовый комментарий
(обратная связь из задания NLP-2026) и исправленный текст решения.
"""
import streamlit as st
from lib import api_request, auth_guard

st.set_page_config(page_title="HITL-очередь", page_icon=None, initial_sidebar_state="expanded")
auth_guard()
st.title(" Human-in-the-Loop: очередь подтверждений")

st.markdown(
    'Очередь на подтверждение человеком: решения ждут, пока вы не выберете «Принять» или «Отклонить». '
    'Можно написать комментарий и вписать исправленный текст решения — он сохранится в память решений.')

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

st.caption(f"В очереди: {len(entries)}")


def when(iso: str) -> str:
    """Дата поступления по местному времени и в скобках - сколько прошло («28.11.2026 12:56 (6 дн 12 ч назад)»)."""
    from datetime import UTC, datetime

    moment = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    minutes = int((datetime.now(UTC) - moment.astimezone(UTC)).total_seconds() // 60)
    if minutes < 1:
        elapsed = "только что"
    elif minutes < 60:
        elapsed = f"{minutes} мин назад"
    elif minutes < 24 * 60:
        elapsed = f"{minutes // 60} ч {minutes % 60} мин назад"
    else:
        elapsed = f"{minutes // 1440} дн {(minutes % 1440) // 60} ч назад"
    return f"{moment.astimezone():%d.%m.%Y %H:%M} ({elapsed})"


for entry in entries:
    situation = " ".join(entry["situation"].split())
    title = (f"№{entry['id']} · {situation[:90]}{'…' if len(situation) > 90 else ''} · "
             f"оценка {entry['critic_score']} · {when(entry['created_at'])}")
    with st.expander(title):
        st.markdown(f"**Ситуация:** {entry['situation']}")
        st.markdown(f"**Решение:** {entry['decision']}")
        st.caption(f"Домен: {entry['domain']}")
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
