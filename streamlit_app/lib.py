"""Общая библиотека Streamlit-приложения: API-клиент, логин, auth-guard.

Правило разделения: Streamlit - только отображение, вся логика в FastAPI.
"""
import os
from pathlib import Path

import httpx
import streamlit as st

API_URL = os.environ.get("API_URL", "http://localhost:8000")


def api_request(
    method: str, path: str, *, json: dict | None = None, files=None, params: dict | None = None,
) -> httpx.Response:
    """Запрос к API с токеном из session_state; 401 сбрасывает сессию."""
    headers = {}
    if st.session_state.get("token"):
        headers["Authorization"] = f"Bearer {st.session_state['token']}"
    response = httpx.request(
        method, f"{API_URL}{path}", json=json, files=files, headers=headers, params=params,
        timeout=1200,
    )  # 1200s: полный цикл агентов на CPU идёт 10+ минут, 600s рвал соединение
    if response.status_code == 401:
        st.session_state.clear()
        st.error("Сессия истекла - войдите заново")
        st.stop()
    return response


def _login(email: str, password: str) -> bool:
    """Логин в API; при успехе кладёт token/user в session_state."""
    response = httpx.post(
        f"{API_URL}/auth/login", json={"email": email, "password": password}, timeout=30
    )
    if response.status_code != 200:
        return False
    token = response.json()["access_token"]
    me = httpx.get(
        f"{API_URL}/auth/me", headers={"Authorization": f"Bearer {token}"}, timeout=30
    ).json()
    st.session_state["token"] = token
    st.session_state["user"] = me
    st.rerun()
    return True


def _show_api_error(response: httpx.Response) -> None:
    """Понятный текст ошибки API: detail может быть строкой или списком ошибок полей."""
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, list) and detail and isinstance(detail[0], dict):
        text = "; ".join(f"{'.'.join(str(x) for x in e.get('loc', [])[1:])}: {e.get('msg', '')}"
                         for e in detail)
    else:
        text = str(detail or response.text)
    st.error(f"Ошибка API ({response.status_code}): {text[:300]}")


def _dev_credentials(role: str) -> tuple[str, str] | None:
    """Локальное удобство: модуль _dev_login.py (в .gitignore) с парами ADMIN/EDITOR/USER.

    Файла в репозитории нет - кнопки быстрого входа есть только у того, кто его создал.
    """
    try:
        import _dev_login  # type: ignore[import-not-found]
    except ImportError:
        return None
    return getattr(_dev_login, role.upper(), None)


# --- роли и меню (этап 4 ТЗ: user / editor / admin; admin делает всё, что editor) ---
ROLE_NAMES = {"admin": "админ", "editor": "редактор", "user": "юзер"}
ALL = ("admin", "editor", "user")
EDITORS = ("admin", "editor")
ADMINS = ("admin",)
# (заголовок, файл от streamlit_app/, кто может открывать) - порядок = порядок в меню;
# тот же список - в main.py (st.navigation)
PAGES = [
    ("Решение", "pages/1_Решение.py", ALL),
    ("Состояние системы (Health)", "pages/4_Состояние_системы_(Health).py", ADMINS),
    ("Глоссарий", "pages/5_Глоссарий.py", ADMINS),
    ("Кейсы", "pages/6_Кейсы.py", ADMINS),
    ("Подтверждение человеком (HITL)", "pages/7_Подтверждение_человеком_(HITL).py", EDITORS),
    ("Проверка системы (Evaluation)", "pages/8_Проверка_системы_(Evaluation).py", ADMINS),
    ("Качество решений", "pages/9_Качество_решений.py", ALL),
    ("Лог рассуждений", "pages/10_Лог_рассуждений.py", EDITORS),
    ("Журнал решений", "pages/11_Журнал_решений.py", ADMINS),
    ("Беседа команды", "pages/12_Беседа_команды.py", ADMINS),
    ("Подтверждение ролей", "pages/13_Подтверждение_ролей.py", EDITORS),
]


def _current_page() -> str | None:
    """Файл страницы, из которой вызван auth_guard (он вызывается на верхнем уровне страницы)."""
    import inspect

    caller = inspect.stack()[1].filename.replace("\\", "/")
    return next((path for _, path, _ in PAGES if caller.endswith(path)), None)


# цвет роли: зелёный - админ, синий - редактор, оранжевый - юзер
ROLE_COLORS = {"admin": "green", "editor": "blue", "user": "orange"}
ROLE_RIGHTS = {
    "admin": "все вкладки",
    "editor": "решение, подтверждения, роли редакторов, лог рассуждений",
    "user": "решение и качество решений",
}

# прижимает последний блок сайдбара (кто вошёл + «Выйти») к низу
_SIDEBAR_CSS = """
<style>
[data-testid="stSidebarContent"] > div > div > [data-testid="stVerticalBlock"] {
    min-height: calc(100vh - 110px);
    display: flex;
    flex-direction: column;
}
[data-testid="stSidebarContent"] > div > div > [data-testid="stVerticalBlock"] > div:last-child {
    margin-top: auto;
}
/* штатная навигация Streamlit скрыта: меню рисует _render_menu (с цветами ролей) */
[data-testid="stSidebarNav"], [data-testid="stSidebarNavItems"] {
    display: none;
}
</style>
"""


