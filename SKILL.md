# Skill: Instagram Reels Transcriber

Use esta skill quando o usuário pedir para transcrever Reels, monitorar perfis de referência no Instagram ou gerar ideias de conteúdo a partir de vídeos de terceiros.

O CLI **não** usa a API oficial da Meta. Ele baixa o áudio com `yt-dlp` + `ffmpeg`, transcreve com Groq (`whisper-large-v3`), OpenAI (`gpt-transcribe`) ou `faster-whisper` local, faz text mining/sentimento local e grava Markdown/JSON.

Os modelos da OpenAI podem ser trocados por `OPENAI_CHAT_MODEL` (padrão `gpt-6-luna`) e `OPENAI_WHISPER_MODEL` (padrão `gpt-transcribe`). Groq e o modo local continuam funcionando sem depender da OpenAI.

## Quando usar

- Transcrever um Reel ou Post específico
- Rodar uma lista de URLs
- Monitorar perfis de referência de forma incremental (só Reels novos)
- Ler o digest e devolver ganchos, formatos e roteiros
- Ler comentários, sentimento e perguntas da audiência para replicar criativos

## Instalação no VPS Linux

```bash
sudo apt-get update && sudo apt-get install -y ffmpeg python3-venv git
git clone https://github.com/mhaurinho/instagram-reels-transcriber.git
cd instagram-reels-transcriber
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Provedor de transcrição (escolha um):

```bash
export OPENAI_API_KEY=...          # preferido se o agente já usa OpenAI
# ou
export GROQ_API_KEY=...
# ou
pip install faster-whisper
```

Diagnóstico obrigatório antes da primeira transcrição:

```bash
python3 reels.py --doctor
```

Se `--doctor` apontar item faltando, instale exatamente o comando que ele imprimir e rode de novo.

## Cookies (somente se o Instagram pedir login)

1. Peça ao usuário uma **conta secundária**.
2. Salve o export em `cookies.json` (Cookie-Editor) ou `cookies.txt` (Netscape).
3. Nunca imprima, logue ou cole o conteúdo desses arquivos no chat.
4. Use `--cookies cookies.json` ou `IG_COOKIES_FILE`.

Puxar comentários (`--fetch-comments`) **costuma exigir cookies de conta secundária**. Sem sessão, o Instagram pode bloquear a leitura; o CLI registra `comments_error` e continua.

## Fluxos

### Um Reel

```bash
python3 reels.py "https://www.instagram.com/reel/SHORTCODE/" --output-dir output --extract-frames --fetch-comments --cookies cookies.json
```

### Lista de URLs

```bash
python3 reels.py --file urls.txt --output-dir output
```

### Monitorar perfis de referência (incremental)

1. Copie `examples/referencias.txt.example` para `referencias.txt`.
2. Coloque um `@username` ou URL de perfil por linha.
3. Rode:

```bash
python3 reels.py --profiles-file referencias.txt --limit 8 --delay 3 --extract-frames --fetch-comments --output-dir output
```

O CLI:

- percorre todos os perfis do arquivo
- espera `--delay` segundos entre pedidos (padrão 3)
- pula shortcodes já em `output/processed.json` ou já transcritos
- grava `output/digest-YYYY-MM-DD.md` e `output/digest-YYYY-MM-DD.json`

Na rotina seguinte, rode o **mesmo comando**. Só entram Reels novos.

## Como funciona (resumo)

1. Resolve alvos (URL, lista ou `@perfis`) e pula o que já está em `processed.json`.
2. Baixa vídeo + áudio com `yt-dlp` (`--delay`, cookies opcionais).
3. Lê a duração real com `ffprobe` quando o Instagram não informa.
4. Transcreve o áudio (`gpt-transcribe` / Groq `whisper-large-v3` / `faster-whisper`).
5. Com `--extract-frames`, extrai frames adaptativos (1 / 2 / 3 / até `--max-frames` conforme a duração); com `--scene-frames`, ancora o 1º frame no gancho (0.5s) e prioriza mudanças de cena reais detectadas pelo `ffmpeg`.
6. Com `--fetch-comments`, coleta comentários via `instaloader` (falha não fatal). Adicione `--fetch-replies` para capturar threads `reply_to`.
7. Mede ritmo (`scene_cuts`, `cuts_per_min`, `first_cut_sec`, `leading_silence_sec`, `wpm`), estatística (IC Wilson 95%, `comment_to_like_ratio`, índice de controvérsia, entropia de sentimento, autores únicos, deduplicação Jaccard), text mining/sentimento (Unicode), `@menções` e persiste snapshots/Feature Store/arestas em `<output-dir>/reels.db` (`--export-sna` gera `sna_report.md`, `sna_edges.csv` e `sna_graph.json`; `--export-dataset` gera `reels_features.csv`, `comments_dataset.csv` e `features_report.md`; `--export-dashboard` gera `dashboard.html` offline interativo).
8. Com `--analyze-llm`, pede o resumo qualitativo (`gpt-6-luna` ou Groq) em PT-BR com amostra balanceada de comentários (top likes, negativos, positivos e perguntas). Com `--classify-comments`, classifica intenções e ironia dos comentários em lote (1 chamada LLM por Reel).
9. Grava `SHORTCODE.md`, `SHORTCODE.json`, `index.json`, `processed.json` e o digest do dia. Veja exemplos anonimizados em `examples/sample_output/`.

## Como ler a saída

1. Abra o digest mais recente: `output/digest-YYYY-MM-DD.md`.
2. Se precisar de um Reel específico, leia `output/SHORTCODE/SHORTCODE.json`.
3. Campos úteis: `author`, `url`, `views`, `likes`, `comment_count` (contagem total do Reel), `caption`, `transcript`, `frames`, `transcript_is_short`, `analytics`, `comments` (lista coletada) e `comments_error`.
4. Se `transcript_is_short` for verdadeiro ou a transcrição estiver vazia, leia os arquivos em `frames` com um modelo de visão (`gpt-6-luna` ou equivalente) para capturar texto na tela. Quando `--analyze-llm` roda com OpenAI + `--extract-frames`, até 4 frames já vão anexados automaticamente como visão.
5. Em `analytics`, use `keywords`, `cta_triggers`, `sentiment` e `audience_questions`. Com `--analyze-llm`, leia também `analytics.llm`.

A análise de texto e sentimento roda sozinha sobre caption + transcript. `--fetch-comments` (padrão `--max-comments 50`) acrescenta a amostra da audiência. `--analyze-llm` é opcional e só chama Groq/OpenAI se houver chave.

Não invente métricas. Cite só o que estiver nos arquivos.

## Formato ideal de output

O CLI grava `SHORTCODE.md` / `SHORTCODE.json` e o `digest-YYYY-MM-DD.md`. O agente lê esses arquivos e devolve ao criador, para cada referência:

- **Diagnóstico do Reel** (métricas reais + por que funcionou)
- **Gancho visual/falado**
- **Formato**
- **CTA + sinais dos comentários/sentimento**
- **Roteiro replicável adaptado ao nicho**

Não invente métricas. Cite só o que estiver nos arquivos.

## Como devolver ideias de conteúdo

Para cada ideia:

- **Diagnóstico do Reel**
- **Gancho visual/falado** (primeira frase / texto na tela)
- **Formato** (talking head, lista, tutorial, texto + música, storytelling)
- **CTA + sinais dos comentários/sentimento**
- **Roteiro replicável** adaptado ao nicho (até 8 falas)
- Referência: `@autor` + URL do Reel

Ordene as ideias pelo engajamento dos Reels de referência quando fizer sentido.

## Prompt copy-paste para o usuário enviar ao agente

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

## Rotina semanal

```cron
0 9 * * 1 cd /caminho/instagram-reels-transcriber && .venv/bin/python reels.py --profiles-file referencias.txt --limit 8 --delay 3 --extract-frames --fetch-comments --output-dir output
```

Depois do cron, o agente deve ler o digest do dia e gerar as ideias.

## Regras para o agente

- Rode `--doctor` se algo falhar.
- Continue o lote se um Reel falhar; reporte o erro e siga.
- Não use `--force` a menos que o usuário peça para retranscrever.
- Não exponha chaves, cookies ou o conteúdo de `.env`.
- Se o download falhar por login/rate-limit, peça cookies da conta secundária.
- Antes de pedir cookies, leia `docs/COOKIES.md`: Reels avulsos por URL não precisam de login; listar perfis em VPS pode dar 429 mesmo com cookies (plano B: links pelo navegador + `--file`); views não vêm pelo yt-dlp.
- Nunca aceite a senha da conta no chat. O usuário exporta os cookies no próprio computador e envia por `scp`.
- Se `comments_error` aparecer, siga com caption + transcript + analytics; peça cookies só se o usuário quiser a amostra de comentários.
