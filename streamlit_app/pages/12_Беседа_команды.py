"""Страница 12: беседа команды - обсуждение агентов в форме рабочего чата.

Решение и беседа - разное. Решение - результат работы агентов (журнал решений).
Беседа - рабочий чат, который модель пишет по факам этого решения (оценки,
замечания, документы из трейса). Отсюда три раздела:
  1. История бесед - уже собранные беседы; открываются мгновенно, состав
     участников тот же, что был при сборке.
  2. Беседа из решения - выбрать решение из журнала и собрать по нему беседу
     (один LLM-вызов; со стандартным составом она попадает в историю).
  3. Новая ситуация - полный цикл агентов + беседа (CPU: ~5-7 мин), можно с
     готовым YAML-сценарием из папки scenarios/.
"""
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import streamlit as st
import yaml
from chat_view import render_chat
from lib import API_URL, api_request, auth_guard

st.set_page_config(page_title="Беседа команды", page_icon=None, layout="wide", initial_sidebar_state="expanded")
auth_guard()
st.title(" Беседа команды")

st.markdown(
    'Решение принимают агенты на странице «Решение», а **беседа** — это рабочий чат: модель '
    'переписывает их обсуждение по фактам принятого решения. В истории лежат уже собранные '
    'беседы, либо можно собрать новую по решению из журнала или по новой ситуации.')

ROLES = [("supervisor", "ведёт обсуждение"), ("analyst", "готовит черновик"),
         ("validator", "проверяет стандарты"), ("critic", "оценивает решение"),
         ("editor", "дорабатывает по замечаниям")]
SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "scenarios"
SECTIONS = ["💬 История бесед", "🧩 Беседа из решения", "🆕 Новая ситуация"]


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


personas_default = load_personas()
scenarios = load_scenarios()


def default_personas(personas: list[dict]) -> bool:
    """Участники не менялись в конструкторе - тогда беседа кладётся в историю."""
    defaults = {p.get("agent"): p for p in personas_default}
    for p in personas:
        d = defaults.get(p["agent"], {})
        hint = dict(ROLES).get(p["agent"], "")
        same = (p["имя"], p["роль"], p["style"])
        base = (d.get("имя", p["agent"]), d.get("роль", hint), d.get("style") or "")
        if same != base:
            return False
    return True


def start_chat(payload: dict, section: int) -> None:
    """Запрос к API в фоновой теме: страница не блокируется, беседу можно отменить."""
    token = st.session_state["token"]
    job = {"resp": None, "started": time.time(), "cache_id": payload.get("cache_id")}
    st.session_state["chat_job"] = job
    # чей результат покажем, когда придёт; прежняя беседа к новой задаче не относится
    st.session_state["chat_shown"] = (section, payload.get("cache_id") or "new")
    st.session_state.pop("chat_data", None)

    def run() -> None:
        try:
            job["resp"] = httpx.post(f"{API_URL}/chat", json=payload, timeout=1500,
                                     headers={"Authorization": f"Bearer {token}"})
        except Exception as e:  # сеть пропала - показываем как ошибку, поток не роняем
            job["resp"] = httpx.Response(502, text=str(e))

    threading.Thread(target=run, daemon=True).start()


@st.fragment(run_every=1.0)
def job_box(section: int) -> None:
    """Идёт сборка: секундомер и «Отмена»; закончилась - показать результат."""
    job = st.session_state.get("chat_job")
    if not job:
        return
    if job["resp"] is None:
        c_info, c_cancel = st.columns([5, 1])
        c_info.info(f"⏳ Собираю беседу… {int(time.time() - job['started'])} с. "
                    "Страница свободна - можно открывать другие вкладки.")
        if c_cancel.button("Отмена", key=f"chat-cancel-{section}"):
            # поздний ответ игнорируется; на сервере вызов LLM всё равно доходит
            # до конца, и беседа попадает в историю
            st.session_state.pop("chat_job")
            st.session_state["chat_shown"] = None
            st.rerun()
        return
    response = job["resp"]
    st.session_state.pop("chat_job")
    if response.status_code == 200:
        st.session_state["chat_data"] = response.json()
    else:
        st.session_state["chat_error"] = f"Ошибка API ({response.status_code}): {response.text[:200]}"
    st.rerun()


def show_details(entry: dict) -> None:
    """Карточка решения: ситуация, само решение, оценка, режим и дата."""
    when = entry.get("created_at")
    if when:
        when = datetime.fromisoformat(when.replace("Z", "+00:00"))
        when = (when if when.tzinfo else when.replace(tzinfo=UTC)).astimezone()
    with st.container(border=True):
        c1, c2, c3 = st.columns(3)
        c1.metric("Оценка критика", f"{entry['critic_score']:.0f}/10" if entry.get("critic_score")
                  is not None else "—")
        c2.metric("Режим", entry.get("eval_mode") or "—")
        c3.metric("Принято", when.strftime("%d.%m.%Y %H:%M") if when else "—")
        st.markdown("**Ситуация**")
        st.write(entry.get("situation") or "—")
        st.markdown("**Решение**")
        with st.expander("Показать текст решения", expanded=True):
            st.markdown(entry.get("decision") or "—")


