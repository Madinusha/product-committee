"""Страница 9: оценка качества решений - метрики, сравнение режимов, графики (NLP-2026).

Форма запускает POST /evaluate (маленькие выборки, синхронно) или
/evaluate/batch (Celery, большие); история и Plotly-графики по метрикам.
"""
import json

import plotly.graph_objects as go
import streamlit as st
from lib import api_request, auth_guard

st.set_page_config(page_title="Качество решений", page_icon=None, layout="wide", initial_sidebar_state="expanded")
auth_guard()
st.title(" Оценка качества решений")

st.markdown(
    'Насколько тексты решений близки к эталонным. Каждый режим сравнивается с эталонами по метрикам BLEU, '
    'chrF, ROUGE-L, METEOR — так видно, какой состав команды пишет лучше.')
st.markdown(
    "Текстовые метрики решений против эталонов (BLEU, chrF, ROUGE-L, METEOR, EM). "
    "Выборка фиксирована seed=42: 20 ⊂ 50 ⊂ 100 - результаты сравнимы между запусками."
)

col1, col2, col3 = st.columns(3)
with col1:
    mode = st.selectbox("Режим", ["full", "baseline", "glossary", "tm", "tm_hybrid",
                                  "agents_only", "tm_hybrid_critic", "tm_hybrid_editor"])
with col2:
    size = st.selectbox("Размер выборки", [3, 5, 10])
with col3:
    st.markdown("&nbsp;")
    launch = st.button("Запустить оценку", type="primary", use_container_width=True)

if launch:
    with st.spinner(f"Комитет решает {size} ситуаций (режим {mode})..."):
        response = api_request("POST", "/evaluate", json={"mode": mode, "sample_size": size})
    if response.status_code == 200:
        body = response.json()
        st.success(f"Готово за {body['evaluation_time']}с (id={body['id']})")
        st.metric("BLEU", round(body["metrics"].get("bleu") or 0, 2))
    else:
        st.error(f"Ошибка API ({response.status_code}): {response.text[:200]}")

# --- история прогонов + график ---

history = api_request("GET", "/evaluate/history")
if history.status_code == 200:
    entries = history.json()["entries"]
    if not entries:
        st.info("История пуста - запустите первую оценку выше.")
        st.stop()
    st.subheader("История прогонов")
    st.dataframe(
        [{
            "id": e["id"], "режим": e["mode"], "n": e["sample_size"],
            **{k: round(v, 3) for k, v in e["metrics"].items() if v is not None},
            "время, с": e["evaluation_time"],
        } for e in entries],
        use_container_width=True, hide_index=True,
    )

    # CSV-экспорт истории (бонус из задания)
    import csv
    import io

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "режим", "n", "модель"] + [
        k for k in ("exact_match", "bleu", "chrf", "rouge_l", "meteor", "bertscore_f1")
    ] + ["время_с", "создано"])
    for e in entries:
        writer.writerow(
            [e["id"], e["mode"], e["sample_size"], e["model_name"]]
            + [e["metrics"].get(k) for k in
               ("exact_match", "bleu", "chrf", "rouge_l", "meteor", "bertscore_f1")]
            + [e["evaluation_time"], e["created_at"]]
        )
    st.download_button(
        "⬇ Скачать историю (CSV)", buf.getvalue().encode("utf-8"),
        file_name="evaluation_history.csv", mime="text/csv",
    )

    st.subheader("Метрики по режимам")
    metric_names = ["bleu", "chrf", "rouge_l", "meteor", "exact_match"]
    modes_present = sorted({e["mode"] for e in entries}, key=lambda m: entries and 0)
    # берём последний прогон каждого (режим, n)
    latest: dict[tuple, dict] = {}
    for e in entries:  # история уже от новых к старым
        latest.setdefault((e["mode"], e["sample_size"]), e)
    fig = go.Figure()
    for metric in metric_names:
        xs, ys = [], []
        for (m, n), e in sorted(latest.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            if e["metrics"].get(metric) is not None:
                xs.append(f"{m}\nn={n}")
                ys.append(e["metrics"][metric])
        if xs:
            fig.add_trace(go.Bar(name=metric.upper(), x=xs, y=ys))
    fig.update_layout(barmode="group", height=420,
                      title="Текстовые метрики: последний прогон каждой (режим, выборка)")
    st.plotly_chart(fig, use_container_width=True)
else:
    st.error(f"Ошибка API: {history.status_code}")
