"""Точка входа Streamlit (этап 12): запуск - streamlit run streamlit_app/main.py.

Страницы лежат в streamlit_app/pages/. Меню собирается явно через st.navigation
(порядок = порядок в списке, подписи = title): во-первых, у страниц с английим
именем в скобках стоит русский перевод; во-вторых, без явного меню точка входа
подписана "main" и пункты сворачиваются в "View N more". Форма входа
показывается на любой странице (auth_guard в lib.py).
"""
import streamlit as st

st.set_page_config(page_title="Виртуальный продуктовый комитет", page_icon=None, layout="wide")

st.navigation(
    {"Виртуальный продуктовый комитет": [
        st.Page("pages/1_Решение.py", title="Решение", default=True),
        st.Page("pages/4_Состояние_системы_(Health).py", title="Состояние системы (Health)"),
        st.Page("pages/5_Глоссарий.py", title="Глоссарий"),
        st.Page("pages/6_Кейсы.py", title="Кейсы"),
        st.Page("pages/7_Подтверждение_человеком_(HITL).py", title="Подтверждение человеком (HITL)"),
        st.Page("pages/13_Подтверждение_ролей.py", title="Подтверждение ролей"),
        st.Page("pages/8_Проверка_системы_(Evaluation).py", title="Проверка системы (Evaluation)"),
        st.Page("pages/9_Качество_решений.py", title="Качество решений"),
        st.Page("pages/10_Лог_рассуждений.py", title="Лог рассуждений"),
        st.Page("pages/11_Журнал_решений.py", title="Журнал решений"),
        st.Page("pages/12_Беседа_команды.py", title="Беседа команды"),
    ]},
    # своё меню с подсветкой ролей рисует lib._render_menu; штатное скрыто
    position="hidden",
    expanded=True,
).run()
