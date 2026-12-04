"""Страница 5: глоссарий продукт-менеджмента (просмотр с поиском + admin-импорт)."""

import json

import httpx
import streamlit as st
from lib import API_URL, api_request, auth_guard

st.set_page_config(page_title="Глоссарий", page_icon=None, initial_sidebar_state="expanded")
auth_guard()
st.title(" Глоссарий продукт-менеджмента")

st.markdown(
    'Словарь продукт-менеджмента: термин и его определение. Агенты опираются на него, '
    'чтобы писать решения словами компании, '
    'а Валидатор сверяет с ним термины. Здесь словарь можно полистать.')

# API отдаёт максимум 200 терминов за запрос - собираем весь словарь в несколько запросов.
# token только ключ кэша; внутри кэша ходим в API напрямую, без виджетов Streamlit
API_PAGE = 200


@st.cache_data(ttl=60, show_spinner=False)
def load_glossary(token: str) -> list[dict]:
    entries, offset = [], 0
    while True:
        response = httpx.get(
            f"{API_URL}/admin/glossary", params={"offset": offset, "limit": API_PAGE},
            headers={"Authorization": f"Bearer {token}"}, timeout=30,
        )
        if response.status_code != 200:
            return [{"_error": response.status_code}]
        chunk = response.json()["entries"]
        entries.extend(chunk)
        if len(chunk) < API_PAGE:
            return entries
        offset += API_PAGE


is_admin = st.session_state.get("user", {}).get("role") == "admin"
if not is_admin:
    st.info("Список глоссария доступен роли admin.")
    st.stop()

terms = load_glossary(st.session_state["token"])
if terms and "_error" in terms[0]:
    st.error(f"Ошибка API: {terms[0]['_error']}")
    st.stop()

# --- поиск и постраничный просмотр ---
col_search, col_size = st.columns([4, 1])
query = col_search.text_input("Поиск", placeholder="Часть термина или слова из определения",
                              help="Ищет по названию термина и по тексту определения")
page_size = col_size.selectbox("Терминов на странице", [10, 25, 50, 100], index=1)

needle = query.strip().lower()
# № - номер термина в полном словаре (алфавитный порядок API), в результатах поиска не сбивается
numbered = [(i + 1, t) for i, t in enumerate(terms)]
found = [(n, t) for n, t in numbered
         if not needle or needle in t["term"].lower() or needle in t["definition"].lower()]
pages = max(1, -(-len(found) // page_size))
page = st.number_input("Страница", min_value=1, max_value=pages, value=1, step=1)
start = (page - 1) * page_size
chunk = found[start:start + page_size]

if needle:
    st.caption(f"Найдено: {len(found)} из {len(terms)} терминов")
else:
    st.caption(f"Всего терминов: {len(terms)} · страницы: {pages}")

st.dataframe(
    [{
        "№": n,
        "термин": t["term"],
        "определение": t["definition"],
        "домен": t["domain"],
    } for n, t in chunk],
    use_container_width=True,
    hide_index=True,
)

# --- импорт ---
st.subheader("Импорт терминов")
GLOSSARY_EXAMPLE = json.dumps([
    {"term": "Logo Churn",
     "definition": "Отток клиентов: доля клиентов, переставших пользоваться продуктом за период.",
     "domain": "general"},
    {"term": "Revenue Churn", "definition": "Отток выручки: потеря дохода из-за ушедших клиентов и понижений тарифов.",
     "domain": "b2b_saas"},
    {"term": "Activation Rate",
     "definition": "Доля новых пользователей, совершивших ключевое действие после регистрации.",
     "domain": "general"},
], ensure_ascii=False, indent=2)
with st.expander("Формат файла и пример"):
    st.markdown("Список объектов с полями `term`, `definition` и необязательным `domain` "
                "(без него — `general`). Также принимается CSV с теми же колонками. "
                "Термин с уже существующим названием пропускается, "
                "поэтому файл можно загружать повторно.")
    st.code(GLOSSARY_EXAMPLE, language="json")
    st.download_button("Скачать пример файла", GLOSSARY_EXAMPLE, file_name="glossary.json",
                       mime="application/json")
uploaded = st.file_uploader("Файл глоссария (JSON или CSV)", type=["json", "csv"])
if uploaded is not None:
    st.info(f"Выбран файл: {uploaded.name}")
    if st.button("Импортировать", type="primary"):
        upload = api_request(
            "POST", "/admin/glossary/import",
            files={"file": (uploaded.name, uploaded.getvalue())},
        )
        if upload.status_code == 200:
            report = upload.json()
            load_glossary.clear()
            st.success(f"Создано: {report['created']}, пропущено (уже есть): {report['skipped']}")
            for err in report.get("errors", [])[:5]:
                st.warning(f"Не импортировано: {err}")
        else:
            st.error(upload.text)
