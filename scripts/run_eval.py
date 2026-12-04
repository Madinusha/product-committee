"""Оценка качества решений: сетка выборок 20/50/100 x режимы -> метрики (NLP-2026, этап 13).

Запуск:
  python scripts/run_eval.py --sample-sizes 20 --modes baseline full
  python scripts/run_eval.py --sample-sizes 20 50 100 --modes baseline glossary tm_hybrid full \
      --out docs/eval_results.json --with-bertscore

Для каждой (выборка, режим): генерирует решения на живом LLM, считает
текстовые метрики против reference_decision из eval_set.json. Выборка
фиксирована seed=42 (первые N после перемешивания) - вложенность сетки
сохраняется: 20 входит в 50, 50 в 100. Чекпоинт после каждой ситуации
(убийство процесса/перезагрузка не теряют прогресс), --resume продолжает.

Выход: JSON с per-pair текстами и метриками + печатная сводная таблица.
"""
import argparse
import asyncio
import json
import random
import sys
from enum import Enum
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from backend.core.state import StateKeys
from backend.db.engine import get_session_factory, init_db
from backend.eval.tables import markdown_table
from backend.eval.text_metrics import compute_text_metrics

DATASETS = Path("backend/data/datasets")
SEED = 42


def _jsonable(value):
    if isinstance(value, Enum):
        return value.value
    raise TypeError(f"не сериализуемо: {type(value)}")


def sample_situations(size: int, eval_set: list[dict]) -> list[dict]:
    """Фиксированная (seed=42) выборка размера N; вложенность 20<50<100."""
    rng = random.Random(SEED)
    idx = list(range(len(eval_set)))
    rng.shuffle(idx)
    return [eval_set[i] for i in idx[:size]]  # префикс перестановки: 20 ⊂ 50 ⊂ 100


def save_checkpoint(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, default=_jsonable), encoding="utf-8")
    tmp.replace(path)


async def run_grid(sample_sizes: list[int], modes: list[str], checkpoint: Path,
                   resume: bool, with_bertscore: bool) -> dict:
    """Прогнать сетку (выборка x режим). Возвращает {size: {mode: {"pairs": [...], "metrics": {...}}}}."""
    from backend.services.pipeline import safe_perform_decision
    from backend.api.routes.decide import get_retriever

    eval_set = json.loads((DATASETS / "eval_set.json").read_text(encoding="utf-8"))
    max_size = max(sample_sizes)

    grid: dict = {}
    done_keys: set[tuple[int, str, int]] = set()
    if resume and checkpoint.exists():
        saved = json.loads(checkpoint.read_text(encoding="utf-8"))
        grid = saved["grid"]
        done_keys = {tuple(k) for k in saved["done_keys"]}
        print(f"Resume: {len(done_keys)} прогонов уже готово", flush=True)

    retriever = None
    needs_retrieval = any(m not in ("baseline", "agents_only") for m in modes)

    async with get_session_factory()() as session:
        for index in range(max_size):
            item = sample_situations(max_size, eval_set)[index]
            # размеры выборок, куда эта ситуация входит (вложенность сетки)
            sizes_here = sorted(s for s in sample_sizes if s > index)
            for mode in modes:
                key = (max_size, mode, index)  # ключ прогона: он один на (ситуация, режим)
                if key in done_keys:
                    continue
                if retriever is None and needs_retrieval:
                    retriever = get_retriever()
                state, error = await safe_perform_decision(
                    session, item["situation"], item.get("domain", "general"),
                    mode=mode, retriever=retriever,
                )
                pair = {
                    "situation": item["situation"],
                    "reference": item["reference_decision"],
                    "decision": (state or {}).get(StateKeys.DECISION) or "",
                    "critic_score": (state or {}).get(StateKeys.CRITIC_SCORE),
                    "error": error.message if error else None,
                }
                for size in sizes_here:
                    grid.setdefault(str(size), {}).setdefault(mode, {"pairs": []})["pairs"].append(pair)
                done_keys.add(key)
            print(f"[{index + 1}/{max_size}] ситуаций обработано (прогонов: "
                  f"{len(done_keys)})", flush=True)
            save_checkpoint(checkpoint, {"grid": grid,
                                         "done_keys": [list(k) for k in done_keys]})

    # метрики по каждой ячейке сетки
    for size, by_mode in grid.items():
        for mode, cell in by_mode.items():
            cell["pairs"].sort(key=lambda p: p["situation"])  # детерминизм
            decisions = [p["decision"] for p in cell["pairs"]]
            references = [p["reference"] for p in cell["pairs"]]
            cell["metrics"] = compute_text_metrics(decisions, references, with_bertscore)
    return grid


def print_summary(grid: dict) -> str:
    rows = []
    for size in sorted(grid, key=int):
        for mode, cell in grid[size].items():
            m = cell["metrics"]
            rows.append([
                size, mode, len(cell["pairs"]),
                *(f"{m[k]:.3f}" if m.get(k) is not None else "-" for k in
                  ("exact_match", "bleu", "chrf", "rouge_l", "meteor", "bertscore_f1")),
            ])
    table = markdown_table(
        ["n", "режим", "пар", "EM", "BLEU", "chrF", "ROUGE-L", "METEOR", "BERT-F1"],
        rows,
    )
    print(table)
    return table


async def main(sample_sizes: list[int], modes: list[str], out: Path | None,
               resume: bool, with_bertscore: bool) -> None:
    await init_db()
    checkpoint = (out.parent if out else Path(".")).parent / "docs" / "eval-checkpoint.json"
    if out is None:
        checkpoint = Path("eval-checkpoint.json")
    grid = await run_grid(sample_sizes, modes, checkpoint, resume, with_bertscore)
    table = print_summary(grid)
    checkpoint.unlink(missing_ok=True)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"summary_markdown": table, "grid": grid},
                                  ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print(f"Результаты: {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample-sizes", type=int, nargs="+", default=[20],
                        help="размеры выборок сетки (20 50 100)")
    parser.add_argument("--modes", nargs="+", default=["baseline", "full"],
                        help="режимы для сравнения")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--with-bertscore", action="store_true",
                        help="тяжёлая метрика BERTScore (multilingual, CPU медленно)")
    args = parser.parse_args()
    asyncio.run(main(args.sample_sizes, args.modes, args.out, args.resume, args.with_bertscore))
