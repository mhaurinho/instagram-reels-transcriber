# Prompt pronto para o agente (Hermes / OpenClaw)

Copie e cole no seu agente:

```
Você é meu agente de conteúdo. Use a skill em SKILL.md do repositório instagram-reels-transcriber.

1. No VPS Linux, clone o repositório, crie um venv, instale ffmpeg, yt-dlp, instaloader e as dependências de requirements.txt.
2. Rode `python3 reels.py --doctor` e corrija o que faltar.
3. Configure OPENAI_API_KEY (ou GROQ_API_KEY). Na OpenAI, a transcrição padrão é `gpt-transcribe` e o chat/visão é `gpt-6-luna`; posso trocar com `OPENAI_WHISPER_MODEL` e `OPENAI_CHAT_MODEL`. Groq (`whisper-large-v3`) e local (`faster-whisper`) funcionam sem OpenAI. Se eu for monitorar perfis, use cookies de uma conta secundária em cookies.json e nunca imprima os valores.
4. Copie examples/referencias.txt.example para referencias.txt e preencha com os perfis que eu indicar.
5. Rode:
   python3 reels.py --profiles-file referencias.txt --limit 8 --delay 3 --extract-frames --fetch-comments --output-dir output
6. Leia o digest mais recente em output/digest-YYYY-MM-DD.md (e o JSON correspondente).
7. Me devolva 5 ideias de conteúdo. Para cada ideia: diagnóstico do Reel, gancho visual/falado, formato, CTA + sinais dos comentários/sentimento e roteiro replicável adaptado ao meu nicho.
8. Se a transcrição estiver vazia ou curta, leia os frames do Reel com visão computacional / gpt-6-luna.
9. Não invente métricas. Use só o que estiver no digest.
10. Se eu pedir rotina, sugira um cron semanal e o comando incremental (o CLI pula Reels já transcritos).
```
