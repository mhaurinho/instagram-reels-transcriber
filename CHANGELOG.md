# Changelog

Todas as mudanças notáveis deste projeto serão documentadas neste arquivo.

O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/),
e este projeto adere ao [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Não publicado]

## [1.2.0] - 2026-12-28

Ciclo de robustez, performance, legendas sincronizadas, integração MCP e
avaliação comparativa léxico × LLM.

### Adicionado

- Paralelismo pós-download (`--workers`) com `ThreadPoolExecutor` mantendo
  scraping (`yt-dlp` / `instaloader`), `processed.json`, `digest` e SQLite
  seriais e determinísticos, além de `_LOCAL_MODEL_LOCK` no `faster-whisper`
  ([#21](https://github.com/mhaurinho/instagram-reels-transcriber/pull/21)).
- Lint `ruff` no `pyproject.toml` e como quality gate no CI
  ([#21](https://github.com/mhaurinho/instagram-reels-transcriber/pull/21)).
- Exportação de legendas `.srt`/`.vtt` (`--subtitles`) em Groq, `faster-whisper`
  local e OpenAI `whisper-1` (mantendo `gpt-transcribe` em `json`), além do
  cruzamento `spoken_at_first_cut` com `first_cut_sec` do `ffmpeg`
  ([#22](https://github.com/mhaurinho/instagram-reels-transcriber/pull/22)).
- Servidor MCP leve em stdlib puro (JSON-RPC 2.0 via stdio, `--mcp` ou
  `python3 -m reels_transcriber.mcp_server`) expondo `doctor`, `transcribe_reel`,
  `list_reels`, `get_sna_report` e `export_artifacts`
  ([#23](https://github.com/mhaurinho/instagram-reels-transcriber/pull/23)).
- Harness comparativo `scripts/eval_comments_compare.py` (CSV/JSONL rotulado
  localmente ou fixture sintético) medindo Accuracy, Macro-F1 e detecção de
  ironia entre léxico local e `classify_comments_with_llm`
  ([#24](https://github.com/mhaurinho/instagram-reels-transcriber/pull/24)).
- Painéis **Top PageRank Nodes**, **Cross-Creator Audience** e **Snapshot Growth
  Curve** (SVG multi-linha) no `dashboard.html`
  ([#20](https://github.com/mhaurinho/instagram-reels-transcriber/pull/20)).

### Corrigido

- Deduplicação unificada de snapshots (`LATEST_COMMENTS_SQL` e
  `LATEST_EDGES_SQL`) entre `store.py`, `sna.py` e `dashboard.py`, evitando
  inflar PageRank/comentários/arestas em coletas repetidas sem apagar threads
  quando um run pula `--fetch-comments`
  ([#20](https://github.com/mhaurinho/instagram-reels-transcriber/pull/20)).
- Leitura de `.env` com `utf-8-sig` (BOM no Windows), suporte a prefixo
  `export ` e stripping seguro apenas de aspas externas
  ([#20](https://github.com/mhaurinho/instagram-reels-transcriber/pull/20)).

## [1.1.0] - 2026-12-28

Evolução de inteligência criativa, Ciência de Dados, SNA, confiabilidade e
empacotamento open source.

### Adicionado

- Persistência automática em SQLite (`<output-dir>/reels.db`, desativável com
  `--no-db`) com histórico temporal de snapshots, comentários, arestas sociais
  e migração automática para o Feature Store tabular ([#14](https://github.com/mhaurinho/instagram-reels-transcriber/pull/14), [#17](https://github.com/mhaurinho/instagram-reels-transcriber/pull/17)).
- Exportador SNA em Python puro (`--export-sna` → `sna_report.md`,
  `sna_edges.csv`, `sna_graph.json`), coleta opcional de threads `--fetch-replies`
  e extração de `@menções` ([#14](https://github.com/mhaurinho/instagram-reels-transcriber/pull/14)).
- Estatística e ritmo objetivo via `ffmpeg`: `scene_cuts`, `cuts_per_min`,
  `first_cut_sec`, `leading_silence_sec`, `--scene-frames`, WPM, IC Wilson 95%,
  índice de controvérsia, deduplicação Jaccard, TF-IDF, PageRank e outliers
  MAD em `log1p(likes)` ([#15](https://github.com/mhaurinho/instagram-reels-transcriber/pull/15)).
- Benchmarks sintéticos (`tests/fixtures/synthetic_eval.json`,
  `scripts/eval_synthetic.py`, `docs/BENCHMARKS.md`), quality gate com `ffmpeg`
  no CI, retry HTTP com backoff exponencial, `run_metrics` em `index.json` e
  seção comparativa no README ([#16](https://github.com/mhaurinho/instagram-reels-transcriber/pull/16)).
- Feature Store DS (`--export-dataset` → `reels_features.csv`,
  `comments_dataset.csv`, `features_report.md`), entropia de sentimento,
  diversidade de autores, bigramas PMI, correlações de Spearman, lifts
  Mann-Whitney U e classificação em lote de intenções/ironia dos comentários via
  LLM (`--classify-comments`) ([#17](https://github.com/mhaurinho/instagram-reels-transcriber/pull/17)).
- Documentação bilíngue (`README.md` em inglês, `README.pt-BR.md` em PT-BR) e
  demo animada em `assets/demo.gif` ([#18](https://github.com/mhaurinho/instagram-reels-transcriber/pull/18)).
- Dashboard HTML interativo autossuficiente (`--export-dashboard` →
  `dashboard.html`, stdlib puro, zero CDNs externos) com KPIs, scatter
  controvérsia × likes, mix de intenções/sentimento, tabela ordenável expansível
  e grafo SNA interativo em canvas ([#19](https://github.com/mhaurinho/instagram-reels-transcriber/pull/19)).
- Saídas de exemplo sintéticas/anonimizadas em `examples/sample_output/`
  (`sample_reel.md`, `sna_report.md`, `features_report.md`, `dashboard.html`)
  ([#19](https://github.com/mhaurinho/instagram-reels-transcriber/pull/19)).

### Modificado

- Amostra balanceada de comentários no `--analyze-llm` e tokenização Unicode
  multilíngue (PT-BR, EN, árabe e cirílico) ([#14](https://github.com/mhaurinho/instagram-reels-transcriber/pull/14)).

### Corrigido

- Context manager `connect_db()` fechando conexões SQLite no Windows para evitar
  `WinError 32` ([#16](https://github.com/mhaurinho/instagram-reels-transcriber/pull/16)).

## [1.0.0] - 2026-12-26

Versão inicial do pacote (`pyproject.toml` e `reels_transcriber.__version__`).
Ainda não há tags git; as entradas abaixo resumem o que já entrou em `main`
no mesmo dia, com base no `git log` e nos PRs mergeados.

### Adicionado

- CLI `python3 reels.py` / `reels-transcriber` para baixar e transcrever um Reel,
  uma lista de URLs (`--file`) ou perfis de referência (`--profile` /
  `--profiles-file`), com skip incremental, `--delay`, `--doctor` e saída em
  Markdown/JSON mais `digest-YYYY-MM-DD.md` / `.json` ([#1](https://github.com/mhaurinho/instagram-reels-transcriber/pull/1)).
- Skill `SKILL.md`, `README.md` em PT-BR, exemplos, licença MIT e suíte `pytest`
  com mocks, para criadores e agentes (Hermes / OpenClaw) ([#1](https://github.com/mhaurinho/instagram-reels-transcriber/pull/1)).
- Três provedores de transcrição via `--provider auto`: Groq (`whisper-large-v3`),
  OpenAI e `faster-whisper` local ([#1](https://github.com/mhaurinho/instagram-reels-transcriber/pull/1)).
- Extração opcional de frames (`--extract-frames`, `--max-frames`) para Reels
  com música e texto na tela ([#1](https://github.com/mhaurinho/instagram-reels-transcriber/pull/1)).
- Duração real via `ffprobe` quando o Instagram/yt-dlp não informa
  `metadata.duration`, inclusive sem `--extract-frames` ([#3](https://github.com/mhaurinho/instagram-reels-transcriber/pull/3)).
- Frames adaptativos em Reels curtos: 1 frame abaixo de 4s, 2 entre 4s e 8s,
  3 entre 8s e 15s, e até `max_frames` a partir de 15s ([#3](https://github.com/mhaurinho/instagram-reels-transcriber/pull/3)).
- Coleta opcional de comentários (`--fetch-comments`, `--max-comments`, padrão 50)
  com falha não fatal: o CLI grava `comments_error` e segue com transcrição,
  frames e análise de caption + transcript ([#3](https://github.com/mhaurinho/instagram-reels-transcriber/pull/3)).
- Text mining e sentimento locais (PT-BR + EN) sobre caption + transcript e,
  quando houver, sobre os comentários: palavras-chave, bigramas, hashtags, CTAs,
  perguntas da audiência e polaridade. Resultados entram no Markdown, no JSON
  e no digest ([#3](https://github.com/mhaurinho/instagram-reels-transcriber/pull/3)).
- Resumo qualitativo opcional com `--analyze-llm` (`hook_analysis`,
  `audience_sentiment_summary`, `top_objections`, `creative_angles`), desligado
  por padrão e sem perder a transcrição se a API falhar ([#3](https://github.com/mhaurinho/instagram-reels-transcriber/pull/3)).
- Documentação do pipeline passo a passo e do formato ideal de output no
  `README.md` e no `SKILL.md` ([#4](https://github.com/mhaurinho/instagram-reels-transcriber/pull/4)).
- Guia `docs/COOKIES.md` sobre quando o login é necessário, conta secundária,
  exportação com Cookie-Editor, problemas comuns (429, `rd_challenge`, views
  n/d) e segurança ([#5](https://github.com/mhaurinho/instagram-reels-transcriber/pull/5)).
- CI no GitHub Actions (`.github/workflows/ci.yml`) em push para `main` e em
  pull request, com Python 3.11 e 3.12, `compileall` e `pytest` ([#7](https://github.com/mhaurinho/instagram-reels-transcriber/pull/7)).
- `CONTRIBUTING.md` em português e badge de CI no `README.md` ([#7](https://github.com/mhaurinho/instagram-reels-transcriber/pull/7)).
- Visão multimodal no `--analyze-llm`: até 4 frames em base64 seguem com o
  texto para o `gpt-6-luna`; o JSON em PT-BR passa a incluir `visual_hook`,
  `on_screen_text` e `pacing_notes` ([#8](https://github.com/mhaurinho/instagram-reels-transcriber/pull/8)).
- Banner do repositório em `assets/banner.jpg`.

### Modificado

- Modelos padrão da OpenAI: transcrição de `whisper-1` para `gpt-transcribe`
  (`languages[]`) e chat/visão de `gpt-4o-mini` para `gpt-6-luna`. Overrides
  continuam em `--model`, `OPENAI_WHISPER_MODEL` e `OPENAI_CHAT_MODEL`
  ([#4](https://github.com/mhaurinho/instagram-reels-transcriber/pull/4)).
- O prompt do `--analyze-llm` pede a resposta em português (PT-BR)
  ([#4](https://github.com/mhaurinho/instagram-reels-transcriber/pull/4)).
- Stopwords PT-BR/EN ampliadas e léxico de sentimento com gírias de comentários
  do Instagram (`brabo`, `sensacional`, `fraude`, `fire`, `scam`, entre outras)
  ([#8](https://github.com/mhaurinho/instagram-reels-transcriber/pull/8)).
- Download passa a pedir formato com vídeo quando `--extract-frames` está ativo
  ([#2](https://github.com/mhaurinho/instagram-reels-transcriber/pull/2)).

### Corrigido

- `--extract-frames` falhava porque o download vinha só com áudio; falha em
  frames deixou de derrubar a transcrição ([#2](https://github.com/mhaurinho/instagram-reels-transcriber/pull/2)).
- Perfil privado ou pedido de login mostra mensagem clara e o lote continua
  ([#2](https://github.com/mhaurinho/instagram-reels-transcriber/pull/2)).
- Autor passa a usar o `@handle` em vez do ID numérico; o digest explica que
  views dependem de cookies ([#2](https://github.com/mhaurinho/instagram-reels-transcriber/pull/2)).
- Cookies vazios do `instaloader` mascaravam a sessão real e faziam
  `--fetch-comments` falhar com `LoginRequiredException` mesmo com cookies
  válidos. O lote reutiliza uma sessão autenticada ([#9](https://github.com/mhaurinho/instagram-reels-transcriber/pull/9)).
- `gpt-6-luna` rejeitava `temperature: 0.2` com HTTP 400; o payload envia
  `reasoning_effort="none"` nesse modelo ([#9](https://github.com/mhaurinho/instagram-reels-transcriber/pull/9)).
- O JSON do Reel preserva a contagem real em `comment_count` e mantém
  `comments` como a lista coletada ([#9](https://github.com/mhaurinho/instagram-reels-transcriber/pull/9)).
- `--analyze-llm` passa a receber os frames extraídos; a visão prefere OpenAI
  quando há frames e as duas chaves, com timeout de 90s
  ([#9](https://github.com/mhaurinho/instagram-reels-transcriber/pull/9)).
- `faster-whisper` usa `vad_filter=True` e `condition_on_previous_text=False`
  para evitar alucinação em Reels só com música, e reaproveita o modelo em
  cache no lote ([#9](https://github.com/mhaurinho/instagram-reels-transcriber/pull/9)).
- Text mining ignora URLs, hashtags e menções na tokenização; bigramas não
  cruzam caption e transcript; sentimento trata negação, emojis duplicados e
  saudações; perguntas exigem `?` ou início interrogativo
  ([#9](https://github.com/mhaurinho/instagram-reels-transcriber/pull/9)).
- Links de frames no Markdown apontam para `frames/frame_01.jpg`; caminhos
  ficam POSIX relativos; `yaml_escape()` cobre strings numéricas e prefixos
  `-`, `~` e `.` ([#9](https://github.com/mhaurinho/instagram-reels-transcriber/pull/9)).
- `--since` ignora posts fixados antigos e segue a varredura do perfil
  ([#9](https://github.com/mhaurinho/instagram-reels-transcriber/pull/9)).

[Não publicado]: https://github.com/mhaurinho/instagram-reels-transcriber/compare/v1.2.0...HEAD
[1.2.0]: https://github.com/mhaurinho/instagram-reels-transcriber/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/mhaurinho/instagram-reels-transcriber/compare/750290c5b0e76a454ea5cc84552e9e340e87dd3b...v1.1.0
[1.0.0]: https://github.com/mhaurinho/instagram-reels-transcriber/commit/750290c5b0e76a454ea5cc84552e9e340e87dd3b
