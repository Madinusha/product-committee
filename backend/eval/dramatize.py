"""Драматизация трейса: факты прогона агентов -> реплики рабочей команды.

Ядро без I/O: build_prompt() и normalize_chat() переиспользуют API (/chat),
CLI (scripts/dramatize_trace.py) и SSE-версия (scripts/live_chat.py).

Два принципа:
- факты (оценки, замечания, тексты решений) берутся из трейса и не искажаются;
- качество РЕЧИ не доверяется модели: normalize_chat() детерминированно
  убирает тех-артефакты, перепривязывает документы к их реальным авторам
  и ставит итоговое решение последним.
"""
import json
import re

DEFAULT_PERSONAS = [
    {"имя": "Супервайзер", "agent": "supervisor", "роль": "тимлид",
     "style": "вежливо ведёт обсуждение, подводит итоги",
     "color": "#7c3aed", "avatar": "🧭"},
    {"имя": "Аналитик", "agent": "analyst", "роль": "аналитик",
     "style": "делает черновик решения, гордится цифрами",
     "color": "#2563eb", "avatar": "📊"},
    {"имя": "Валидатор", "agent": "validator", "роль": "проверка стандартов",
     "style": "дотошный, вежливо занудствует про глоссарий",
     "color": "#0f766e", "avatar": "🧐"},
    {"имя": "Критик", "agent": "critic", "роль": "ревьюер",
     "style": "строгий, хвалит и критикует по делу, называет оценки",
     "color": "#b91c1c", "avatar": "🔎"},
    {"имя": "Редактор", "agent": "editor", "роль": "доработка",
     "style": 'спокойный, "ок, сейчас поправлю"',
     "color": "#15803d", "avatar": "✏️"},
]

DOC_TITLES = {"analyst": "Черновик решения", "critic": "Вердикт ревью",
              "editor": "Доработанное решение"}
FINAL_DOC = "Итоговое решение"

_ATTACHMENT = re.compile(r"\[?\s*прикрепил документ\s*:?\s*([^\]\n]+?)\s*\]?\s*$", re.I)
_ATTACHMENT_FULL = re.compile(r"\[?\s*прикрепил документ\s*:?\s*[^\]\n]+\s*\]?", re.I)  # для вырезания из речи
# модель почти всегда выносит маркер вложения на отдельную строку БЕЗ имени автора
_ATTACHMENT_LINE = re.compile(r"^\s*[\[(«]?\s*прикрепил документ", re.I)
_STEP_LABEL = {"analyst": "Аналитик подготовил черновик решения",
               "critic": "Критик выдал вердикт",
               "editor": "Редактор доработал решение по замечаниям"}

# тех-артефакты, которые 7B-модель переносит в "устную речь" из reasoning_log
_TECH_NOISE = (
    re.compile(r"\(\s*engine\s*=[^)]*\)"),                                   # (engine=ollama)
    re.compile(r"\(\s*use_critic\s*=[^)]*\)\s*[.,:]?\s*", re.I),             # (use_critic=True, use_editor=True)
    re.compile(r"\buse_(?:critic|editor)\s*=\s*(?:True|False)\b\s*,?\s*", re.I),
    re.compile(r"\b(?:budget|mode|overall|score|critic_score)\s*=\s*[\d.]+", re.I),
    re.compile(r"(?:стоп,?\s*)?бюджет\w*\s+исчерпан\w*,?\s*итерации\s*\d*\s*[.,:]?\s*", re.I),
)


def discussion_log(calls: list[dict], reasoning_log: list[str]) -> dict:
    """Ход обсуждения человеческим языком - вместо сырого reasoning_log с флагами."""
    stop = next((line for line in reversed(reasoning_log) if "стоп" in line.lower()), "")
    if "success" in stop:
        outcome = "обсуждение завершено, решение принято командой"
    elif "budget" in stop:
        outcome = "время на обсуждение вышло, зафиксировали лучшую версию решения"
    else:
        outcome = "обсуждение завершено"
    return {"шаги": [_STEP_LABEL.get(c["agent"], "Проверка стандартов") for c in calls],
            "завершение": outcome}


