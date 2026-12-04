"""Ablation-эксперимент: все 8 режимов на eval-наборе -> таблицы для отчёта.

Запуск: python scripts/run_ablation.py --limit 20 --out docs/ablation.md
Требует живой Ollama (оценки Critic'а) и импортированные данные:
  python scripts/add_glossary.py backend/data/datasets/glossary.json
  python scripts/add_cases.py backend/data/datasets/decision_memory.json
Результат: средние метрики по режимам + paired bootstrap против baseline.

Чекпоинты: после каждой ситуации прогресс пишется в ablation-checkpoint.json
(рядом с --out). Прогон на CPU идёт часами, и ноут может уснуть/перезагрузиться:
раньше это теряло весь прогресс. Теперь пауза = просто убить процесс, продолжение:
  python scripts/run_ablation.py --limit 20 --out docs/ablation.md --resume
"""
import argparse
import asyncio
import json
import sys
from enum import Enum
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.agents.critic import Critic
from backend.core.constants import EVAL_MODES
from backend.core.state import StateKeys
from backend.db.engine import get_session_factory, init_db
from backend.eval.ablation import bootstrap_against_baseline, summarize
from backend.eval.tables import markdown_table
from backend.services.pipeline import DecisionPipeline, safe_perform_decision

DATASETS = Path("backend/data/datasets")


def _jsonable(value):
    """State для чекпоинта: Enum -> его значение, остальное как есть."""
    if isinstance(value, Enum):
        return value.value
    raise TypeError(f"не сериализуемо: {type(value)}")


def save_checkpoint(path: Path, done: int, runs_by_mode: dict, backends: dict) -> None:
    payload = {
        "done": done,
        "runs_by_mode": {mode: runs for mode, runs in runs_by_mode.items()},
        "backends": backends,
    }
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, default=_jsonable), encoding="utf-8")
    tmp.replace(path)  # атомарно: убийство процесса между записями не портит файл


def load_checkpoint(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        print(f"Чекпоинт {path} повреждён - начинаю с нуля")
        return None


async def run_experiment(limit: int, checkpoint: Path, resume: bool) -> tuple[dict, dict]:
    """Прогнать eval-ситуации через все режимы. Возвращает (runs_by_mode, backends)."""
    from backend.api.routes.decide import get_retriever

    situations = json.loads((DATASETS / "eval_set.json").read_text(encoding="utf-8"))[:limit]
    if not situations:
        print("eval_set.json пуст - сначала python scripts/prepare_eval_datasets.py")
        sys.exit(1)

    runs_by_mode: dict[str, list] = {mode: [] for mode in EVAL_MODES}
    backends: set[str] = set()
    errors: list[str] = []
    start_index = 0

    saved = load_checkpoint(checkpoint) if resume else None
    if saved and 0 < saved["done"] < len(situations):
        start_index = saved["done"]
        runs_by_mode = {mode: list(runs) for mode, runs in saved["runs_by_mode"].items()}
        backends.update(saved["backends"]["backends"])
        errors.extend(saved["backends"]["errors"])
        print(f"Resume: продолжаю с ситуации {start_index + 1}/{len(situations)}")
    elif saved and saved["done"] >= len(situations):
        print(f"Чекпоинт полон ({saved['done']} ситуаций) - собираю отчёт без новых прогонов")
        return saved["runs_by_mode"], saved["backends"]

    pipeline = DecisionPipeline(retriever=get_retriever())
    judge = Critic()

    async with get_session_factory()() as session:
        for index in range(start_index, len(situations)):
            item = situations[index]
            for mode in EVAL_MODES:
                state, error = await safe_perform_decision(
                    session,
                    item["situation"],
                    item.get("domain", "general"),
                    mode=mode,
                    retriever=pipeline.retriever,
                )
                if state is not None and state.get(StateKeys.CRITIC_SCORE) is None:
                    # режимы без Critic в цикле (baseline, glossary, tm, tm_hybrid)
                    # оцениваю пост-хок тем же судьёй: судья - измеритель, а не
                    # участник конвейера, иначе paired bootstrap против baseline
                    # сравнивал бы None и раздел 4 отчёта всегда пустой
                    state = await judge.process(state)
                runs_by_mode[mode].append(state)
                if state is not None and state.get(StateKeys.RETRIEVAL_BACKEND):
                    backends.add(state[StateKeys.RETRIEVAL_BACKEND])
            if error is not None:
                errors.append(f"#{index}: {error.message}")
            print(f"[{index + 1}/{len(situations)}] {item['situation'][:50]}...", flush=True)
            save_checkpoint(
                checkpoint, index + 1, runs_by_mode,
                {"backends": sorted(backends), "errors": errors},
            )

    checkpoint.unlink(missing_ok=True)  # прогон завершён целиком
    return runs_by_mode, {"backends": sorted(backends), "errors": errors}


def build_report(runs_by_mode: dict, backends: dict) -> str:
    """Собрать Markdown-отчёт: таблица режимов + bootstrap против baseline."""
    summary = {mode: summarize(runs) for mode, runs in runs_by_mode.items()}
    summary_table = markdown_table(
        ["Режим", "avg score", "success", "валидация", "итераций", "ошибок", "n"],
        [
            [mode, m["avg_score"], m["success_rate"], m["validation_rate"],
             m["avg_iterations"], m["errors"], m["n"]]
            for mode, m in summary.items()
        ],
    )

    lines = [
        "# Ablation-эксперимент (8 режимов)",
        "",
        f"Каналы retrieval в прогоне: {', '.join(backends['backends']) or 'нет'}",
        "",
        summary_table,
        "",
        "## Paired bootstrap (score режима vs baseline, 10k итераций, seed=42)",
        "",
    ]
    if backends["errors"]:
        lines.append(f"Ошибки прогонов: {len(backends['errors'])}")
    for pair_name, report in bootstrap_against_baseline(runs_by_mode):
        lines.append(
            f"- **{pair_name}**: mean_diff={report['mean_diff']}, "
            f"CI95={report['ci95']}, p={report['p_value']}, "
            f"значимо={'да' if report['significant'] else 'нет'} (пар: {report['n_pairs']})"
        )
    return "\n".join(lines) + "\n"


async def main(limit: int, out: Path | None, resume: bool) -> None:
    await init_db()
    checkpoint = out.with_name("ablation-checkpoint.json") if out else Path("ablation-checkpoint.json")
    runs_by_mode, backends = await run_experiment(limit, checkpoint, resume)
    report = build_report(runs_by_mode, backends)
    print(report)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
        print(f"Отчёт сохранён: {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=10, help="сколько ситуаций из eval_set")
    parser.add_argument("--out", type=Path, default=None, help="куда сохранить Markdown")
    parser.add_argument("--resume", action="store_true",
                        help="продолжить с чекпоинта (переживает перезагрузку)")
    args = parser.parse_args()
    asyncio.run(main(args.limit, args.out, args.resume))
