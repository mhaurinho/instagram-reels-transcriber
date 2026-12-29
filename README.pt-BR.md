![Pixel AI Hub - Instagram Reels Transcriber](assets/banner.jpg)

# Instagram Reels Transcriber

![CI](https://github.com/mhaurinho/instagram-reels-transcriber/actions/workflows/ci.yml/badge.svg)

**Language:** [English](README.md) | Português (BR)

CLI e skill open source para baixar e transcrever Reels do Instagram — um Reel, uma lista de URLs ou perfis de referência — e gerar notas em Markdown/JSON com caption, transcrição e métricas de engajamento.

![Demo do CLI: transcrever um Reel com frames e análise LLM](assets/demo.gif)

Feito para criadores de conteúdo e para agentes de IA (Hermes / OpenClaw) em VPS Linux. Não usa a API oficial da Meta, que não expõe vídeos de perfis de terceiros.

## O que faz

- Transcreve um Reel ou Post (`/reel/...` ou `/p/...`)
- Processa várias URLs (`--file urls.txt`)
- Monitora perfis públicos (`@username`, `--profile` ou `--profiles-file referencias.txt`)
- Pula Reels já transcritos, então a rotina semanal só busca o que é novo
- Gera `digest-YYYY-MM-DD.md` e `.json` ordenados por engajamento, prontos para um agente extrair ideias
- Extrai frames (`--extract-frames`) quando o Reel é só música + texto na tela
- Faz text mining e sentimento locais (PT-BR + EN) em caption + transcript, e nos comentários se `--fetch-comments` estiver ativo
- Resume o criativo com LLM só se você passar `--analyze-llm`

## Como funciona (passo a passo)

1. **Resolução de alvos.** O CLI aceita uma URL de Reel/Post, uma lista (`--file`) ou `@perfis` (`--profile` / `--profiles-file`). Reels já presentes em `processed.json` (ou já gravados em `output/`) são pulados, então a rotina seguinte só busca o que é novo.
2. **Download de vídeo + áudio.** `yt-dlp` baixa a mídia. `--delay` (padrão `3.0`) pausa entre chamadas ao Instagram. Cookies de conta secundária são opcionais e entram com `--cookies` ou `IG_COOKIES_FILE`.
3. **Duração real.** Se o Instagram/yt-dlp não informar a duração (ou o valor for `<= 0`), o pipeline lê o arquivo com `ffprobe` e grava `metadata.duration`.
4. **Transcrição de áudio.** O padrão `--provider auto` usa Groq (`whisper-large-v3`), OpenAI (`gpt-transcribe`) ou `faster-whisper` local, nessa ordem, conforme a chave/instalação disponível.
5. **Frames adaptativos.** Com `--extract-frames`, o `ffmpeg` salva imagens para ler texto na tela com visão: 1 frame abaixo de 4s, 2 frames entre 4s e 8s, 3 frames entre 8s e 15s, e até `--max-frames` a partir de 15s.
6. **Comentários opcionais.** `--fetch-comments` coleta a amostra com `instaloader`. A falha (login, bloqueio, rate-limit) **não é fatal**: o CLI grava `comments_error` e segue.
7. **Text mining e sentimento locais.** Sempre sobre caption + transcript, em PT-BR/EN: palavras-chave, bigramas, hashtags, CTAs, perguntas da audiência e polaridade (positivo / neutro / negativo).
8. **Análise qualitativa opcional.** `--analyze-llm` faz uma chamada curta com `gpt-6-luna` (OpenAI, enviando até 4 frames como visão quando `--extract-frames` estiver ativo e usando `reasoning_effort="none"` para compatibilidade com `temperature`) ou o modelo Groq configurado e grava `hook_analysis`, `audience_sentiment_summary`, `top_objections`, `creative_angles` e `on_screen_text` em PT-BR.
9. **Arquivos gerados.** Para cada Reel: `SHORTCODE.md` e `SHORTCODE.json` (com `comment_count` preservando a contagem total do Instagram e `comments` trazendo a lista coletada). No diretório de saída: `index.json`, `processed.json` e, quando houver Reels novos, `digest-YYYY-MM-DD.md` / `.json`.

## Formato ideal de output

### A) O que o CLI grava

Exemplo curto de `SHORTCODE.md` (o mesmo bloco aparece no `digest-YYYY-MM-DD.md`, com headings `###`):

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

No digest, o mesmo conteúdo entra ordenado por views/likes/comentários, com um bloco `## N. @autor — SHORTCODE` por Reel novo.

### B) O que o agente devolve ao criador

Depois de ler o digest, o agente deve entregar, para cada Reel de referência, um bloco pronto para replicar o criativo no nicho do usuário:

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

Não invente métricas. Use só o que estiver nos arquivos gerados.

## Início rápido

```bash
sudo apt-get update && sudo apt-get install -y ffmpeg python3-venv
git clone https://github.com/mhaurinho/instagram-reels-transcriber.git
cd instagram-reels-transcriber
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 reels.py --doctor
```

Escolha **um** provedor de transcrição (veja abaixo) e rode:

```bash
python3 reels.py "https://www.instagram.com/reel/SHORTCODE/"
```

Também funciona instalado:

```bash
pip install -e .
reels-transcriber --help
```

## Três opções de transcrição

O padrão é `--provider auto`:

1. **Groq** — se `GROQ_API_KEY` existir. Rápido e amigável ao free tier. Modelo padrão: `whisper-large-v3`.
2. **OpenAI** — se `OPENAI_API_KEY` existir. Modelo padrão: `gpt-transcribe` (também aceita outro modelo via `--model` ou `OPENAI_WHISPER_MODEL`).
3. **Local** — se `faster-whisper` estiver instalado. Sem chave de API.

A OpenAI desliga `whisper-1`, `gpt-4o-transcribe` e `gpt-4o-mini-transcribe` em **26 de fevereiro de 2027**; o substituto oficial para arquivo é `gpt-transcribe`. Chat e visão (`--analyze-llm` e leitura de frames) usam `gpt-6-luna`, substituto de `gpt-4o`, `gpt-4o-mini`, `gpt-4.1` e `gpt-4.1-mini` a partir de **14 de janeiro de 2027**. Os modelos podem ser trocados por variável de ambiente (`OPENAI_CHAT_MODEL`, `OPENAI_WHISPER_MODEL`). Groq (`whisper-large-v3`) e o modo local (`faster-whisper`) continuam funcionando sem depender da OpenAI.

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

Se nenhum provedor estiver pronto, o CLI mostra o passo a passo de configuração.

## Um Reel vs monitoramento de perfis

```bash
# Um Reel
python3 reels.py "https://www.instagram.com/reel/SHORTCODE/" --output-dir output

# Várias URLs
python3 reels.py --file examples/urls.txt --output-dir output

# Um perfil
python3 reels.py --profile @perfil --limit 8 --since 2026-01-01 --output-dir output

# Lista de referências (modo incremental)
cp examples/referencias.txt.example referencias.txt
# edite referencias.txt com os @perfis reais
python3 reels.py --profiles-file referencias.txt --limit 8 --delay 3 --extract-frames --fetch-comments --output-dir output
```

`--delay` (padrão `3.0`) pausa entre pedidos ao Instagram para proteger a sessão da conta secundária.

Na segunda execução, Reels já presentes em `output/` ou em `output/processed.json` são pulados. Use `--force` para refazer.

## Saída

Para cada Reel, o CLI cria uma pasta:

```
output/
  SHORTCODE/
    SHORTCODE.md
    SHORTCODE.json
    frames/frame_01.jpg   # se --extract-frames
  index.json
  processed.json
  digest-2026-12-26.md
  digest-2026-12-26.json
```

O Markdown traz YAML frontmatter (URL, autor, data, views, likes, comentários, provedor, idioma) + caption + transcript + seção `## Análise de texto e sentimento`. Com `--fetch-comments`, entra também `## Comentários em destaque`. O JSON do Reel inclui `analytics`, `comments` e `comments_error`. O digest junta os Reels **novos** da execução, ordenados por views/likes/comentários, e destaca temas, CTAs, sentimento e perguntas da audiência.

## Cookies e conta secundária

Reels públicos muitas vezes baixam sem login. Monitorar perfil e puxar comentários costumam exigir sessão.

1. Use uma **conta secundária** do Instagram, nunca a conta principal da marca.
2. Exporte cookies com a extensão Cookie-Editor (`cookies.json`) ou no formato Netscape (`cookies.txt`).
3. Aponte o arquivo:

```bash
python3 reels.py --profiles-file referencias.txt --cookies cookies.json
# ou
export IG_COOKIES_FILE=cookies.json
```

Há um modelo em `cookies.json.example`. Os arquivos reais estão no `.gitignore`. O CLI nunca registra valores de cookies — só a quantidade e os nomes.

**Limites conhecidos:** em VPS, o Instagram costuma bloquear a listagem de perfis (login exigido ou erro 429) mesmo com cookies válidos, e views não vêm pelo yt-dlp. Reels avulsos por URL funcionam sem login. Passo a passo de exportação, conta secundária e solução de problemas em **[docs/COOKIES.md](docs/COOKIES.md)**.

## Frames para texto na tela

Muitos Reels não têm fala. Com `--extract-frames` (e `--max-frames 4` por padrão), o `ffmpeg` salva imagens representativas e o Markdown/JSON aponta para elas. Um modelo com visão (`gpt-6-luna` e similares) consegue ler o texto na tela.

## Comentários, text mining, sentimento e SNA

A análise de texto roda sempre, em Python puro, sobre caption + transcript (com suporte Unicode para PT-BR, EN, árabe, cirílico etc.): palavras-chave, bigramas, hashtags, `@menções`, CTAs (`comenta`, `link na bio`, `dm`, `salva`...) e sentimento por léxico.

```bash
# Comentários (até 50 por padrão) + respostas (threads reply_to)
python3 reels.py URL --fetch-comments --fetch-replies --max-comments 50 --cookies cookies.json

# Resumo qualitativo via OpenAI (gpt-6-luna com visão + amostra balanceada de comentários) ou Groq
python3 reels.py URL --fetch-comments --analyze-llm --extract-frames --cookies cookies.json

# Exportar histórico SQLite (<output-dir>/reels.db) para Social Network Analysis (SNA)
python3 reels.py --export-sna --output-dir output

# Frames guiados pelo gancho (0.5s) e mudanças de cena reais detectadas pelo ffmpeg
python3 reels.py URL --extract-frames --scene-frames

# Classificação de intenção + ironia dos comentários em lote (1 chamada LLM) e export tabular DS
python3 reels.py URL --fetch-comments --classify-comments --export-dataset --cookies cookies.json
python3 reels.py --export-dataset --output-dir output

# Dashboard HTML interativo autossuficiente (zero CDNs externos)
python3 reels.py --export-dashboard --output-dir output
```

Cada execução mede ritmo objetivo via `ffmpeg` (`scene_cuts`, `cuts_per_min`, `first_cut_sec`, `leading_silence_sec`), **WPM** da fala, deduplica comentários quase idênticos (Jaccard), calcula **IC de Wilson (95%)**, **entropia de sentimento**, **diversidade de autores**, **índice de controvérsia**, **PMI** e **velocidade ajustada por idade**, gravando o **Feature Store tabular** + snapshots + comentários + arestas em `<output-dir>/reels.db` (desative com `--no-db`). `--export-sna` gera `sna_report.md` (PageRank, TF-IDF e Outliers MAD), `sna_edges.csv` e `sna_graph.json`. `--export-dataset` gera `reels_features.csv`, `comments_dataset.csv` e `features_report.md` (Spearman e Mann-Whitney U). `--export-dashboard` gera um `dashboard.html` offline único com KPIs, scatter controvérsia × likes, distribuição de intenções/sentimento, tabela ordenável expansível e grafo SNA interativo.

### Exemplos de saída (sintéticos / anonimizados)

Veja [`examples/sample_output/`](examples/sample_output/) para arquivos de exemplo gerados pelos módulos reais (sem perfis pessoais ou comentários raspados):

- [`sample_reel.md`](examples/sample_output/sample_reel.md) — nota completa com frames, ritmo, estatística, intenções, ironia e top comentários
- [`sna_report.md`](examples/sample_output/sna_report.md) — PageRank, audiência cruzada, threads de resposta, co-ocorrência de hashtags, TF-IDF e outliers MAD
- [`features_report.md`](examples/sample_output/features_report.md) — correlações de Spearman, lifts Mann-Whitney U e mix de intenções LLM
- [`dashboard.html`](examples/sample_output/dashboard.html) — dashboard interativo offline (baixe e abra em qualquer navegador)

`--fetch-comments` é opcional. Puxar comentários **costuma exigir `--cookies` de uma conta secundária**. Se o Instagram pedir login, bloquear ou der rate-limit, o CLI grava `comments_error` e segue com transcrição, frames e a análise de caption + transcript.

`--analyze-llm` fica desligado por padrão. Se estiver ligado e existir `GROQ_API_KEY` ou `OPENAI_API_KEY`, o CLI faz **uma** chamada curta (OpenAI: `gpt-6-luna`, ou `OPENAI_CHAT_MODEL`) e grava `hook_analysis`, `audience_sentiment_summary`, `top_objections` e `creative_angles` em português (PT-BR). Se a API falhar, a transcrição não é perdida.

## Segurança e privacidade

- Não commite `cookies.json`, `cookies.txt` nem `.env`.
- Prefira variáveis de ambiente para `OPENAI_API_KEY` e `GROQ_API_KEY`.
- O áudio temporário fica em `tempfile.TemporaryDirectory` e é apagado ao fim de cada Reel.
- Respeite os termos do Instagram e use a ferramenta só com conteúdo que você tem direito de analisar.
- Esta ferramenta não publica nada e não envia cookies para os provedores de transcrição — só o áudio extraído.

## Prompt pronto para o agente

Cole isto no Hermes / OpenClaw:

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

Exemplo de cron semanal (segunda, 9h):

```cron
0 9 * * 1 cd /opt/instagram-reels-transcriber && .venv/bin/python reels.py --profiles-file referencias.txt --limit 8 --delay 3 --extract-frames --fetch-comments --output-dir output
```

### Servidor MCP (Claude Desktop / Cursor / Antigravity)

Servidor stdio JSON-RPC 2.0 sem dependências extras expondo `doctor`, `transcribe_reel`, `list_reels`, `get_reel_detail`, `get_sna_report` e `export_artifacts`:

```json
{
  "mcpServers": {
    "instagram-reels-transcriber": {
      "command": "python3",
      "args": ["/caminho/para/instagram-reels-transcriber/reels.py", "--mcp"]
    }
  }
}
```

## Comandos úteis

```bash
python3 reels.py --help
python3 reels.py --doctor
python3 reels.py --version
```

## Testes

```bash
pip install pytest
pytest
python3 scripts/eval_synthetic.py --check
```

Os testes não precisam de credenciais do Instagram nem de chaves reais: URLs, cookies, digest, skip incremental e provedores são mockados. O benchmark sintético (F1 de sentimento/perguntas, stopwords PT/EN/AR, outliers MAD, SNA e vídeo sintético via `ffmpeg`) está documentado em **[docs/BENCHMARKS.md](docs/BENCHMARKS.md)**.

## Comparativo, desafios e oportunidades

Este projeto não tenta competir com plataformas enterprise de social listening — o foco é resolver com honestidade e custo baixo o fluxo ponta a ponta de **inteligência criativa + agentes de IA para Reels** (sair de uma URL/perfil e chegar em dados estruturados, vídeo "assistido" e sinais reais da audiência).

### Como se compara ao status quo

| Alternativa | Limite principal | Onde este projeto ganha |
|---|---|---|
| **Meta Graph API oficial** | Não expõe vídeos nem métricas de perfis de terceiros | Funciona direto por URL pública, sem precisar aprovar app na Meta |
| **Scrapers SaaS pagos (ex.: Apify)** | Custo recorrente por crédito e saída crua (JSON sem contexto criativo) | Open source, local-first, SQLite próprio e zero lock-in |
| **Colar link no ChatGPT / LLM** | Não assiste ao vídeo, não mede cortes nem coleta threads de comentários | Une áudio (`gpt-transcribe`/Groq/local) + frames do gancho + ritmo medido (`ffmpeg`) + replies + visão LLM |
| **Fluxos n8n/Make improvisados** | Frágeis, sem testes, sem retry e suscetíveis a alucinação em música | VAD anti-alucinação, retry HTTP, `run_metrics`, SNA/PageRank/Outliers MAD e quality gate no CI |

### Desafios e limites atuais (sem maquiagem)

- **Escala em VPS/datacenter:** como não usa API oficial, o Instagram pode retornar `429` ou desafios mesmo com cookies válidos (use `--delay` maior ou `--file urls.txt` como plano B).
- **Views (`n/d`):** `yt-dlp` e `instaloader` não recebem a contagem de visualizações — o ranking usa *likes* e *comentários*.
- **Ironia sem LLM:** o léxico local é ótimo para triagem rápida e métricas de controvérsia, mas acertou `0.000` no diagnóstico sintético de ironia (use `--analyze-llm` ou `--classify-comments` quando ironia importar).
- **Dashboard local estático:** `--export-dashboard` gera um snapshot HTML offline único (zero servidor/CDN), não um app web multiusuário hospedado.

### Oportunidades de evolução

- **Benchmark real anonimizado:** 50–100 comentários PT-BR rotulados manualmente para medir F1 real (incluindo ironia) comparando léxico puro vs. `gpt-6-luna`.
- **Fallback opcional de views** (via navegador headless).

## Licença

MIT. Veja `LICENSE`.
