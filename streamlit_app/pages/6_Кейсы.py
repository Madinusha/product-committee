"""Страница 6: база кейсов Decision Memory (просмотр с поиском + admin-импорт)."""

import json

import httpx
import streamlit as st
from lib import API_URL, api_request, auth_guard

st.set_page_config(page_title="База кейсов", page_icon=None, initial_sidebar_state="expanded")
auth_guard()
st.title(" База кейсов Decision Memory")

st.markdown(
    'Память прошлых решений: ситуация → решение → результат. Перед новым решением система находит здесь '
    'похожие кейсы и подкладывает их агентам как примеры.')

# API отдаёт максимум 200 кейсов за запрос - собираем всю базу в несколько запросов.
# token только ключ кэша; внутри кэша ходим в API напрямую, без виджетов Streamlit
API_PAGE = 200


@st.cache_data(ttl=60, show_spinner=False)
def load_cases(token: str) -> list[dict]:
    entries, offset = [], 0
    while True:
        response = httpx.get(
            f"{API_URL}/admin/cases", params={"offset": offset, "limit": API_PAGE},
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
    st.info("Список кейсов доступен роли admin.")
    st.stop()

cases = load_cases(st.session_state["token"])
if cases and "_error" in cases[0]:
    st.error(f"Ошибка API: {cases[0]['_error']}")
    st.stop()

# --- поиск и постраничный просмотр ---
col_search, col_size = st.columns([4, 1])
query = col_search.text_input("Поиск", placeholder="Слово из ситуации или решения",
                              help="Ищет по тексту ситуации, решения и результата")
page_size = col_size.selectbox("Кейсов на странице", [10, 25, 50, 100], index=1)

needle = query.strip().lower()
numbered = [(i + 1, c) for i, c in enumerate(cases)]
found = [(n, c) for n, c in numbered if not needle or any(
    needle in str(c[field]).lower() for field in ("situation", "decision", "outcome"))]
pages = max(1, -(-len(found) // page_size))
page = st.number_input("Страница", min_value=1, max_value=pages, value=1, step=1, key="cases_page")
start = (page - 1) * page_size
chunk = found[start:start + page_size]

if needle:
    st.caption(f"Найдено: {len(found)} из {len(cases)} кейсов")
else:
    st.caption(f"Всего кейсов: {len(cases)} · страницы: {pages}")

st.dataframe(
    [{
        "№": n,
        "ситуация": c["situation"][:80],
        "решение": c["decision"][:80],
        "результат": c["outcome"][:40],
        "домен": c["domain"],
        "тип": c["decision_type"],
        "оценка": c["quality"],
    } for n, c in chunk],
    use_container_width=True,
    hide_index=True,
)

# --- импорт ---
st.subheader("Импорт кейсов")
CASES_EXAMPLE = json.dumps([
    {
        "situation": "Продукт «CRM для малого бизнеса»: конверсия trial-to-paid стоит на 8%, "
                     "цель - 12% за квартал, команда роста 3 человека.",
        "decision": "Предлагаю улучшить time to value: новый onboarding-чеклист для новичков. "
                    "Целевой эффект: конверсия trial-to-paid 8% → 12% за квартал.",
        "outcome": "Через квартал конверсия выросла до 11,4%.",
        "domain": "b2b_saas",
        "decision_type": "рост метрики",
        "quality": 8,
    },
    {
        "situation": "Продукт «маркетплейс услуг»: доля повторных заказов 21%, хотим 30%.",
        "decision": "Предлагаю запустить reactivation-кампанию по ушедшим пользователям. "
                    "Целевой эффект: доля повторных заказов 21% → 30% за два квартала.",
        "outcome": "Доля повторных заказов выросла до 27%.",
        "domain": "marketplace",
        "decision_type": "удержание",
        "quality": 7,
    },
], ensure_ascii=False, indent=2)
with st.expander("Формат файла и пример"):
    st.markdown("Список объектов. Обязательные поля — `situation`, `decision`, `outcome`; необязательные — "
                "`domain` (по умолчанию `general`), `decision_type` (по умолчанию `general`) и "
                "`quality` — оценка кейса от 1 до 10 (по умолчанию 5). Также принимается CSV с теми же "
                "колонками. Кейс с уже существующей парой «ситуация + решение» пропускается.")
    st.code(CASES_EXAMPLE, language="json")
    st.download_button("Скачать пример файла", CASES_EXAMPLE, file_name="cases.json",
                       mime="application/json")
uploaded = st.file_uploader("Файл кейсов (JSON или CSV)", type=["json", "csv"])
if uploaded is not None:
    st.info(f"Выбран файл: {uploaded.name}")
    if st.button("Импортировать кейсы", type="primary"):
        upload = api_request(
            "POST", "/admin/cases/import",
            files={"file": (uploaded.name, uploaded.getvalue())},
        )
        if upload.status_code == 200:
            report = upload.json()
            load_cases.clear()
            st.success(f"Создано: {report['created']}, пропущено (уже есть): {report['skipped']}")
            for err in report.get("errors", [])[:5]:
                st.warning(f"Не импортировано: {err}")
        else:
            st.error(upload.text)
