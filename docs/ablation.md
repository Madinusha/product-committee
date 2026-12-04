# Ablation-эксперимент (8 режимов)

Каналы retrieval в прогоне: bm25, hybrid, none

| Режим | avg score | success | валидация | итераций | ошибок | n |
| --- | --- | --- | --- | --- | --- | --- |
| baseline | 6.65 | 1.00 | 0.00 | 0.00 | 0 | 20 |
| glossary | 6.05 | 1.00 | 0.00 | 0.00 | 0 | 20 |
| tm | 6.70 | 1.00 | 0.00 | 0.00 | 0 | 20 |
| tm_hybrid | 6.80 | 1.00 | 0.00 | 0.00 | 0 | 20 |
| agents_only | 6.90 | 0.70 | 0.85 | 1.25 | 0 | 20 |
| tm_hybrid_critic | 6.35 | 0.00 | 0.00 | 0.00 | 0 | 20 |
| tm_hybrid_editor | 6.25 | 0.00 | 0.00 | 1.00 | 0 | 20 |
| full | 6.80 | 0.00 | 0.00 | 1.35 | 0 | 20 |

## Paired bootstrap (score режима vs baseline, 10k итераций, seed=42)

- **glossary vs baseline**: mean_diff=-0.6, CI95=(-1.55, 0.25), p=0.2014, значимо=нет (пар: 20)
- **tm vs baseline**: mean_diff=0.05, CI95=(-0.5, 0.55), p=0.8688, значимо=нет (пар: 20)
- **tm_hybrid vs baseline**: mean_diff=0.15, CI95=(-0.4, 0.6), p=0.6072, значимо=нет (пар: 20)
- **agents_only vs baseline**: mean_diff=0.25, CI95=(-0.1, 0.6), p=0.1958, значимо=нет (пар: 20)
- **tm_hybrid_critic vs baseline**: mean_diff=-0.3, CI95=(-1.1, 0.4), p=0.4758, значимо=нет (пар: 20)
- **tm_hybrid_editor vs baseline**: mean_diff=-0.4, CI95=(-1.15, 0.25), p=0.2874, значимо=нет (пар: 20)
- **full vs baseline**: mean_diff=0.15, CI95=(-0.4, 0.6), p=0.5854, значимо=нет (пар: 20)
