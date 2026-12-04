# -*- coding: utf-8 -*-
"""Живой чат комитета: цикл агентов и реплики стримятся в браузер (SSE).

Запуск:
  python scripts/live_chat.py scenarios/пример.yaml            # полный цикл (~10 мин)
  python scripts/live_chat.py scenarios/пример.yaml --reuse-trace  # только чат (~3 мин)
Открыть: http://127.0.0.1:8790

Что видит зритель:
  1. Стадия "цикл": какой агент сейчас думает, готовые документы-карточки.
  2. Стадия "чат": "X печатает..." и реплики, дописывающиеся посимвольно
     (стрим Ollama парсится на лету).
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, StreamingResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # для import dramatize_trace
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

STATE: dict = {"scenario": None, "reuse": False}

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>Живой чат комитета</title>
<style>
 body { font-family: -apple-system, 'Segoe UI', Roboto, sans-serif; max-width: 860px;
        margin: 30px auto; padding: 0 20px; color: #1a1a2e; background: #fcfcfd; }
 .bubble { display: flex; gap: 10px; margin: 10px 0; align-items: flex-start; }
 .avatar { flex: none; width: 36px; height: 36px; border-radius: 8px; color: #fff;
           display: flex; align-items: center; justify-content: center; font-weight: 700; }
 .body { max-width: 680px; }
 .name { font-size: 12px; margin-bottom: 2px; }
 .msg { background: #f1f5f9; border-radius: 4px 12px 12px 12px; padding: 8px 14px;
        font-size: 14.5px; line-height: 1.5; }
 .doc { border: 1px solid #d1d5db; border-radius: 8px; background: #fff; }
 .doc summary { cursor: pointer; padding: 8px 12px; font-weight: 600; color: #374151; }
 .doc pre { white-space: pre-wrap; margin: 0; padding: 10px 14px;
            border-top: 1px solid #e5e7eb; font-size: 13px; }
 .typing { color: #6b7280; font-style: italic; margin: 6px 0 2px 46px; font-size: 13.5px; }
 .typing .dots::after { content: ''; animation: dots 1.2s steps(4) infinite; }
 @keyframes dots { 0% { content: ''; } 25% { content: '.'; } 50% { content: '..'; } 75% { content: '...'; } }
 .stage { margin: 18px 0 8px; font-size: 13px; font-weight: 700; letter-spacing: .06em; color: #6b7280; }
 hr.sep { border: none; border-top: 2px dashed #cbd5e1; margin: 24px 0; }
</style></head><body>
<h1>💬 Виртуальный продуктовый комитет — <span id="mode">live</span></h1>
<p id="status" style="color:#666;font-size:13.5px;">Подключение…</p>
<div class="stage" id="stage"></div>
<div id="chat"></div>
<script>
let es = new EventSource('/events');
let lastSpeaker = null;
const COLORS = {};
function bubble(name, inner) {
  const color = COLORS[name] || '#334155';
  const el = document.createElement('div');
  el.className = 'bubble';
  el.innerHTML = `<div class="avatar" style="background:${color}">${name[0].toUpperCase()}</div>
    <div class="body"><div class="name"><b style="color:${color}">${name}</b></div>${inner}</div>`;
  return el;
}
function setTyping(text) {
  let t = document.getElementById('typing');
  if (!text) { if (t) t.remove(); return; }
  if (!t) { t = document.createElement('div'); t.id = 'typing'; t.className = 'typing';
            document.getElementById('chat').appendChild(t); }
  t.innerHTML = text + ' <span class="dots"></span>';
  t.scrollIntoView({ block: 'end' });
}
es.onmessage = (e) => {
  const d = JSON.parse(e.data);
  if (d.colors) { Object.assign(COLORS, d.colors); return; }
  if (d.stage) { document.getElementById('stage').textContent = d.stage;
                 document.getElementById('mode').textContent = d.mode || ''; return; }
  if (d.typing) { setTyping(d.typing); return; }
  if (d.done) { setTyping(null); const s = document.getElementById('status');
                s.textContent = 'Готово. ' + (d.note || ''); return; }
  setTyping(null);
  const chat = document.getElementById('chat');
  const esc = (t) => t.replace(/&/g,'&amp;').replace(/</g,'&lt;');
  if (d.doc) {
    chat.appendChild(bubble(d.name, `<div class="msg"><details class="doc">
      <summary>📎 ${d.doc}</summary><pre>${esc(d.text)}</pre></details></div>`));
    chat.lastElementChild.scrollIntoView({ block: 'end' });
    return;
  }
  // partial: дописываем последний пузырь того же автора (эффект живого набора);
  // финальная строка фиксирует его. Новый пузырь - только если автор сменился.
  const last = chat.lastElementChild;
  const sameSpeaker = last && last.dataset.speaker === d.name;
  if (sameSpeaker) {
    last.querySelector('.msg').innerHTML = esc(d.text);
    last.dataset.partial = d.partial ? '1' : '';
  } else if (d.partial) {
    const el = bubble(d.name, `<div class="msg">${esc(d.text)}</div>`);
    el.dataset.speaker = d.name; el.dataset.partial = '1';
    chat.appendChild(el);
  } else {
    const el = bubble(d.name, `<div class="msg">${esc(d.text)}</div>`);
    el.dataset.speaker = d.name;
    chat.appendChild(el);
  }
  chat.lastElementChild.scrollIntoView({ block: 'end' });
};
es.onerror = () => { document.getElementById('status').textContent = 'Соединение закрыто'; };
</script></body></html>"""

