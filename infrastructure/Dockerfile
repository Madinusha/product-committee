# Multi-stage: builder ставит зависимости через Poetry, runtime забирает готовый venv
FROM python:3.12-slim AS builder

# 2.5.1: poetry.lock сгенерирован этой версией - 2.1.3 считает content-hash
# иначе и падает с "pyproject.toml changed significantly since poetry.lock"
ENV POETRY_VERSION=2.5.1 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=1

RUN pip install "poetry==${POETRY_VERSION}"

WORKDIR /app
COPY pyproject.toml poetry.lock ./
RUN poetry install --only main --no-root

# torch из PyPI для linux - сборка с CUDA 13: при импорте подгружает cuBLAS, и на CPU без
# нужных инструкций (i7-1165G7) процесс падает "Illegal instruction". Стенд работает на CPU,
# поэтому torch заменяем на CPU-сборку той же версии, а nvidia-*/triton выкидываем (-3 ГБ).
RUN TORCH_VERSION=$(poetry run python -c "import tomllib, pathlib; \
        lock = tomllib.loads(pathlib.Path('poetry.lock').read_text(encoding='utf-8')); \
        print(next(p['version'] for p in lock['package'] if p['name'] == 'torch'))") \
    && poetry run pip install --quiet --index-url https://download.pytorch.org/whl/cpu \
        --force-reinstall --no-deps "torch==${TORCH_VERSION}" \
    && poetry run pip uninstall -y -q $(poetry run pip list 2>/dev/null | grep -i -E '^(nvidia-|triton |cuda-)' | awk '{print $1}') \
    && poetry run python -c "import torch, sentence_transformers; print('torch', torch.__version__, 'cpu ok')"

FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY backend ./backend
COPY scripts ./scripts
COPY run.py pyproject.toml poetry.lock README.md ./

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000
CMD ["python", "run.py"]