def facts_from_trace(calls: list[dict], situation: str, decision: str,
                     validator_errors: list[dict], reasoning_log: list[str]) -> dict:
    """Компактная выжимка трейса для промпта драматизации."""
    return {
        "ситуация_от_бизнеса": situation,
        "ход_обсуждения": discussion_log(calls, reasoning_log),
        "черновик_аналитика": next((c["response"] for c in calls if c["agent"] == "analyst"), ""),
        "вердикт_критика_1_круг": next((c["response"] for c in calls if c["agent"] == "critic"), ""),
        "доработка_редактора": next((c["response"] for c in calls if c["agent"] == "editor"), ""),
        "нарушения_валидатора": validator_errors or [],
        "финальное_решение": decision or "",
    }


def documents_from_trace(calls: list[dict]) -> dict[str, str]:
    """Документы-вложения чата: дословные ответы агентов по названием."""
    docs: dict[str, str] = {}
    for call in calls:
        title = DOC_TITLES.get(call["agent"])
        if title and title not in docs:
            docs[title] = call["response"]
    return docs


def build_prompt(facts: dict, scenario: dict | None = None) -> str:
    """Промпт драматизации: участники и опоры - из сценария, факты - из трейса."""
    personas = (scenario or {}).get("участники") or DEFAULT_PERSONAS
    roster = "\n".join(
        f"- {p['имя']} ({p.get('роль', '')}) - {p.get('style', '')}" for p in personas
    )
    names_line = ", ".join(p["имя"] for p in personas)
    first_speaker = next(
        (p["имя"] for p in personas if p.get("agent") == "supervisor"), personas[0]["имя"]
    )

    anchors = (scenario or {}).get("опоры") or []
    anchors_block = (
        "\nОпоры сценария (обязательны):\n" + "\n".join(f"- {a}" for a in anchors)
    ) if anchors else ""

    return f"""Ты пишешь сценарий переписки в рабочем Slack продуктовой команды.
Команда "виртуальный продуктовый комитет" обсуждает реальную задачу и приходит к решению.

Участники (пиши от их лица, имена использовать точно как даны):
{roster}

ФАКТЫ прогона (суть и цифры - строго отсюда, ничего не выдумывать):
{json.dumps(facts, ensure_ascii=False, indent=1)}

ГЛАВНОЕ ПРАВИЛО - разделение речи и документов:
- В репликах говорят ТОЛЬКО живой устной речью, как люди в чате. НИКТО никогда не произносит вслух формулировки из документов ("Целевой эффект:", "Замер:", "guardrail:").
- Документы прикладываются вложением: отдельная строка РОВНО в формате
  ИМЯ: [прикрепил документ: НАЗВАНИЕ]
  где НАЗВАНИЕ одно из: "Черновик решения", "Вердикт ревью", "Доработанное решение", "Итоговое решение".
  Черновик прикладывает тот, кто готовит черновик; вердикт - кто делает ревью; доработку - кто правит; итоговое решение - ведущий.
- Перед вложением - короткая реплика-анонс ("набросал черновик, поглядите", "вот мой вердикт", "поправил, вот новая версия").
- Цифры из документов в разговоре упоминают разговорно ("семёрка в итоге", "отток 6 на 3 тянем за квартал").

ЖЁСТКИЕ требования:
1. Формат строки: ИМЯ: сообщение. Одна строка = одно сообщение.
2. Живой человеческий язык ПОЛНЫМИ предложениями: приветствия, реакции друг на друга ("о, обоснованность 8 - сильно", "хм, а сроки?", "+", "принял"), лёгкая ирония уместна. Речь каждого - в его характере из списка участников.
3. Кто делает ревью - называет оценки разговорно: "обоснованность 8 из 10, реализуемость 7, риски 6, терминология 9 - итого 7" и пересказывает замечания нормальным языком ("нет сроков и ресурсов - так в прод не пойдёт").
4. Кто проверяет стандарты - говорит про термины глоссария как про норму компании: "по нашему глоссарию надо оперировать Logo Churn и Revenue Churn, а в тексте их нет".
5. ЗАПРЕЩЕНО: технические артефакты (use_critic, budget=, итерации, mode, JSON, engine), канцеляризмы из документов в устных репликах, имена вне списка ({names_line}).
6. Первое сообщение - {first_speaker} выкладывает задачу (перескажи ситуацию своими словами полностью).
7. Порядок - как в "ход_обсуждения" из фактов; завершает ведущий вложением [Итоговое решение].
8. 14-20 сообщений (вложения считаются сообщениями). Без markdown, максимум один эмодзи на сообщение.{anchors_block}

Пиши только строки чата, без вступлений и пояснений."""