def _render_menu(current: str | None, role: str) -> None:
    """Меню в сайдбаре: доступные вкладки - кнопки, недоступные - серые с подсказкой;
    внизу - кто вошёл (цвет по роли) и кнопка «Выйти»."""
    user = st.session_state.get("user") or {}
    st.sidebar.markdown("**Виртуальный продуктовый комитет**")
    for title, path, roles in PAGES:
        active = path == current
        if role in roles:
            st.sidebar.button(
                title, key=f"nav-{path}", type="primary" if active else "secondary",
                use_container_width=True,
                on_click=lambda p=path: st.switch_page(str(Path(__file__).resolve().parent / p)),
            )
        else:
            # серая (disabled) кнопка; подсказка - при наведении на неё
            st.sidebar.button(
                title, key=f"nav-{path}", disabled=True, use_container_width=True,
                help="Недостаточно прав!",
            )
    with st.sidebar.container():
        c_info, c_exit = st.sidebar.columns([3, 1])
        requested = user.get("requested_roles") or []
        waiting = (
            " · заявка на роль: " + ", ".join(ROLE_NAMES.get(r, r) for r in requested) + " — на рассмотрении"
            if requested else ""
        )
        c_info.markdown(
            f":{ROLE_COLORS.get(role, 'orange')}[Вы вошли как **{user.get('username', '')}** "
            f"({ROLE_NAMES.get(role, role)})]{waiting}"
        )
        if c_exit.button("Выйти", key="logout"):
            st.session_state.clear()
            st.rerun()


def auth_guard() -> None:
    """Пускает дальше только авторизованным и только на страницы, разрешённые роли."""
    st.sidebar.markdown(_SIDEBAR_CSS, unsafe_allow_html=True)  # и на экране входа
    if st.session_state.get("token") and st.session_state.get("user"):
        role = st.session_state["user"].get("role", "user")
        current = _current_page()
        spec = next((s for s in PAGES if s[1] == current), None)
        _render_menu(current, role)
        if spec and role not in spec[2]:
            st.error(f"Недостаточно прав! Страница «{spec[0]}» доступна роли «{ROLE_NAMES[spec[2][0]]}».")
            st.stop()
        return

    st.title("Вход в Виртуальный продуктовый комитет")
    cols = st.columns(3)
    for role, col in zip(("admin", "editor", "user"), cols, strict=True):
        dev = _dev_credentials(role)
        if dev and dev[0]:
            # заголовок и подпись пишем В контейнер - иначе рамка остаётся пустой,
            # а текст рисуется под ней
            with col.container(border=True):
                st.markdown(f":{ROLE_COLORS[role]}[**{ROLE_NAMES[role].capitalize()}**]")
                # подпись фиксированной высоты: иначе кнопки «Войти» стоят на разной высоте
                st.markdown(
                    f'<div style="min-height:3.4em;font-size:0.875rem;color:#808495;">'
                    f'{ROLE_RIGHTS[role]}</div>', unsafe_allow_html=True,
                )
                if st.button("Войти", key=f"quick-{role}", type="primary", use_container_width=True):
                    _login(*dev)
    with st.form("login"):
        email = st.text_input("Email")
        password = st.text_input("Пароль", type="password")
        if st.form_submit_button("Войти"):
            if not _login(email, password):
                st.error("Неверный email или пароль")
    _registration_form()
    st.stop()


REQUEST_OPTIONS = {  # порядок = порядок в списке
    "Без роли — стану юзером": None,
    "Редактор (подтверждает редактор или админ)": "editor",
    "Админ (подтверждает только админ)": "admin",
}
# один и тот же объект на каждый перезапуск страницы - иначе список сбрасывается на первый пункт
REQUEST_LABELS = tuple(REQUEST_OPTIONS)


def _registration_form() -> None:
    """Регистрация с запросом роли: сам себе роль не присваиваешь - только user."""
    with st.expander("Регистрация"):
        st.caption("Роль нельзя выдать себе самому: заявку подтверждают админы и редакторы. "
                   "До подтверждения у нового пользователя роль «юзер».")
        with st.form("register"):
            c1, c2 = st.columns(2)
            new_email = c1.text_input("Email", key="reg-email")
            new_name = c2.text_input("Имя пользователя (от 3 символов)", key="reg-name")
            new_password = st.text_input("Пароль (от 8 символов, с цифрой и заглавной буквой)",
                                         type="password", key="reg-password")
            wanted = st.selectbox("Запрашиваемая роль", REQUEST_LABELS)
            if st.form_submit_button("Зарегистрироваться и войти", type="primary"):
                role_value = REQUEST_OPTIONS[wanted]
                response = httpx.post(
                    f"{API_URL}/auth/register",
                    json={"email": new_email.strip(), "username": new_name.strip(),
                          "password": new_password, "requested_role": role_value},
                    timeout=30,
                )
                if response.status_code != 201:
                    _show_api_error(response)
                elif not _login(new_email.strip(), new_password):
                    st.error("Аккаунт создан, но войти не удалось. Войдите через форму выше.")
