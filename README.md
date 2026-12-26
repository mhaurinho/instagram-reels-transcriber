![Instagram Reels Transcriber](assets/banner.jpg)

# Instagram Reels Transcriber

CLI e skill open source para baixar e transcrever Reels do Instagram — um Reel, uma lista de URLs ou perfis de referência — e gerar notas em Markdown/JSON com caption, transcrição e métricas de engajamento.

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
2. **OpenAI** — se `OPENAI_API_KEY` existir. Modelo padrão: `whisper-1` (também aceita `gpt-4o-mini-transcribe` via `--model` ou `OPENAI_WHISPER_MODEL`).
3. **Local** — se `faster-whisper` estiver instalado. Sem chave de API.

```bash
# Groq
export GROQ_API_KEY=...
python3 reels.py URL --provider groq

# OpenAI
export OPENAI_API_KEY=...
python3 reels.py URL --provider openai --model whisper-1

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

## Frames para texto na tela

Muitos Reels não têm fala. Com `--extract-frames` (e `--max-frames 4` por padrão), o `ffmpeg` salva imagens representativas e o Markdown/JSON aponta para elas. Um modelo com visão (GPT-4o e similares) consegue ler o texto na tela.

## Comentários, text mining e sentimento

A análise de texto roda sempre, em Python puro, sobre caption + transcript: palavras-chave, bigramas, hashtags, CTAs (`comenta`, `link na bio`, `dm`, `salva`...) e sentimento por léxico.

```bash
# Comentários (até 50 por padrão) + análise da audiência
python3 reels.py URL --fetch-comments --max-comments 50 --cookies cookies.json

# Resumo qualitativo opcional via Groq ou OpenAI
python3 reels.py URL --fetch-comments --analyze-llm --cookies cookies.json
```

`--fetch-comments` é opcional. Puxar comentários **costuma exigir `--cookies` de uma conta secundária**. Se o Instagram pedir login, bloquear ou der rate-limit, o CLI grava `comments_error` e segue com transcrição, frames e a análise de caption + transcript.

`--analyze-llm` fica desligado por padrão. Se estiver ligado e existir `GROQ_API_KEY` ou `OPENAI_API_KEY`, o CLI faz **uma** chamada curta e grava `hook_analysis`, `audience_sentiment_summary`, `top_objections` e `creative_angles`. Se a API falhar, a transcrição não é perdida.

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
7. Me devolva 5 ideias de conteúdo. Para cada ideia: gancho, formato, ângulo, roteiro curto (até 8 falas) e CTA.
8. Se a transcrição estiver vazia ou curta, leia os frames do Reel com visão computacional / GPT-4o.
9. Use analytics (temas, CTAs, sentimento e perguntas da audiência) quando estiver no digest.
10. Não invente métricas. Use só o que estiver no digest.
11. Se eu pedir rotina, sugira um cron semanal e o comando incremental (o CLI pula Reels já transcritos).
```

Exemplo de cron semanal (segunda, 9h):

```cron
0 9 * * 1 cd /opt/instagram-reels-transcriber && .venv/bin/python reels.py --profiles-file referencias.txt --limit 8 --delay 3 --extract-frames --fetch-comments --output-dir output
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
```

Os testes não precisam de credenciais do Instagram nem de chaves reais: URLs, cookies, digest, skip incremental e provedores são mockados.

## Licença

MIT. Veja `LICENSE`.
