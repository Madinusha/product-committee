"""Страница 8: evaluation - метрики поиска и подбор порога похожести."""
import subprocess
import sys

import streamlit as st
from lib import auth_guard

st.set_page_config(page_title="Evaluation", page_icon=None, initial_sidebar_state="expanded")
auth_guard()
st.title(" Проверка системы")

st.markdown(
    'Служебные проверки качества системы: '
    'эксперимент по поиску (насколько точно находятся нужные кейсы) и подбор порога похожести.')

st.subheader("Retrieval-эксперимент (Recall@k / MRR)")
st.markdown(
    "Каналы BM25 / векторный / гибридный RRF на парах запрос-эталон "
    "(backend/data/datasets/retrieval_pairs.json). Запуск:"
)
st.code("python scripts/eval_retrieval.py --limit 200", language="bash")
if st.button("Запустить эксперимент (BM25-канал доступен всегда)"):
    result = subprocess.run(
        [sys.executable, "scripts/eval_retrieval.py", "--limit", "100"],
        capture_output=True, text=True, timeout=600,
    )
    st.code(result.stdout or result.stderr, language="text")

st.subheader("Калибровка порога similarity (0.7)")
st.markdown("Требует установленных эмбеддингов (poetry install):")
st.code("python scripts/calibrate_threshold.py --samples 100", language="bash")
