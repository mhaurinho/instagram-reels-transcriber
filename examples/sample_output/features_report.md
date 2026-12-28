# Relatório de Ciência de Dados — 2026-12-28

- Reels no Feature Store: 6
- Reels com baseline do criador (`>=2` Reels): 6
- Comentários/respostas no dataset: 23
- Nota metodológica: Correlações exigem n >= 5; p-values de Mann-Whitney exigem >= 5 em cada grupo.

## Correlações de Spearman vs. `log_lift_vs_median`

| Feature | n | Spearman rho |
|---|---|---|
| `cuts_per_min` | 6 | **+0.8407** |
| `mention_count` | 6 | **+0.8402** |
| `comment_to_like_ratio` | 6 | **+0.8117** |
| `controversy_score` | 6 | **+0.8117** |
| `scene_cuts` | 6 | **+0.7827** |
| `leading_silence_sec` | 6 | **-0.7500** |
| `first_cut_sec` | 6 | **-0.6088** |
| `caption_len` | 6 | **+0.4928** |
| `hashtag_count` | 6 | **+0.3985** |
| `wpm` | 6 | **+0.3479** |
| `duration` | 6 | **-0.3189** |
| `transcript_len` | 6 | **-0.2319** |
| `sentiment_entropy` | 6 | **-0.0896** |
| `cta_count` | 6 | **+0.0000** |

## Lifts não-paramétricos (Mann-Whitney U)

| Regra | n(True)/n(False) | Lift mediana | Rank-biserial | p-value |
|---|---|---|---|---|
| `first_cut_lt_2s` | 4/2 | **2.07x** | +0.625 | n/d (baixo poder) |
| `no_leading_silence` | 2/4 | **2.16x** | +0.625 | n/d (baixo poder) |
| `has_question_hook` | 2/4 | **4.35x** | +1.000 | n/d (baixo poder) |
| `has_cta` | 2/4 | **1.96x** | +0.000 | n/d (baixo poder) |

## Bigramas distintivos (PMI)

_Sem bigramas recorrentes (min_count=2) ainda._

## Intenções de comentários (LLM)

- `praise`: 7
- `question`: 5
- `tag_friend`: 4
- `support_complaint`: 3
- `objection`: 2
- `cta_request`: 1
- `neutral`: 1
- Marcados como irônicos: 2
