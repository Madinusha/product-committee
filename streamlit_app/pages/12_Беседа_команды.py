"""Страница 12: беседа команды - рассуждения агентов в форме рабочего чата.

Три входа в чат:
  1. Из Журнала решений (кнопка "Показать беседу" на стр. 11 или выбор здесь) -
     трейс уже сохранён, беседа собирается одним LLM-вызовом.
  2. Новая ситуация - полный цикл агентов + беседа (CPU: ~5-7 мин).
  3. Готовый YAML-сценарий из папки scenarios/ (участники и ситуация из файла).

Участников можно переназначить в конструкторе: имя, роль и характер -
факты (оценки, замечания, решения) всегда остаются из реального прогона.
"""
from pathlib import Path

import streamlit as st
import yaml
from lib import api_request, auth_guard

st.set_page_config(page_title="Беседа команды", page_icon=None, layout="wide", initial_sidebar_state="expanded")
auth_guard()
st.title(" Беседа команды")

st.markdown(
    'Обсуждение агентов в виде рабочей переписки. Выберите готовое решение из журнала '
    'или задайте новую ситуацию — ниже появится чат: каждый агент говорит в своём характере, '
    'а документы прикладывает вложениями.')

ROLES = [("supervisor", "ведёт обсуждение"), ("analyst", "готовит черновик"),
         ("validator", "проверяет стандарты"), ("critic", "оценивает решение"),
         ("editor", "дорабатывает по замечаниям")]
SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "scenarios"


def load_personas() -> list[dict]:
    response = api_request("GET", "/chat/personas")
    if response.status_code != 200:
        st.error(f"Ошибка API ({response.status_code})")
        return []
    return response.json()


