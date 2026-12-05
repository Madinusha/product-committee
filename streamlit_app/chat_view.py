"""Беседа команды в Slack-подобном виде: аватары, цветные имена, пузыри, документы-вложения.

Тот же вид, что scripts/render_chat.py (docs/chat.html), но рисуется прямо в Streamlit.
"""
from collections import Counter
from html import escape

import streamlit as st

# цвет агента комитета; свои персонажи без цвета - серые
AGENT_COLORS = {
    "supervisor": "#7c3aed",
    "analyst": "#2563eb",
    "validator": "#0f766e",
    "critic": "#b91c1c",
    "editor": "#15803d",
}
SPEECH_FIXES = [  # канцеляризмы из документов модель иногда произносит вслух - вырезаем
    ("Целевой эффект: ", ""),
    ("Стоп, бюджет исчерпан, итерации закончены.", "Время на круг вышло, подведём итог."),
]
FONT = "font-family:-apple-system,'Segoe UI',Roboto,sans-serif;"


def _people(data: dict) -> dict[str, dict]:
    people = {}
    for p in data.get("personas") or []:
        people[p["имя"]] = {
            "color": p.get("color") or AGENT_COLORS.get(p.get("agent"), "#334155"),
            "initial": p["имя"][:1].upper(),
            "role": p.get("роль", ""),
        }
    return people


def _person(people: dict, name: str) -> dict:
    return people.get(name, {"color": "#334155", "initial": name[:1].upper(), "role": ""})


def _bubble(person: dict, name: str, inner: str) -> str:
    role = f' <span style="color:#888;">{escape(person["role"])}</span>' if person["role"] else ""
    return (
        '<div style="display:flex;gap:10px;margin:12px 0;align-items:flex-start;">'
        f'<div style="flex:none;width:36px;height:36px;border-radius:8px;background:{person["color"]};'
        f'color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700;'
        f'{FONT}">{escape(person["initial"])}</div>'
        '<div style="min-width:0;max-width:760px;">'
        f'<div style="font-size:12px;margin-bottom:2px;{FONT}">'
        f'<b style="color:{person["color"]};">{escape(name)}</b>{role}</div>'
        f'<div style="border-radius:4px 12px 12px 12px;padding:8px 14px;{FONT}">{inner}</div></div></div>'
    )


def render_chat(data: dict, role_avatars: dict[str, str]) -> None:
    """Рисует беседу: участники, устные реплики и карточки 📎 с текстом документов."""
    del role_avatars  # аватар - цветная плитка с инициалом, эмодзи из YAML не нужны
    people = _people(data)
    documents = data.get("documents") or {}
    messages = data.get("messages") or []

    st.markdown(
        f"**Ситуация:** {escape(str(data.get('situation', '')))}  \n"
        f":gray[{data.get('trace_calls', '?')} LLM-вызовов в исходном цикле · реплики — пересказ по "
        "фактам прогона, карточки 📎 — дословные тексты агентов]",
        unsafe_allow_html=True,
    )

    # участники: кто реально писал + счётчик реплик
    counts = Counter(m.get("name", "?") for m in messages)
    if counts:
        cards = "".join(
            '<div style="display:flex;align-items:center;gap:10px;background:#fff;'
            'border:1px solid #e5e7eb;border-radius:10px;padding:6px 14px;">'
            f'<div style="flex:none;width:34px;height:34px;border-radius:50%;background:{p["color"]};'
            f'color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700;'
            f'{FONT}">{escape(p["initial"])}</div>'
            f'<div style="{FONT}"><div style="font-weight:600;color:{p["color"]};font-size:14px;">'
            f'{escape(name)}</div><div style="font-size:12px;color:#6b7280;">'
            f'{escape(p["role"] or "участник")} · {n}</div></div></div>'
            for name, n in counts.items()
            for p in [_person(people, name)]
        )
        st.markdown(
            f'<div style="display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 10px;">{cards}</div>',
            unsafe_allow_html=True,
        )

    tinted = ""  # чередование фона пузырей, чтобы реплики одного автора не слипались
    for m in messages:
        name, text = m.get("name", "?"), m.get("text", "")
        person = _person(people, name)
        tinted = "" if tinted else "background:#f6f8fa;"
        if text.startswith("[прикрепил документ:") and text.endswith("]"):
            title = text[len("[прикрепил документ:"):-1].strip()
            if title not in documents:
                continue  # модель придумала несуществующий документ - рядом есть устная реплика
            inner = (
                '<div style="font-size:13px;color:#555;margin-bottom:4px;">📎 прикрепил документ</div>'
                '<details open style="border:1px solid #d1d5db;border-radius:8px;background:#fff;">'
                '<summary style="cursor:pointer;padding:8px 12px;font-weight:600;color:#374151;">'
                f'{escape(title)}</summary>'
                '<pre style="white-space:pre-wrap;margin:0;padding:10px 14px;border-top:1px solid #e5e7eb;'
                f'font-size:13px;color:#111827;{FONT}">{escape(str(documents[title]))}</pre></details>'
            )
        else:
            for needle, replacement in SPEECH_FIXES:
                text = text.replace(needle, replacement)
            text = text.strip()
            if not text:
                continue
            inner = f'<div style="font-size:14.5px;line-height:1.5;white-space:pre-wrap;">{escape(text)}</div>'
        st.markdown(_bubble(person, name, f'<div style="{tinted}">{inner}</div>'),
                    unsafe_allow_html=True)
