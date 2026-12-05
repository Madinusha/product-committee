"""Рендер драматизованного чата (docs/chat.json + docs/trace.json) в Slack-подобный HTML.

Строка вида "ИМЯ: [прикрепил документ: Название]" рендерится карточкой-вложением
с реальным текстом документа из трейса - устная речь и документы разделены.
"""
import html
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

chat = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else "docs/chat.json").read_text(encoding="utf-8"))
trace = json.loads(Path("docs/trace.json").read_text(encoding="utf-8"))

PEOPLE = {
    "Супервайзер": {"color": "#7c3aed", "bg": "#f3e8ff", "initial": "С", "role": "тимлид"},
    "Аналитик": {"color": "#2563eb", "bg": "#dbeafe", "initial": "А", "role": "аналитик"},
    "Валидатор": {"color": "#0f766e", "bg": "#ccfbf1", "initial": "В", "role": "проверка стандартов"},
    "Критик": {"color": "#b91c1c", "bg": "#fee2e2", "initial": "К", "role": "ревьюер"},
    "Редактор": {"color": "#15803d", "bg": "#dcfce7", "initial": "Р", "role": "доработка"},
}

# персонажи из сценария (dramatize кладёт их в chat.json) перекрывают дефолт
for p in chat.get("personas") or []:
    color = p.get("color") or "#334155"
    PEOPLE[p["имя"]] = {
        "color": color, "bg": "#f1f5f9", "initial": p["имя"][:1].upper(),
        "role": p.get("роль", ""),
    }

DOCS = {
    "Черновик решения": (trace["calls"][0]["response"] if trace["calls"] else ""),
    "Вердикт ревью": (trace["calls"][1]["response"] if len(trace["calls"]) > 1 else ""),
    "Доработанное решение": (trace["calls"][2]["response"] if len(trace["calls"]) > 2 else ""),
    "Итоговое решение": chat.get("decision") or trace.get("decision") or "",
}


def bubble(name: str, inner: str) -> str:
    p = PEOPLE.get(name, {"color": "#334155", "bg": "#f1f5f9", "initial": name[:1].upper(), "role": ""})
    role_html = f' <span style="color:#888;">{p["role"]}</span>' if p["role"] else ""
    return (
        f'<div style="display:flex;gap:10px;margin:10px 0;align-items:flex-start;">'
        f'<div style="flex:none;width:36px;height:36px;border-radius:8px;background:{p["color"]};'
        f'color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700;">{p["initial"]}</div>'
        f'<div style="max-width:680px;"><div style="font-size:12px;margin-bottom:2px;">'
        f'<b style="color:{p["color"]};">{html.escape(name)}</b>{role_html}</div>'
        f'<div style="background:{p["bg"]};'
        f'border-radius:4px 12px 12px 12px;padding:8px 14px;">{inner}</div></div></div>'
    )


SPEECH_FIXES = [
    # канцеляризмы из документов модель иногда произносит вслух - вырезаем
    ("Целевой эффект: ", ""),
    ("Стоп, бюджет исчерпан, итерации закончены.", "Время на круг вышло, подведём итог."),
]


def clean_speech(text: str) -> str:
    for needle, replacement in SPEECH_FIXES:
        text = text.replace(needle, replacement)
    return text.strip()


msgs_html = []
for m in chat["messages"]:
    text = m["text"]
    if text.startswith("[прикрепил документ:") and text.endswith("]"):
        title = text[len("[прикрепил документ:"):-1].strip()
        if title not in DOCS:
            # модель придумала несуществующий документ (напр. "Валidации
            # глоссария") - пропускаем: рядом всегда есть устная реплика
            continue
        doc_text = DOCS[title]
        inner = (
            f'<div style="font-size:13px;color:#555;margin-bottom:4px;">📎 прикрепил документ</div>'
            f'<details open style="border:1px solid #d1d5db;border-radius:8px;background:#fff;">'
            f'<summary style="cursor:pointer;padding:8px 12px;font-weight:600;color:#374151;">'
            f'{html.escape(title)}</summary>'
            f'<pre style="white-space:pre-wrap;margin:0;padding:10px 14px;border-top:1px solid #e5e7eb;'
            f'font-size:13px;color:#111827;">{html.escape(doc_text)}</pre></details>'
        )
        msgs_html.append(bubble(m["name"], inner))
    else:
        cleaned = clean_speech(text)
        if cleaned:
            msgs_html.append(
                bubble(m["name"], f'<div style="font-size:14.5px;line-height:1.5;">{html.escape(cleaned)}</div>')
            )

# участники: кто реально писал в этом чате + счётчик реплик/вложений
from collections import Counter

counts = Counter(m["name"] for m in chat["messages"])
roster_cards = []
for name in counts:
    p = PEOPLE.get(name, {"color": "#334155", "bg": "#f1f5f9", "initial": name[:1].upper(), "role": ""})
    roster_cards.append(
        f'<div style="display:flex;align-items:center;gap:10px;background:#fff;'
        f'border:1px solid #e5e7eb;border-radius:10px;padding:8px 14px;">'
        f'<div style="flex:none;width:38px;height:38px;border-radius:50%;background:{p["color"]};'
        f'color:#fff;display:flex;align-items:center;justify-content:center;'
        f'font-weight:700;font-size:16px;">{p["initial"]}</div>'
        f'<div><div style="font-weight:600;color:{p["color"]};font-size:14px;">{html.escape(name)}</div>'
        f'<div style="font-size:12px;color:#6b7280;">{html.escape(p["role"] or "участник")}</div></div></div>'
    )
roster_html = (
    '<div style="margin:18px 0 26px;">'
    '<div style="font-size:13px;font-weight:600;color:#6b7280;margin-bottom:10px;">'
    f'УЧАСТНИКИ ({len(roster_cards)})</div>'
    '<div style="display:flex;flex-wrap:wrap;gap:10px;">' + "".join(roster_cards) + "</div></div>"
)

page = (
    "<!doctype html><html><head><meta charset='utf-8'><title>Рабочий чат: продуктовый комитет</title></head>"
    "<body style='font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:860px;"
    "margin:30px auto;padding:0 20px;color:#1a1a2e;background:#fcfcfd;'>"
    "<h1>💬 Виртуальный продуктовый комитет — рабочий чат</h1>"
    "<p style='color:#666;font-size:13.5px;'>Устные реплики сгенерированы LLM строго по фактам реального "
    "прогона; карточки 📎 — дословные тексты документов из трейса (не пересказ).</p>"
    + roster_html + "<hr>" + "".join(msgs_html) + "</body></html>"
)
Path(sys.argv[2] if len(sys.argv) > 2 else "docs/chat.html").write_text(page, encoding="utf-8")
print("OK, сообщений:", len(chat["messages"]))
