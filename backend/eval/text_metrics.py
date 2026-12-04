"""Текстовые метрики качества решений: решение vs эталон (NLP-2026, этап 13).

Метрики (чистые функции над парами текстов):
- BLEU (sacrebleu, корпусный)
- chrF (sacrebleu, chrF++)
- ROUGE-L (rouge-score)
- METEOR (nltk; для русского работает без синонимов wordnet - как
  усреднённое точность/полнота по леммам, оговорка в отчёте)
- Exact Match (полное совпадение нормализованных текстов)
- BERTScore (опционально: тяжёлая multilingual-модель, включается флагом
  --with-bertscore в раннере; в тестах и лёгком режиме отключена)

Все внешние библиотеки импортируются лениво: модуль доступен без них
(возвращает None по отсутствующей метрике, а не падает).
"""
import logging
import re
import unicodedata

logger = logging.getLogger("backend.eval")

_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Нормализация для EM: юникод-NFC, нижний регистр, схлопнутые пробелы."""
    return _WS.sub(" ", unicodedata.normalize("NFC", text).strip().lower())


def exact_match(decision: str, reference: str) -> float:
    """1.0 при совпадении нормализованных текстов, иначе 0.0."""
    return float(normalize(decision) == normalize(reference))


def bleu_score(decisions: list[str], references: list[str]) -> float | None:
    """Корпусный BLEU (0-100, sacrebleu); None, если библиотеки нет."""
    try:
        import sacrebleu
    except ImportError:
        return None
    return sacrebleu.corpus_bleu(decisions, [references]).score


def chrf_score(decisions: list[str], references: list[str]) -> float | None:
    """chrF++ (0-100, sacrebleu)."""
    try:
        import sacrebleu
    except ImportError:
        return None
    return sacrebleu.corpus_chrf(decisions, [references], word_order=2).score


def rouge_l(decisions: list[str], references: list[str]) -> float | None:
    """Средний ROUGE-L F1 (0-1, rouge-score)."""
    try:
        from rouge_score import rouge_scorer
    except ImportError:
        return None
    scorer = rouge_scorer.RougeScorer(["rougeL"], use_stemmer=True)
    scores = [
        scorer.score(ref, dec)["rougeL"].fmeasure
        for dec, ref in zip(decisions, references, strict=True)
    ]
    return sum(scores) / len(scores) if scores else None


def meteor_score(decisions: list[str], references: list[str]) -> float | None:
    """Средний METEOR (0-1, nltk). Для русского - без wordnet-синонимов."""
    try:
        # в свежих nltk функция называется meteor_score (алиаса meteor нет)
        from nltk.translate.meteor_score import meteor_score
    except ImportError:
        return None
    scores = [
        meteor_score([_WS.sub(" ", ref).split()], _WS.sub(" ", dec).split())
        for dec, ref in zip(decisions, references, strict=True)
    ]
    return sum(scores) / len(scores) if scores else None


def bertscore(decisions: list[str], references: list[str], lang: str = "ru") -> dict | None:
    """BERTScore F1 (0-1): тяжёлая multilingual-модель, только по явному флагу.

    Возвращает {"f1": среднее, "per_pair": [...]} - раннеру нужен per_pair
    для bootstrap. None, если bert-score не установлен.
    """
    try:
        import torch
        from bert_score import score as bs_score
    except ImportError:
        return None
    f1 = bs_score(decisions, references, lang=lang,
                  device="cuda" if torch.cuda.is_available() else "cpu",
                  verbose=False)[2]
    return {"f1": float(f1.mean()), "per_pair": [float(x) for x in f1]}


def compute_text_metrics(
    decisions: list[str], references: list[str], with_bertscore: bool = False
) -> dict[str, float | None]:
    """Все метрики разом; пары списков равной длины. None = метрика недоступна."""
    if len(decisions) != len(references):
        raise ValueError(f"пары не совпадают: {len(decisions)} vs {len(references)}")
    result: dict[str, float | None] = {
        "exact_match": sum(exact_match(d, r) for d, r in zip(decisions, references, strict=True))
        / len(decisions),
        "bleu": bleu_score(decisions, references),
        "chrf": chrf_score(decisions, references),
        "rouge_l": rouge_l(decisions, references),
        "meteor": meteor_score(decisions, references),
    }
    if with_bertscore:
        bs = bertscore(decisions, references)
        result["bertscore_f1"] = bs["f1"] if bs else None
    return result