def parse_line(line: str, partial_ok: bool = False) -> tuple[str | None, str]:
    """'Имя: текст' -> (имя, текст); мусор -> (None, '').

    partial_ok=True для стриминга: строка ещё пишется, текст может быть
    неполным - возвращаем его до последнего целого слова.
    """
    line = line.strip().lstrip("-•* ").strip()
    if ":" not in line:
        return (None, "")
    name, _, msg = line.partition(":")
    msg = msg.strip()
    if not msg and not partial_ok:
        return (None, "")
    if partial_ok and " " in msg:
        msg = msg[: msg.rfind(" ")]
    return (name.strip(), msg)


def parse_chat(text: str) -> list[dict]:
    """Сырой вывод модели -> [{name, text}].

    Маркер вложения на отдельной строке относится к предыдущей реплике
    (иначе "[прикрепил документ" принимался за имя автора).
    """
    messages: list[dict] = []
    for line in text.splitlines():
        if _ATTACHMENT_LINE.match(line) and messages:
            messages[-1]["text"] += "\n" + line.strip()
            continue
        name, msg = parse_line(line)
        if name:
            messages.append({"name": name, "text": msg})
    return messages


def clean_speech(text: str) -> str:
    """Убрать тех-артефакты из устной реплики; '' - если реплика не осмысленна."""
    for pattern in _TECH_NOISE:
        text = pattern.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([.,:;!?])", r"\1", text)  # "слово ." -> "слово."
    text = text.strip(" ,;:[]")
    if len(text.split()) < 2 or len(text) < 8:
        return ""
    return text[0].upper() + text[1:]


_ROLE_PHASE = {"supervisor": 0, "analyst": 1, "validator": 2, "critic": 3, "editor": 4}
_FINAL_PHASE = 6  # повторные реплики ведущего (итог, благодарность) закрывают беседу


