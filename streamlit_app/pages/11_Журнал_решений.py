"""Страница 11: журнал готовых решений - то, что уже выработал комитет.

Каждая запись - завершённый цикл агентов (решение + оценка Critic + режим).
Показывается с полным текстом; используется для демонстрации "готовых решений".
"""
import streamlit as st
from lib import api_request, auth_guard

st.set_page_config(page_title="Журнал решений", page_icon=None, layout="wide", initial_sidebar_state="expanded")
auth_guard()
st.title(" Журнал готовых решений")

st.markdown(
    'Все готовые решения в одном месте: текст, оценка, '
    'режим и дата. Здесь можно показать результат без ожидания, а из решения — перейти в чат команды.')
st.markdown(
    "Решения, которые комитет уже выработал (кэш): полный текст, оценка Critic, "
    "режим, домен. Новые решения появляются здесь после каждого запроса на стр. Решение."
)

page = st.number_input("Страница", min_value=1, value=1, step=1,
                      help="На странице 20 решений")
offset = (page - 1) * 20
response = api_request("GET", f"/admin/decisions?offset={offset}&limit=20")

if response.status_code != 200:
    st.error(f"Ошибка API ({response.status_code}): {response.text[:200]}")
    st.stop()

data = response.json()
entries = data["entries"]
if not entries:
    st.info("Журнал пуст - ни одного решения ещё не принято.")
    st.stop()

st.markdown(f"Всего решений: **{data['total']}**")

for e in entries:
    score = e["critic_score"]
    score_badge = f"Оценка Critic: {score}/10" if score is not None else "Оценка: —"
    # в заголовке - начало ситуации, иначе строки неразличимы
    title = " ".join((e.get("situation") or "").split())
    title = title[:90] + "…" if len(title) > 90 else title or "без ситуации"
    head = (f"#{e['id']} · {title}\n\n:{'gray'}[{e['eval_mode']} · {e['domain']} · "
            f"{score_badge} · кэш-хитов: {e['hits']}]")
    with st.expander(head):
        if e.get("situation"):
            st.markdown(f"**Ситуация:** {e['situation']}")
        st.markdown("**Решение:**")
        st.markdown(e["decision"])
        if e.get("has_trace"):
            if st.button("💬 Показать беседу команды в чате", key=f"chat-{e['id']}"):
                st.session_state["chat_source_id"] = e["id"]
                st.switch_page("pages/12_Беседа_команды.py")
        else:
            st.caption("Трейс не сохранён (старое решение) — чат недоступен")

# CSV-выгрузка журнала
import csv
import io

buf = io.StringIO()
writer = csv.writer(buf)
writer.writerow(["id", "режим", "домен", "оценка", "кэш-хиты", "время", "решение"])
for e in entries:
    writer.writerow([e["id"], e["eval_mode"], e["domain"], e["critic_score"],
                     e["hits"], e["created_at"], e["decision"]])
st.download_button(
    "⬇ Скачать журнал (CSV)", buf.getvalue().encode("utf-8"),
    file_name="decisions.csv", mime="text/csv",
)