@st.cache_data(show_spinner=False)
def load_scenarios() -> dict[str, dict]:
    scenarios = {}
    for path in sorted(SCENARIOS_DIR.glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            continue
        if isinstance(data, dict) and data.get("ситуация"):
            scenarios[path.name] = data
    return scenarios


def edit_personas(defaults: list[dict], key: str) -> list[dict]:
    """Конструктор участников: имя, роль-подпись и характер; привязка к агенту фиксирована."""
    result = []
    for role, hint in ROLES:
        base = next((p for p in defaults if p.get("agent") == role), {})
        col_name, col_role, col_style = st.columns([2, 2, 4])
        name = col_name.text_input("Имя", value=base.get("имя", role),
                                   key=f"name-{key}-{role}", placeholder="Имя",
                                   label_visibility="collapsed")
        label = col_role.text_input("Роль", value=base.get("роль", hint),
                                    key=f"role-{key}-{role}", placeholder="Роль",
                                    label_visibility="collapsed")
        style = col_style.text_input("Характер", value=base.get("style", ""),
                                     key=f"style-{key}-{role}", placeholder="Характер",
                                     label_visibility="collapsed")
        st.caption(f"{role} · {hint}")
        result.append({"имя": name.strip(), "agent": role, "роль": label.strip(),
                       "style": style.strip(), "avatar": base.get("avatar")})
    return result


def show_chat(data: dict, role_avatars: dict[str, str]) -> None:
    """Рендер беседы: устные реплики + документы-вложения из трейса."""
    # st.chat_message не принимает hex-цвет как avatar - только эмодзи/иконку/картинку;
    # у персонажа без avatar берём эмодзи по его роли (agent)
    avatars = {
        p["имя"]: p.get("avatar") or role_avatars.get(p.get("agent"))
        for p in data.get("personas") or []
    }
    avatars = {name: avatar for name, avatar in avatars.items() if avatar}
    documents = data.get("documents") or {}
    st.caption(
        f"Ситуация: {data.get('situation', '')} · {data.get('trace_calls', '?')} "
        "LLM-вызовов в исходном цикле. Реплики - пересказ LLM по фактам прогона, "
        "документы 📎 - дословные тексты агентов."
    )
    for message in data.get("messages") or []:
        name, text = message.get("name", "?"), message.get("text", "")
        with st.chat_message(name, avatar=avatars.get(name)):
            # Streamlit показывает только аватар - имя пишем сами, чтобы было
            # видно говорящего (тем более при кастомных персонажах)
            st.markdown(f"**{name}**")
            if text.startswith("[прикрепил документ:") and text.endswith("]"):
                title = text[len("[прикрепил документ:"):-1].strip()
                st.markdown(f"📎 прикрепил документ: **{title}**")
                with st.expander(f"Открыть документ: {title}"):
                    st.text(documents.get(title, "Документ не найден в трейсе"))
            else:
                st.write(text)


# --- конструктор участников ---
personas_default = load_personas()
scenarios = load_scenarios()

tab_journal, tab_new = st.tabs(["💬 Из журнала решений", "🆕 Новая ситуация"])

with tab_journal:
    response = api_request("GET", "/admin/decisions?limit=50")
    preset_id = st.session_state.pop("chat_source_id", None)  # переход со стр. 11
    if response.status_code != 200:
        st.error(f"Ошибка API ({response.status_code}): {response.text[:200]}")
    else:
        rows = [e for e in response.json()["entries"] if e.get("has_trace")]
        stale = sum(1 for e in response.json()["entries"] if not e.get("has_trace"))
        if stale:
            st.caption(f"Ещё {stale} реш. без трейса (созданы до включения трассировки).")
        if not rows:
            st.info("Нет решений с трейсами - примите решение на стр. «Решение».")
        else:
            labels = {e["id"]: f"#{e['id']} · {e['eval_mode']} · "
                               f"{(e.get('situation') or '')[:60]}" for e in rows}
            options = list(labels)
            index = options.index(preset_id) if preset_id in options else 0
            pick = st.selectbox("Решение из журнала", options, index=index,
                                format_func=lambda i: labels[i])
            with st.expander("🎭 Участники (стандартный комитет или свои)"):
                personas = edit_personas(personas_default, key="journal")
            if st.button("💬 Собрать беседу по этому решению", type="primary") or preset_id:
                with st.spinner("Собираю беседу из трейса (один LLM-вызов: на CPU 2-8 мин, на GPU - секунды)..."):
                    chat = api_request("POST", "/chat",
                                       json={"cache_id": pick, "personas": personas})
                if chat.status_code == 200:
                    st.session_state["chat_data"] = chat.json()
                else:
                    st.error(f"Ошибка API ({chat.status_code}): {chat.text[:200]}")

with tab_new:
    scenario_names = ["— без сценария —"] + list(scenarios)
    scenario_name = st.selectbox("Готовый сценарий (scenarios/*.yaml)", scenario_names)
    scenario = scenarios.get(scenario_name) if scenario_name != "— без сценария —" else None
    with st.form("new_chat"):
        situation = st.text_area(
            "Ситуация", height=100,
            value=" ".join(str(scenario.get("ситуация", "")).split()) if scenario else "",
        )
        col1, col2 = st.columns(2)
        domain = col1.selectbox("Домен", ["general", "b2b_saas", "marketplace", "fintech", "media"],
                                index=0)
        mode = col2.selectbox("Режим", ["full", "baseline", "tm_hybrid", "agents_only"])
        if scenario:
            st.markdown("**Участники сценария:** " + ", ".join(
                f"{p['имя']} ({p.get('роль', '')})" for p in scenario.get("участники") or []))
            personas = (scenario.get("участники") or personas_default)
        else:
            with st.expander("🎭 Участники"):
                personas = edit_personas(personas_default, key="new")
        submitted = st.form_submit_button("Запустить цикл агентов и собрать беседу",
                                          type="primary")
    if submitted:
        if len(situation.strip()) < 10:
            st.error("Опишите ситуацию подробнее (минимум 10 символов)")
        else:
            with st.spinner("Полный цикл агентов + беседа (CPU: 5-7 мин)..."):
                chat = api_request("POST", "/chat", json={
                    "situation": situation.strip(), "domain": domain, "mode": mode,
                    "personas": personas,
                })
            if chat.status_code == 200:
                st.session_state["chat_data"] = chat.json()
            else:
                st.error(f"Ошибка API ({chat.status_code}): {chat.text[:200]}")

if st.session_state.get("chat_data"):
    st.divider()
    show_chat(st.session_state["chat_data"],
              {p.get("agent"): p["avatar"] for p in personas_default if p.get("avatar")})
