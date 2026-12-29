![Pixel AI Hub - Instagram Reels Transcriber](assets/banner.jpg)

# Instagram Reels Transcriber

![CI](https://github.com/mhaurinho/instagram-reels-transcriber/actions/workflows/ci.yml/badge.svg)

**Language:** English | [Português (BR)](README.pt-BR.md)

Turn a public Instagram Reel, a URL list, or reference profiles into Markdown/JSON notes with caption, transcript, engagement metrics, on-screen frames, and audience signals — built for creators and AI agents.

```bash
git clone https://github.com/mhaurinho/instagram-reels-transcriber.git
cd instagram-reels-transcriber
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export GROQ_API_KEY=...   # or OPENAI_API_KEY, or: pip install faster-whisper
python3 reels.py "https://www.instagram.com/reel/SHORTCODE/" --extract-frames --analyze-llm
```

![CLI demo: transcribe a Reel with frames and LLM analysis](assets/demo.gif)

Open-source CLI and agent skill for downloading and transcribing Instagram Reels — one Reel, a list of URLs, or reference profiles — then writing Markdown/JSON notes with caption, transcript, and engagement metrics.

Built for content creators and AI agents (Hermes / OpenClaw) on Linux VPS hosts. It does not use the official Meta API, which does not expose videos from third-party profiles.

Full Brazilian Portuguese documentation: **[README.pt-BR.md](README.pt-BR.md)**.

## What it does

- Transcribes a Reel or Post (`/reel/...` or `/p/...`)
- Processes multiple URLs (`--file urls.txt`)
- Monitors public profiles (`@username`, `--profile`, or `--profiles-file referencias.txt`)
- Skips Reels that were already transcribed, so a weekly run only fetches what is new
- Writes `digest-YYYY-MM-DD.md` and `.json` sorted by engagement, ready for an agent to extract ideas
- Extracts frames (`--extract-frames`) when the Reel is music plus on-screen text
- Runs local text mining and sentiment (PT-BR + EN) on caption + transcript, and on comments when `--fetch-comments` is on
- Summarizes the creative with an LLM only when you pass `--analyze-llm`

## How it works (step by step)

1. **Target resolution.** The CLI accepts a Reel/Post URL, a list (`--file`), or `@profiles` (`--profile` / `--profiles-file`). Reels already present in `processed.json` (or already written under `output/`) are skipped, so the next run only fetches what is new.
2. **Video + audio download.** `yt-dlp` downloads the media. `--delay` (default `3.0`) pauses between Instagram requests. Secondary-account cookies are optional and come from `--cookies` or `IG_COOKIES_FILE`.
3. **Real duration.** If Instagram/yt-dlp does not report duration (or the value is `<= 0`), the pipeline reads the file with `ffprobe` and stores `metadata.duration`.
4. **Audio transcription.** Default `--provider auto` uses Groq (`whisper-large-v3`), OpenAI (`gpt-transcribe`), or local `faster-whisper`, in that order, depending on the available key/install.
5. **Adaptive frames.** With `--extract-frames`, `ffmpeg` saves images so a vision model can read on-screen text: 1 frame under 4s, 2 frames between 4s and 8s, 3 frames between 8s and 15s, and up to `--max-frames` from 15s onward.
6. **Optional comments.** `--fetch-comments` collects a sample with `instaloader`. Failure (login, block, rate-limit) **is not fatal**: the CLI writes `comments_error` and continues.
7. **Local text mining and sentiment.** Always runs on caption + transcript, in PT-BR/EN: keywords, bigrams, hashtags, CTAs, audience questions, and polarity (positive / neutral / negative).
8. **Optional qualitative analysis.** `--analyze-llm` makes one short call with `gpt-6-luna` (OpenAI, sending up to 4 frames as vision when `--extract-frames` is on, and using `reasoning_effort="none"` for `temperature` compatibility) or the configured Groq model, then writes `hook_analysis`, `audience_sentiment_summary`, `top_objections`, `creative_angles`, and `on_screen_text` in PT-BR.
9. **Generated files.** For each Reel: `SHORTCODE.md` and `SHORTCODE.json` (with `comment_count` keeping Instagram’s total count and `comments` holding the collected list). In the output directory: `index.json`, `processed.json`, and, when there are new Reels, `digest-YYYY-MM-DD.md` / `.json`.

## Ideal output format

### A) What the CLI writes

Short example of `SHORTCODE.md` (the same block appears in `digest-YYYY-MM-DD.md`, with `###` headings):

```markdown
---
shortcode: C8kLmN2pQrs
url: https://www.instagram.com/reel/C8kLmN2pQrs/
author: studiocriativo
published_at: 2026-12-20
views: 48200
likes: 3100
comments: 186
duration: 18.4
provider: openai
model: gpt-transcribe
language: pt
transcript_is_short: false
frames:
  - output/C8kLmN2pQrs/frames/frame_01.jpg
---

# @studiocriativo — C8kLmN2pQrs

- URL: https://www.instagram.com/reel/C8kLmN2pQrs/
- Publicado em: 2026-12-20
- Métricas: 48200 views, 3100 likes, 186 comentários, 18.4s

## Caption

O gancho que segura o Reel nos 2 primeiros segundos. Comenta QUERO e salva. #reels #copy

## Transcript

Se o seu Reel perde gente no primeiro segundo, o problema quase nunca é o tema. É o gancho. Olha essa abertura: pergunta direta, texto grande na tela e corte seco.

## Frames

- `output/C8kLmN2pQrs/frames/frame_01.jpg`

## Análise de texto e sentimento

- Palavras-chave: gancho, reel, primeiro, segundo, tela
- Bigramas: primeiro segundo, texto grande
- Hashtags: #reels, #copy
- CTAs: comenta, salva
- Sentimento: positive (score 0.42; +61.0% / ~33.0% / -6.0%)
- Perguntas da audiência:
  - como eu escrevo o gancho? (24 likes)
- Gancho (LLM): Abre com uma pergunta direta e texto grande na tela.
- Sentimento (LLM): A audiência reage bem e pede o passo a passo.
- Objeções: medo de parecer clickbait
- Ângulos: tutorial rápido; antes/depois da abertura

## Comentários em destaque

- @ana (24 likes): como eu escrevo o gancho?
- @bia (11 likes): salvei pra testar amanhã
```

In the digest, the same content is sorted by views/likes/comments, with a `## N. @author — SHORTCODE` block per new Reel.

Markdown section titles stay in Brazilian Portuguese because the CLI writes notes for PT-BR creators and agents.

### B) What the agent returns to the creator

After reading the digest, the agent should deliver, for each reference Reel, a block ready to replicate the creative in the user’s niche:

```markdown
## Diagnóstico do Reel
- Referência: @studiocriativo — https://www.instagram.com/reel/C8kLmN2pQrs/
- Métricas: 48200 views, 3100 likes, 186 comentários, 18.4s
- Por que funcionou: gancho nos 2 primeiros segundos + texto na tela + CTA de comentário

## Gancho visual/falado
- Falado: "Se o seu Reel perde gente no primeiro segundo, o problema quase nunca é o tema."
- Visual: pergunta grande na tela + corte seco

## Formato
Talking head + texto na tela, ritmo rápido, 15–20s

## CTA + sinais dos comentários/sentimento
- CTA original: "Comenta QUERO e salva"
- Sentimento: positivo
- Pergunta recorrente: "como eu escrevo o gancho?"
- Objeção: medo de parecer clickbait

## Roteiro replicável (adaptado ao nicho)
1. Gancho visual + falado no primeiro segundo, no vocabulário do nicho
2. Promessa em uma frase
3. Um exemplo concreto
4. CTA no mesmo estilo (comentário, save ou DM)
```

Do not invent metrics. Use only what is in the generated files.

## Quick start

```bash
sudo apt-get update && sudo apt-get install -y ffmpeg python3-venv
git clone https://github.com/mhaurinho/instagram-reels-transcriber.git
cd instagram-reels-transcriber
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 reels.py --doctor
```

Pick **one** transcription provider (see below) and run:

```bash
python3 reels.py "https://www.instagram.com/reel/SHORTCODE/"
```

It also works as an installed package:

```bash
pip install -e .
reels-transcriber --help
```

## Three transcription options

The default is `--provider auto`:

1. **Groq** — if `GROQ_API_KEY` is set. Fast and free-tier friendly. Default model: `whisper-large-v3`.
2. **OpenAI** — if `OPENAI_API_KEY` is set. Default model: `gpt-transcribe` (you can also pass another model via `--model` or `OPENAI_WHISPER_MODEL`).
3. **Local** — if `faster-whisper` is installed. No API key.

OpenAI is shutting down `whisper-1`, `gpt-4o-transcribe`, and `gpt-4o-mini-transcribe` on **February 26, 2027**; the official file replacement is `gpt-transcribe`. Chat and vision (`--analyze-llm` and frame reading) use `gpt-6-luna`, the replacement for `gpt-4o`, `gpt-4o-mini`, `gpt-4.1`, and `gpt-4.1-mini` starting **January 14, 2027**. Models can be swapped with environment variables (`OPENAI_CHAT_MODEL`, `OPENAI_WHISPER_MODEL`). Groq (`whisper-large-v3`) and local mode (`faster-whisper`) keep working without OpenAI.

```bash
# Groq
export GROQ_API_KEY=...
python3 reels.py URL --provider groq

# OpenAI
export OPENAI_API_KEY=...
python3 reels.py URL --provider openai --model gpt-transcribe

# Local
pip install faster-whisper
python3 reels.py URL --provider local --model base
```

If no provider is ready, the CLI prints the setup steps.

## One Reel vs profile monitoring

```bash
# One Reel
python3 reels.py "https://www.instagram.com/reel/SHORTCODE/" --output-dir output

# Multiple URLs
python3 reels.py --file examples/urls.txt --output-dir output

# One profile
python3 reels.py --profile @perfil --limit 8 --since 2026-01-01 --output-dir output

# Reference list (incremental mode)
cp examples/referencias.txt.example referencias.txt
# edit referencias.txt with real @profiles
python3 reels.py --profiles-file referencias.txt --limit 8 --delay 3 --extract-frames --fetch-comments --output-dir output
```

`--delay` (default `3.0`) pauses between Instagram requests to protect the secondary-account session.

On the second run, Reels already present in `output/` or in `output/processed.json` are skipped. Use `--force` to redo them.

## CLI flags

Verified against `reels_transcriber/cli.py`:

| Flag | Default | Purpose |
|---|---|---|
| `targets` | — | Reel/Post URL, `@username`, or profile URL |
| `--file`, `-f` | — | File with one URL or profile per line |
| `--profile`, `-p` | — | Monitor one profile (`@username` or URL) |
| `--profiles-file` | — | Reference profiles file (one `@username` or URL per line) |
| `--limit` | `12` | Max Reels per profile |
| `--since` | — | Keep posts from this date (`YYYY-MM-DD`) |
| `--provider` | `auto` | `auto`, `openai`, `groq`, or `local` |
| `--model` | provider default | Override the transcription model |
| `--language` | detect | Audio language (for example `pt`, `en`) |
| `--output-dir`, `-o` | `output` | Output directory |
| `--format` | `both` | `md`, `json`, or `both` |
| `--force` | off | Retranscribe Reels that already exist |
| `--cookies` | — | `cookies.txt` (Netscape) or `cookies.json` (Cookie-Editor) |
| `--delay` | `3.0` | Seconds to wait between Instagram requests |
| `--extract-frames` | off | Save representative frames for on-screen text |
| `--max-frames` | `4` | Max frames per Reel |
| `--scene-frames` | off | Prefer the hook frame (0.5s) and ffmpeg scene changes |
| `--fetch-comments` | off | Collect comments (usually needs secondary-account `--cookies`) |
| `--max-comments` | `50` | Max comments per Reel |
| `--fetch-replies` | off | Collect comment replies (`reply_to` threads) for SNA |
| `--max-replies-per-comment` | `5` | Max replies per comment |
| `--analyze-llm` | off | Optional qualitative Groq/OpenAI summary |
| `--classify-comments` | off | Batch-classify comment intents + irony via LLM (1 call per Reel) |
| `--db` | `<output-dir>/reels.db` | SQLite history/snapshot path |
| `--no-db` | off | Disable automatic SQLite persistence |
| `--export-sna` | off | Export SNA report and graph from SQLite |
| `--export-dataset` | off | Export tabular Feature Store CSVs + DS report from SQLite |
| `--export-dashboard` | off | Export self-contained interactive HTML dashboard (`dashboard.html`) from SQLite |
| `--subtitles` | off | Export `.srt`/`.vtt` subtitles with timestamps (Groq, local `faster-whisper`, or OpenAI `whisper-1`) |
| `--workers` | `1` | Parallel post-download workers (`ffmpeg`, transcription, LLM); scraping stays serial |
| `--mcp` | off | Run dependency-free MCP server (JSON-RPC 2.0 over stdio) for AI agents |
| `--doctor` | — | Check dependencies and providers |
| `--version` | — | Print the package version |

Useful environment variables: `GROQ_API_KEY`, `OPENAI_API_KEY`, `IG_COOKIES_FILE`, `OPENAI_WHISPER_MODEL`, `GROQ_WHISPER_MODEL`, `LOCAL_WHISPER_MODEL`, `OPENAI_CHAT_MODEL`, `GROQ_CHAT_MODEL`. The CLI also loads `.env` without overriding variables already set in the environment.

CLI stdout is currently Brazilian Portuguese (`Provedor de transcrição`, `OK SHORTCODE`, `Concluído`, `Índice`).

## Output

For each Reel, the CLI creates a folder:

```
output/
  SHORTCODE/
    SHORTCODE.md
    SHORTCODE.json
    frames/frame_01.jpg   # if --extract-frames
  index.json
  processed.json
  digest-2026-12-26.md
  digest-2026-12-26.json
```

The Markdown includes YAML frontmatter (URL, author, date, views, likes, comments, provider, language) + caption + transcript + a `## Análise de texto e sentimento` section. With `--fetch-comments`, it also includes `## Comentários em destaque`. The Reel JSON includes `analytics`, `comments`, and `comments_error`. The digest joins the **new** Reels from the run, sorted by views/likes/comments, and highlights themes, CTAs, sentiment, and audience questions.

`index.json` also stores `run_metrics` (`duration_sec_total`, `avg_sec_per_reel`, stage success rates). See **[docs/BENCHMARKS.md](docs/BENCHMARKS.md)**.

## Cookies and secondary account

Public Reels often download without login. Profile monitoring and comment collection usually need a session.

1. Use a **secondary** Instagram account, never the brand’s main account.
2. Export cookies with the Cookie-Editor extension (`cookies.json`) or in Netscape format (`cookies.txt`).
3. Point the CLI at the file:

```bash
python3 reels.py --profiles-file referencias.txt --cookies cookies.json
# or
export IG_COOKIES_FILE=cookies.json
```

There is a template in `cookies.json.example`. Real cookie files are gitignored. The CLI never logs cookie values — only the count and names.

**Known limits:** on a VPS, Instagram often blocks profile listing (login required or HTTP 429) even with valid cookies, and view counts do not come through yt-dlp. Standalone Reels by URL work without login. Export steps, secondary-account guidance, and troubleshooting are in **[docs/COOKIES.md](docs/COOKIES.md)**.

## Frames for on-screen text

Many Reels have no speech. With `--extract-frames` (and `--max-frames 4` by default), `ffmpeg` saves representative images and the Markdown/JSON points to them. A vision model (`gpt-6-luna` and similar) can read the on-screen text.

## Comments, text mining, sentiment, and SNA

Text analysis always runs, in pure Python, on caption + transcript (Unicode support for PT-BR, EN, Arabic, Cyrillic, and more): keywords, bigrams, hashtags, `@mentions`, CTAs (`comenta`, `link na bio`, `dm`, `salva`...) and lexicon sentiment.

```bash
# Comments (up to 50 by default) + replies (reply_to threads)
python3 reels.py URL --fetch-comments --fetch-replies --max-comments 50 --cookies cookies.json

# Qualitative summary via OpenAI (gpt-6-luna with vision + balanced comment sample) or Groq
python3 reels.py URL --fetch-comments --analyze-llm --extract-frames --cookies cookies.json

# Export SQLite history (<output-dir>/reels.db) for Social Network Analysis (SNA)
python3 reels.py --export-sna --output-dir output

# Frames guided by the hook (0.5s) and real scene changes detected by ffmpeg
python3 reels.py URL --extract-frames --scene-frames

# Batch comment intent + irony classification (1 LLM call/Reel) and tabular DS export
python3 reels.py URL --fetch-comments --classify-comments --export-dataset --cookies cookies.json
python3 reels.py --export-dataset --output-dir output

# Self-contained interactive HTML dashboard (zero external CDNs)
python3 reels.py --export-dashboard --output-dir output
```

Each run measures objective pacing via `ffmpeg` (`scene_cuts`, `cuts_per_min`, `first_cut_sec`, `leading_silence_sec`), speech **WPM**, deduplicates near-identical comments (Jaccard), computes a **Wilson 95% CI**, **sentiment entropy**, **author diversity**, **controversy index**, **PMI**, and **age-adjusted velocity**, writing the tabular **Feature Store** + temporal snapshots + comments + edges to `<output-dir>/reels.db` (disable with `--no-db`). `--export-sna` writes `sna_report.md` (PageRank, TF-IDF, and MAD outlier score per creator), `sna_edges.csv`, and `sna_graph.json`. `--export-dataset` writes `reels_features.csv`, `comments_dataset.csv`, and `features_report.md` (Spearman and Mann-Whitney U). `--export-dashboard` writes a single offline `dashboard.html` with KPIs, controversy-vs-likes scatter, intent/sentiment breakdown, sortable Reel table (expandable for transcripts and top comments), and an interactive force-directed SNA graph.

### Sample outputs (synthetic / anonymized)

See [`examples/sample_output/`](examples/sample_output/) for anonymized examples generated by the real CLI modules (no personal handles or scraped comments):

- [`sample_reel.md`](examples/sample_output/sample_reel.md) — full Reel note with frames, pacing, stats, intents, irony, and top comments
- [`sna_report.md`](examples/sample_output/sna_report.md) — PageRank, cross-creator audience, reply threads, hashtag co-occurrence, TF-IDF, and MAD outliers
- [`features_report.md`](examples/sample_output/features_report.md) — Spearman correlations, Mann-Whitney U lifts, and LLM intent mix
- [`dashboard.html`](examples/sample_output/dashboard.html) — offline interactive dashboard (download and open locally in any browser)

`--fetch-comments` is optional. Pulling comments **usually requires `--cookies` from a secondary account**. If Instagram asks for login, blocks the request, or rate-limits, the CLI writes `comments_error` and continues with transcription, frames, and caption + transcript analysis.

`--analyze-llm` is off by default. When it is on and `GROQ_API_KEY` or `OPENAI_API_KEY` exists, the CLI makes **one** short call (OpenAI: `gpt-6-luna`, or `OPENAI_CHAT_MODEL`; Groq default: `llama-3.1-8b-instant`, or `GROQ_CHAT_MODEL`) and writes `hook_analysis`, `audience_sentiment_summary`, `top_objections`, `creative_angles`, `visual_hook`, `on_screen_text`, and `pacing_notes` in Portuguese (PT-BR). If the API fails, the transcript is kept.

## Security and privacy

- Do not commit `cookies.json`, `cookies.txt`, or `.env`.
- Prefer environment variables for `OPENAI_API_KEY` and `GROQ_API_KEY`.
- Temporary audio lives in `tempfile.TemporaryDirectory` and is deleted after each Reel.
- Respect Instagram’s terms and use the tool only with content you have the right to analyze.
- This tool publishes nothing and does not send cookies to transcription providers — only the extracted audio.

## Ready-made agent prompt

Paste this into Hermes / OpenClaw:

```
Você é meu agente de conteúdo. Use a skill em SKILL.md do repositório instagram-reels-transcriber.

1. No VPS Linux, clone o repositório, crie um venv, instale ffmpeg, yt-dlp, instaloader e as dependências de requirements.txt.
2. Rode `python3 reels.py --doctor` e corrija o que faltar.
3. Configure OPENAI_API_KEY (ou GROQ_API_KEY). Se eu for monitorar perfis, use cookies de uma conta secundária em cookies.json e nunca imprima os valores.
4. Copie examples/referencias.txt.example para referencias.txt e preencha com os perfis que eu indicar.
5. Rode:
   python3 reels.py --profiles-file referencias.txt --limit 8 --delay 3 --extract-frames --fetch-comments --output-dir output
6. Leia o digest mais recente em output/digest-YYYY-MM-DD.md (e o JSON correspondente).
7. Me devolva 5 ideias de conteúdo. Para cada ideia: diagnóstico do Reel, gancho visual/falado, formato, CTA + sinais dos comentários/sentimento e roteiro replicável adaptado ao meu nicho.
8. Se a transcrição estiver vazia ou curta, leia os frames do Reel com visão computacional / gpt-6-luna.
9. Use analytics (temas, CTAs, sentimento e perguntas da audiência) quando estiver no digest.
10. Não invente métricas. Use só o que estiver no digest.
11. Se eu pedir rotina, sugira um cron semanal e o comando incremental (o CLI pula Reels já transcritos).
```

The skill and the copy-paste prompt stay in Brazilian Portuguese because the agent workflow is written for PT-BR creators. See **[SKILL.md](SKILL.md)**.

Weekly cron example (Monday, 9:00):

```cron
0 9 * * 1 cd /opt/instagram-reels-transcriber && .venv/bin/python reels.py --profiles-file referencias.txt --limit 8 --delay 3 --extract-frames --fetch-comments --output-dir output
```

### MCP Server (Claude Desktop / Cursor / Antigravity)

Run the dependency-free JSON-RPC 2.0 stdio server exposing `doctor`, `transcribe_reel`, `list_reels`, `get_reel_detail`, `get_sna_report`, and `export_artifacts`:

```json
{
  "mcpServers": {
    "instagram-reels-transcriber": {
      "command": "python3",
      "args": ["/path/to/instagram-reels-transcriber/reels.py", "--mcp"]
    }
  }
}
```

## Useful commands

```bash
python3 reels.py --help
python3 reels.py --doctor
python3 reels.py --version
```

## Tests

```bash
pip install pytest
pytest
python3 scripts/eval_synthetic.py --check
```

The tests do not need Instagram credentials or real API keys: URLs, cookies, digest, incremental skip, and providers are mocked. The synthetic benchmark (sentiment/question F1, PT/EN/AR stopwords, MAD outliers, SNA, and synthetic `ffmpeg` video) is documented in **[docs/BENCHMARKS.md](docs/BENCHMARKS.md)**.

## Comparison, challenges, and opportunities

This project is not trying to compete with enterprise social-listening platforms. The goal is to solve, honestly and at low cost, the end-to-end flow of **creative intelligence + AI agents for Reels** (go from a URL/profile to structured data, a “watched” video, and real audience signals).

### How it compares to the status quo

| Alternative | Main limit | Where this project wins |
|---|---|---|
| **Official Meta Graph API** | Does not expose videos or metrics from third-party profiles | Works from a public URL, with no Meta app review |
| **Paid SaaS scrapers (e.g. Apify)** | Recurring credit cost and raw output (JSON without creative context) | Open source, local-first, own SQLite, zero lock-in |
| **Paste a link into ChatGPT / an LLM** | Does not watch the video, measure cuts, or collect comment threads | Combines audio (`gpt-transcribe`/Groq/local) + hook frames + measured pacing (`ffmpeg`) + replies + LLM vision |
| **Improvised n8n/Make flows** | Fragile, untested, no retry, and prone to music hallucination | Anti-hallucination VAD, HTTP retry, `run_metrics`, SNA/PageRank/MAD outliers, and a CI quality gate |

### Current challenges and limits (no sugarcoating)

- **Scale on VPS/datacenter:** because it does not use the official API, Instagram may return `429` or challenges even with valid cookies (use a larger `--delay` or `--file urls.txt` as plan B).
- **Views (`n/d`):** `yt-dlp` and `instaloader` do not receive view counts — ranking uses *likes* and *comments*.
- **Irony without an LLM:** the local lexicon is strong for fast triage and controversy metrics, but scored `0.000` on the synthetic irony diagnostic (use `--analyze-llm` or `--classify-comments` when irony matters).
- **Static local dashboard:** `--export-dashboard` outputs a self-contained offline HTML snapshot (zero server/CDN), not a hosted live multi-user web app.

### Evolution opportunities

- **Anonymized real benchmark:** 50–100 manually labeled PT-BR comments to measure real F1 (including irony), comparing pure lexicon vs. `gpt-6-luna`.
- **Optional view-count fallback** (via headless browser).

## License

MIT. See `LICENSE`.
