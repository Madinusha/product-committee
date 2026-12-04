# -*- coding: utf-8 -*-
"""Конструктор беседы комитета: один YAML-сценарий -> готовый чат в браузере.

Что делает по шагам:
  1. Прогоняет РЕАЛЬНЫЙ цикл агентов по ситуации из сценария (живой LLM,
     ~5-7 мин на CPU) -> docs/trace.json.  --reuse-trace пропускает шаг.
  2. Драматизирует трейс с вашими персонажами и опорами -> docs/chat.json.
  3. Рендерит Slack-подобную страницу -> docs/chat.html.

Запуск:
  python scripts/make_chat.py scenarios/пример.yaml
  python scripts/make_chat.py scenarios/мой.yaml --reuse-trace   # без нового прогона
Формат сценария - см. scenarios/пример.yaml (ситуация, домен, режим,
участники с характерами, опоры).
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def run(cmd: list[str]) -> None:
    print("$", " ".join(str(c) for c in cmd), flush=True)
    result = subprocess.run([str(c) for c in cmd], cwd=ROOT)
    if result.returncode != 0:
        sys.exit(f"Шаг провалился: {' '.join(str(c) for c in cmd)}")


def main(scenario_path: Path, reuse_trace: bool) -> None:
    import yaml

    scenario = yaml.safe_load(scenario_path.read_text(encoding="utf-8"))
    situation = " ".join(str(scenario.get("ситуация", "")).split())
    if not situation:
        sys.exit("В сценарии нет поля 'ситуация'")
    domain = scenario.get("домен", "general")
    mode = scenario.get("режим", "full")

    if not reuse_trace:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(situation)
            situation_file = f.name
        run([PY, "-u", "scripts/trace_decision.py",
             "--out", "docs/trace.json", "--domain", domain, "--mode", mode,
             "--situation-file", situation_file])

    run([PY, "-u", "scripts/dramatize_trace.py",
         "--trace", "docs/trace.json", "--out", "docs/chat.json",
         "--scenario", scenario_path])
    run([PY, "scripts/render_chat.py", "docs/chat.json", "docs/chat.html"])

    print("\nГотово: docs/chat.html")
    print("Смотреть: http://127.0.0.1:8765/chat.html (если запущен просмотрщик)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenario", type=Path, help="YAML-сценарий (scenarios/*.yaml)")
    parser.add_argument("--reuse-trace", action="store_true",
                        help="не гонять новый цикл агентов, взять существующий docs/trace.json")
    args = parser.parse_args()
    main(args.scenario, args.reuse_trace)
