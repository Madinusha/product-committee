"""Страница 13: подтверждение ролей - заявки пользователей на editor/admin."""
from datetime import UTC, datetime

import streamlit as st
from lib import ROLE_COLORS, ROLE_NAMES, api_request, auth_guard

st.set_page_config(page_title="Подтверждение ролей", page_icon=None, layout="wide",
                   initial_sidebar_state="expanded")
auth_guard()
st.title(" Подтверждение ролей")

ROLE_LABELS = {"editor": "редактор", "admin": "админ"}
st.markdown(
    "Заявки пользователей на роль. Пока заявку не подтвердили, человек остаётся юзером. "
    "Заявку на редактора подтверждают редакторы и админы, заявку на админа — только админы; "
    "свою заявку подтвердить нельзя."
)

response = api_request("GET", "/roles/requests")
if response.status_code == 403:
    st.info("Просмотр заявок доступен ролям admin/editor.")
    st.stop()
if response.status_code != 200:
    st.error(f"Ошибка API ({response.status_code}): {response.text[:200]}")
    st.stop()

entries = response.json()["entries"]
if not entries:
    st.success("Ждущих подтверждения заявок нет.")
    st.stop()

st.caption(f"Заявок на рассмотрении: {len(entries)}")
for e in entries:
    wanted = e["requested_role"]
    with st.container(border=True):
        c1, c2, c3 = st.columns([3, 2, 2])
        c1.markdown(f"**{e['username']}** · {e['email']}")
        c2.markdown(f"Запрашивает роль: :{ROLE_COLORS.get(wanted, 'orange')}[**{ROLE_LABELS.get(wanted, wanted)}**]")
        when = datetime.fromisoformat(e["created_at"].replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        c3.caption(f"Подана {when.astimezone():%d.%m.%Y %H:%M}")
        a, b = st.columns(2)
        if a.button("Подтвердить", key=f"role-approve-{e['id']}", type="primary",
                    use_container_width=True):
            r = api_request("POST", f"/roles/requests/{e['id']}/approve")
            if r.status_code == 200:
                st.success(f"{e['username']} теперь {ROLE_NAMES.get(r.json()['role'], r.json()['role'])}.")
                st.rerun()
            else:
                st.error(f"Не удалось подтвердить ({r.status_code}): {r.text[:200]}")
        if b.button("Отклонить", key=f"role-reject-{e['id']}", use_container_width=True):
            r = api_request("POST", f"/roles/requests/{e['id']}/reject")
            if r.status_code == 200:
                st.warning(f"Заявка {e['username']} на роль «{ROLE_LABELS.get(wanted, wanted)}» отклонена.")
                st.rerun()
            else:
                st.error(f"Не удалось отклонить ({r.status_code}): {r.text[:200]}")