def show_stored(cache_id: int) -> bool:
    """Открыть сохранённую беседу (мгновенно). True - если показываем её сейчас."""
    if st.session_state.get("chat_shown") != (0, cache_id) or not st.session_state.get("chat_data"):
        chat = api_request("POST", "/chat", json={"cache_id": cache_id})
        if chat.status_code != 200:
            st.error(f"Ошибка API ({chat.status_code}): {chat.text[:200]}")
            return False
        st.session_state["chat_data"] = chat.json()
        st.session_state["chat_shown"] = (0, cache_id)
    return True


response = api_request("GET", "/admin/decisions?limit=50")
if response.status_code != 200:
    st.error(f"Ошибка API ({response.status_code}): {response.text[:200]}")
    st.stop()
entries = response.json()["entries"]
traced = [e for e in entries if e.get("has_trace")]
history = [e for e in traced if e.get("has_chat")]  # новые сверху, как в журнале
no_trace = sum(1 for e in entries if not e.get("has_trace"))
if no_trace:
    st.caption(f"Ещё {no_trace} реш. без трейса (созданы до включения трассировки) - "
               "по ним беседу не собрать.")

# переход со стр. «Журнал решений»: открыть это решение (в истории или для сборки)
preset = st.session_state.pop("chat_source_id", None)
if preset is not None:
    in_history = any(e["id"] == preset for e in history)
    st.session_state["chat_section"] = 0 if in_history else 1
    # иначе список держит прежнее значение; ключ - только если решение есть в списке
    for key, rows in (("chat_pick_history", history), ("chat_pick_build", traced)):
        if any(e["id"] == preset for e in rows):
            st.session_state[key] = preset
    st.rerun()  # значение переключателя применяется со следующего прохода
section = SECTIONS.index(st.radio("Раздел", SECTIONS, key="chat_section",
                                  label_visibility="collapsed", horizontal=True))

pick = None
if section == 0:
    if not history:
        st.info("История бесед пуста. Соберите первую беседу из решения — раздел "
                "«Беседа из решения».")
    else:
        st.caption(f"Сохранённых бесед: {len(history)}. Участники — те же, что были при сборке.")
        labels = {e["id"]: f"#{e['id']} · {(e.get('situation') or '')[:70]}" for e in history}
        pick = st.selectbox("Беседа", list(labels), key="chat_pick_history",
                            format_func=lambda i: labels[i])
        entry = next(e for e in history if e["id"] == pick)
        show_details(entry)
        if st.button("💬 Показать беседу", type="primary", key="chat-show") or preset == pick:
            if show_stored(pick):
                st.session_state["chat_show_now"] = True
        if st.session_state.get("chat_show_now") and st.session_state.get("chat_shown") == (0, pick):
            st.divider()
            render_chat(st.session_state["chat_data"], {})

elif section == 1:
    if not traced:
        st.info("Нет решений с трейсом - примите решение на странице «Решение».")
    else:
        st.caption("Беседа собирается по сохранённому решению: один вызов LLM, на CPU 2-8 мин. "
                   "Со стандартными участниками она попадает в историю.")
        labels = {e["id"]: f"{'💬' if e.get('has_chat') else '—'} #{e['id']} · "
                           f"{(e.get('situation') or '')[:70]}" for e in traced}
        pick = st.selectbox("Решение из журнала", list(labels), key="chat_pick_build",
                            format_func=lambda i: labels[i])
        entry = next(e for e in traced if e["id"] == pick)
        show_details(entry)
        if entry.get("has_chat"):
            st.info("Беседа по этому решению уже есть в истории. Новая сборка заменит её.")
        with st.expander("🎭 Участники (по умолчанию — стандартный комитет)"):
            personas = edit_personas(personas_default, key="build")
        custom = not default_personas(personas)
        if custom:
            st.caption("Свои участники: беседа пишется заново и в историю не попадает.")
        title = "💬 Собрать беседу со своими участниками" if custom else "💬 Собрать беседу"
        if st.button(title, type="primary", key="chat-build"):
            payload = {"cache_id": pick, "force": True}
            if custom:
                payload["personas"] = personas
            start_chat(payload, 1)
            st.rerun()
        job_box(1)
        if st.session_state.get("chat_shown") == (1, pick) and st.session_state.get("chat_data"):
            st.divider()
            render_chat(st.session_state["chat_data"], {})

else:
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
            start_chat({"situation": situation.strip(), "domain": domain, "mode": mode,
                        "personas": personas}, 2)
            st.rerun()
    job_box(2)
    if st.session_state.get("chat_shown") == (2, "new") and st.session_state.get("chat_data"):
        st.divider()
        render_chat(st.session_state["chat_data"], {})

if error := st.session_state.pop("chat_error", None):
    st.error(error)
