# Benchmarks, Métricas de Sucesso e Confiança

Este documento separa com transparência:
1. **Benchmarks sintéticos** (reproduzíveis no CI, sem internet e sem credenciais) — detectam regressões de lógica, NLP, estatística, SNA e `ffmpeg`.
2. **Telemetria real** (medida em Reels públicos reais) — mede latência, taxa de sucesso de API/scraping e limites práticos.

> **Importante:** um benchmark sintético **não** substitui testes reais nem mede bloqueio/429 do Instagram ou ironia pesada em comentários reais.

## 1. Como rodar o benchmark sintético

```bash
python3 scripts/eval_synthetic.py
python3 scripts/eval_synthetic.py --check   # modo quality gate (sai com código 1 se cair abaixo da meta)
python3 scripts/eval_synthetic.py --json
```

O workflow de CI (`.github/workflows/ci.yml`) instala `ffmpeg` e roda `eval_synthetic.py --check` automaticamente em Python 3.11 e 3.12, publicando a tabela no *Step Summary* do PR.

## 2. O que é validado no conjunto sintético (`tests/fixtures/synthetic_eval.json`)

- **Sentimento (core, PT-BR + EN):** 48 frases rotuladas (`positive`, `neutral`, `negative`), cobrindo negações compostas, emojis (incluindo `❤️`), gírias, saudações neutras e reclamações de produto/app. Meta: **Macro-F1 ≥ 0.90**.
- **Sentimento (ironia, diagnóstico):** 6 frases irônicas medidas *separadamente* e exibidas com transparência para registrar onde o léxico puro falha (motivação para usar `--analyze-llm`).
- **Perguntas da audiência:** 24 casos entre perguntas reais e frases declarativas com `"como"`, `"quando"`, `"what a"`, `"when I was"`. Meta: **F1 ≥ 0.90**.
- **Text mining & Unicode (PT-BR / EN / AR):** Meta: **100% recall** dos termos esperados e **0% vazamento** de stopwords/ruído.
- **Deduplicação Jaccard:** detecta cópias longas sem colapsar elogios curtos.
- **SNA & Estatística:** 3 criadores sintéticos × 4 Reels com outliers conhecidos (MAD), `reply_to`, audiência cruzada e velocidade de snapshot (`likes/h`). Meta: **Precision = 1.00 / Recall = 1.00**.
- **Vídeo/Áudio sintético real (`ffmpeg lavfi`):** gera um MP4 de 6s com 2 cortes exatos (`2.0s` e `4.0s`) + `0.5s` de silêncio inicial e valida `probe_duration`, `detect_scene_cuts`, `detect_leading_silence` e `extract_frames(..., smart_scenes=True)`. Meta: erro **≤ 0.2s** nos cortes e **≤ 0.15s** no silêncio inicial.

## 3. Telemetria real de execução (`run_metrics` no `index.json`)

Cada execução real grava em `index.json` o bloco `run_metrics`:

- `duration_sec_total`, `avg_sec_per_reel`
- `reels_attempted`, `reels_ok`, `pacing_ok`
- `frames_ok`, `comments_ok`, `comments_errors`, `llm_ok`, `llm_errors`
- `stage_success_rates` (`pipeline_ok`, `frames_ok`, `comments_ok`, `llm_ok`)

### Referências reais medidas (dezembro de 2026, IP residencial)

| Modo | Tempo médio/Reel | Observação |
|---|---|---|
| Local (`faster-whisper base`) + frames + 50 coment. | ~**35s** | 2/2 OK |
| OpenAI (`gpt-transcribe` + `gpt-6-luna` visão) + 50 coment. | ~**70s** | 3/3 OK (`languages[]` validado com `--language pt`) |
| OpenAI + `--fetch-replies` + `--export-sna` | ~**90s** | 3/3 OK (261 coment./resp., 1 retry interno do `instaloader`) |
| OpenAI + `--fetch-replies` + `--scene-frames` + cortes/silêncio + SNA | ~**110s** | 3/3 OK (1 reset `[Errno 10054]` antes da adição do retry em `http.py`) |

## 4. Comparativo léxico local vs. LLM (`scripts/eval_comments_compare.py`)

Para comparar léxico puro vs. classificação em lote (`classify_comments_with_llm`) sem commitar comentários raspados nem PII, passe qualquer CSV ou JSONL rotulado manualmente (`text`, `expected_sentiment`, `expected_intent`, `expected_ironic`):

```bash
python3 scripts/eval_comments_compare.py                         # offline, fixture sintético
python3 scripts/eval_comments_compare.py --with-llm              # exige OPENAI_API_KEY ou GROQ_API_KEY válida
python3 scripts/eval_comments_compare.py --input labels.csv --with-llm --out-md compare.md
```

## 5. Limites conhecidos e próximos passos de medição

- **Views** continuam `n/d` via `yt-dlp`/`instaloader`.
- **VPS/datacenter:** risco de `429`/challenge permanece alto mesmo com cookies válidos (use `--file urls.txt` como plano B).
- **Ironia real PT-BR/EN e sentimento textual em AR/RU:** usar `eval_comments_compare.py --input labels.csv --with-llm` com 50–100 comentários rotulados localmente para medir F1 real (incluindo ironia) e registrar os resultados sem expor dados pessoais.