AGENT_LABELS = {
    "analyst": ("Аналитик", "#2563eb"),
    "critic": ("Критик", "#b91c1c"),
    "editor": ("Редактор", "#15803d"),
    "supervisor": ("Супервайзер", "#7c3aed"),
    "validator": ("Валидатор", "#0f766e"),
}

app = FastAPI()


@app.get("/")
def index() -> HTMLResponse:
    return HTMLResponse(PAGE)


async def sse() -> "AsyncIterator[bytes]":
    """Один клиент = один прогон: цикл агентов -> стрим драматизации."""
    import yaml

    from backend.agents.base import Agent
    from backend.core.state import StateKeys
    from backend.db.engine import get_session_factory, init_db
    from backend.services.pipeline import safe_perform_decision

    scenario = STATE["scenario"]
    situation = " ".join(str(scenario.get("ситуация", "")).split())
    personas = scenario.get("участники") or []
    colors = {p["имя"]: p.get("color") or "#334155" for p in personas}

    def ev(payload: dict) -> bytes:
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")

    yield ev({"colors": colors})
    yield ev({"stage": "ЭТАП 1 · ЦИКЛ АГЕНТОВ", "mode": scenario.get("режим", "full")})

    trace: list[dict] = []
    if not STATE["reuse"]:
        await init_db()
        orig = Agent._call_llm
        events: asyncio.Queue = asyncio.Queue()

        async def traced(self, prompt, system=None):
            label, color = AGENT_LABELS.get(self.name, (self.name, "#334155"))
            colors.setdefault(label, color)
            await events.put({"colors": {label: color}})
            await events.put({"typing": f"🤔 {label} думает…"})
            response = await orig(self, prompt, system)
            trace.append({"agent": self.name, "system": system,
                          "prompt": prompt, "response": response})
            doc_title = {"analyst": "Черновик решения", "critic": "Вердикт ревью",
                         "editor": "Доработанное решение"}.get(self.name)
            if doc_title:
                await events.put({"name": label, "doc": doc_title, "text": response})
            else:
                await events.put({"name": label, "text": response[:200]})
            return response

        Agent._call_llm = traced  # type: ignore[method-assign]

        async def run_pipeline() -> tuple:
            from backend.api.routes.decide import get_retriever

            async with get_session_factory()() as session:
                return await safe_perform_decision(
                    session, situation, scenario.get("домен", "general"),
                    mode=scenario.get("режим", "full"), retriever=get_retriever(),
                )

        task = asyncio.create_task(run_pipeline())
        # пока цикл работает - отдаём события из очереди в браузер
        while not task.done() or not events.empty():
            try:
                item = await asyncio.wait_for(events.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            yield ev(item)
        Agent._call_llm = orig  # type: ignore[method-assign]
        state, error = task.result()
        if error is not None:
            yield ev({"done": True, "note": "Ошибка: " + error.message})
            return
        facts = {
            "ситуация_от_бизнеса": situation,
            "черновик_аналитика": next((c["response"] for c in trace if c["agent"] == "analyst"), ""),
            "вердикт_критика_1_круг": next((c["response"] for c in trace if c["agent"] == "critic"), ""),
            "доработка_редактора": next((c["response"] for c in trace if c["agent"] == "editor"), ""),
            "нарушения_валидатора": state.get(StateKeys.VALIDATOR_ERRORS) or [],
            "итог_супервайзера": state.get(StateKeys.REASONING_LOG) or [],
            "финальное_решение": state.get(StateKeys.DECISION) or "",
        }
    else:
        d = json.loads(Path("docs/trace.json").read_text(encoding="utf-8"))
        facts = {
            "ситуация_от_бизнеса": d["situation"],
            "черновик_аналитика": d["calls"][0]["response"] if d["calls"] else "",
            "вердикт_критика_1_круг": d["calls"][1]["response"] if len(d["calls"]) > 1 else "",
            "доработка_редактора": d["calls"][2]["response"] if len(d["calls"]) > 2 else "",
            "нарушения_валидатора": d.get("validator_errors") or [],
            "итог_супервайзера": d.get("reasoning_log") or [],
            "финальное_решение": d.get("decision") or "",
        }

    # ЭТАП 2: драматизация со стримом - реплики дописываются на лету
    yield ev({"stage": "ЭТАП 2 · БЕСЕДА КОМАНДЫ", "mode": "live"})
    import scripts.dramatize_trace as dt

    dt_prompt = dt.build_prompt(facts, scenario)
    buffer = ""
    async with httpx.AsyncClient(timeout=600) as client:
        async with client.stream("POST", "http://localhost:11434/api/generate", json={
            "model": "qwen2.5:7b", "prompt": dt_prompt,
            "system": "Ты сценарист рабочих чатов. Пишешь естественно и кратко по-русски.",
            "stream": True, "options": {"seed": 42, "temperature": 0.8},
        }) as resp:
            async for chunk in resp.aiter_lines():
                if not chunk:
                    continue
                try:
                    piece = json.loads(chunk).get("response", "")
                except json.JSONDecodeError:
                    continue
                buffer += piece
                lines = buffer.split("\n")
                buffer = lines.pop()  # последняя строка ещё пишется
                for line in lines:
                    name, text = dt.parse_line(line)
                    if name:
                        yield ev({"name": name, "text": text})
                # эффект живого набора: показываем хвост неполной строки
                partial = buffer if ":" in buffer else ""
                if partial:
                    pn, pt = dt.parse_line(partial, partial_ok=True)
                    if pn:
                        yield ev({"typing": f"✍️ {pn} печатает"})
                        yield ev({"name": pn, "text": pt, "partial": True})
    name, text = dt.parse_line(buffer)
    if name:
        yield ev({"name": name, "text": text})
    yield ev({"done": True, "note": "Беседа завершена."})


@app.get("/events")
def events() -> StreamingResponse:
    return StreamingResponse(sse(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--reuse-trace", action="store_true")
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    import yaml

    STATE["scenario"] = yaml.safe_load(args.scenario.read_text(encoding="utf-8"))
    STATE["reuse"] = args.reuse_trace
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