def normalize_chat(
    messages: list[dict], personas: list[dict],
    expected_docs: set[str] | None = None, situation: str = "",
) -> list[dict]:
    """Привести сырой вывод модели к виду "речь + документы" в хронологии цикла.

Модель 7B путает порядок и тащит в речь тех-артефакты, поэтому порядок не
доверяется ей, а восстанавливается детерминированно:

- фаза реплики = max(очередь роли, текущая фаза): роль не говорит раньше своей
  очереди (Аналитик -> Валидатор -> Критик -> Редактор), а реакции не
  "откатываются" назад; повторные реплики ведущего закрывают беседу;
- документы вставляются в свои точки хронологии: черновик - после реплик
  Аналитика, вердикт - после первого круга Критика, правка - после Редактора;
  если модель документ не прислала, он всё равно попадает в беседу
  (expected_docs - документы, реально существующие в трейсе);
- итоговое решение - всегда последним; первым сообщением - задача ведущего.
"""
    by_agent = {p["agent"]: p["имя"] for p in personas if p.get("agent")}
    by_name = {name: agent for agent, name in by_agent.items()}
    expected = set(expected_docs or ())
    fallback_name = next(iter(by_agent.values()), "")

    lines: list[dict] = []
    phases: list[int] = []
    current = 0
    seen_roles: set[str] = set()
    final_announcement = ""
    for message in messages:
        name = (message.get("name") or "").strip()
        text = message.get("text") or ""
        match = _ATTACHMENT.search(text)
        title = match.group(1).strip(" .,:") if match else None
        speech = clean_speech(_ATTACHMENT_FULL.sub("", text))
        if title == FINAL_DOC:
            final_announcement = final_announcement or speech
            continue
        if not speech:
            continue
        agent = by_name.get(name)
        if title in expected and title != FINAL_DOC:
            # реплика-анонс документа принадлежит его владельцу: модель часто
            # подписывает чужой анонс другим участником
            owner = next((role for role, doc in DOC_TITLES.items() if doc == title), None)
            if owner in by_agent:
                name, agent = by_agent[owner], owner
        repeated = next(
            (k for k, kept in enumerate(lines)
             if kept["name"] == name
             and (speech.lower() in kept["text"].lower() or kept["text"].lower() in speech.lower())),
            None,
        )
        if repeated is not None:
            # модель повторила мысль того же автора целиком или первым предложением:
            # оставляем одну (более длинную) версию
            if len(speech) > len(lines[repeated]["text"]):
                lines[repeated]["text"] = speech
            continue
        if agent == "supervisor" and agent in seen_roles:
            phase = _FINAL_PHASE
        elif agent in _ROLE_PHASE:
            phase = max(_ROLE_PHASE[agent], current)
            current = phase
        else:
            phase = current  # неизвестный автор остаётся на месте
        seen_roles.add(agent)
        lines.append({"name": name, "text": speech})
        phases.append(phase)

    order = sorted(range(len(lines)), key=lambda i: (phases[i], i))
    ordered = [lines[i] for i in order]
    ordered_phases = [phases[i] for i in order]

    def last(where) -> int:
        return max((k for k in range(len(ordered)) if where(k)), default=-1)

    after: dict[int, list[str]] = {}  # позиция -> какие документы вставить после неё

    def place(position: int, title: str) -> None:
        if title in expected:
            after.setdefault(position, []).append(title)

    # порядок place-вызовов = порядок документов внутри одной позиции
    place(last(lambda k: ordered_phases[k] <= 1), "Черновик решения")
    verdict_position = last(lambda k: ordered_phases[k] <= 3)
    place(verdict_position, "Вердикт ревью")
    editor_name = by_agent.get("editor")
    has_editor = any(line["name"] == editor_name for line in ordered)
    place(last(lambda k: ordered[k]["name"] == editor_name) if has_editor else verdict_position,
          "Доработанное решение")
    result: list[dict] = []
    for k, line in enumerate(ordered):
        for title in after.get(k - 1, []):
            result.append(_attachment(title, by_agent, fallback_name))
        result.append(line)
    for title in after.get(len(ordered) - 1, []):
        result.append(_attachment(title, by_agent, fallback_name))

    final_owner = by_agent.get("supervisor") or fallback_name
    if situation and "supervisor" not in seen_roles:
        result.insert(0, {"name": final_owner, "text": situation})
    if final_announcement:
        result.append({"name": final_owner, "text": final_announcement})
    if FINAL_DOC in expected:
        result.append(_attachment(FINAL_DOC, by_agent, fallback_name))
    return result


def _attachment(title: str, by_agent: dict[str, str], fallback_name: str) -> dict:
    owner_role = next((agent for agent, name in DOC_TITLES.items() if name == title), "supervisor")
    return {"name": by_agent.get(owner_role) or fallback_name,
            "text": f"[прикрепил документ: {title}]"}
