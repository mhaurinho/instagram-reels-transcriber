# Cookies, conta secundária e problemas comuns

Este guia explica quando o CLI precisa de login no Instagram, como gerar os cookies com segurança e o que fazer quando algo trava. Ele vem de testes reais num VPS Linux (dezembro de 2026).

## 1. Quando precisa de cookies

| O que você quer | Sem cookies | Com cookies |
|---|---|---|
| Transcrever um Reel público pela URL (`reels.py URL`) | Funciona | Funciona |
| Lista de URLs (`--file urls.txt`) | Funciona | Funciona |
| Frames (`--extract-frames`) | Funciona | Funciona |
| Listar Reels de um perfil (`--profile`, `--profiles-file`) | Bloqueado na maioria dos servidores | Pode funcionar, veja o item 5 |
| Perfil privado | Não funciona | Só se a conta dos cookies seguir o perfil |
| Comentários (`--fetch-comments`) | Quase sempre bloqueado | Costuma funcionar |
| Views (visualizações) | Não vêm | Também não vêm pelo yt-dlp (veja o item 5) |

Resumo: **para Reels avulsos, você não precisa de login.** Cookies servem para monitorar perfis e puxar comentários.

## 2. Use uma conta secundária

O Instagram pode limitar, pedir verificação ou bloquear contas que fazem muitos acessos automáticos.

- Crie ou use uma **conta secundária**, separada da conta principal da marca.
- Se usar uma conta de marca mesmo assim, saiba que ela pode ser limitada.
- Faça login nessa conta uma vez pelo navegador do seu computador e use normalmente por alguns minutos (ver feed, abrir perfis). Contas recém-criadas e paradas são bloqueadas mais rápido.
- Para ler um perfil **privado**, a conta secundária precisa **seguir** esse perfil e ter o pedido aceito.

## 3. Como exportar os cookies (Cookie-Editor)

1. No Chrome, instale a extensão **Cookie-Editor**.
2. Abra `https://www.instagram.com` logado na conta secundária.
3. Clique no ícone da Cookie-Editor → **Export** → **JSON**.
4. Cole num arquivo e salve como `cookies.json`.
5. Leve o arquivo para o servidor **sem passar por chat** (Telegram, WhatsApp, e-mail):

```bash
# no Windows (PowerShell) ou Mac/Linux
scp cookies.json root@SEU-SERVIDOR:/caminho/instagram-reels-transcriber/cookies.json
```

6. No servidor, proteja o arquivo:

```bash
chmod 600 cookies.json
```

Também funciona o formato Netscape (`cookies.txt`). Há um modelo em `cookies.json.example`.

### Fazer login direto no servidor (nem sempre dá)

Entrar no Instagram por um navegador no VPS costuma cair numa destas telas:

- **"Aprove o login em outro aparelho"**: a notificação vai para o celular ou computador onde a conta já está aberta. Se o navegador do servidor fechar a página, a aprovação expira e não aparece mais.
- **reCAPTCHA**: o agente não deve resolver captcha.

Por isso o caminho recomendado é exportar os cookies do seu próprio computador, onde a conta já está logada.

## 4. Como usar

```bash
python3 reels.py --profile @perfil --limit 8 --cookies cookies.json
# ou
export IG_COOKIES_FILE=cookies.json
python3 reels.py --profiles-file referencias.txt --limit 8 --delay 3
```

O CLI nunca imprime os valores dos cookies.

## 5. Problemas comuns

**"O Instagram pediu login para listar o perfil"**
- Sem cookies: esperado. O Instagram exige login para listar perfis quando o acesso vem de servidor, inclusive perfis públicos.
- Com cookies: veja os próximos itens.

**Erro 429 / "Please wait a few minutes" / login ignorado mesmo com cookies válidos**
- O Instagram identifica clientes Python (instaloader/requests) vindos de IP de datacenter e responde com 429 ou trata a sessão como deslogada. Os mesmos cookies continuam funcionando num navegador.
- O que fazer:
  1. Espere algumas horas e aumente `--delay` (5 a 10 segundos).
  2. Reduza `--limit`.
  3. Plano B que sempre funciona: pegue os links dos Reels no navegador e rode com `--file urls.txt`.

**Cookie com `rd_challenge`**
- Indica que o Instagram abriu uma verificação para essa sessão. Abra a conta no navegador do seu computador, conclua o que ele pedir e exporte os cookies de novo.

**Views aparecem como `n/d`**
- O yt-dlp não recebe a contagem de visualizações do Instagram, nem com login. Curtidas e comentários vêm normalmente.

**Os cookies pararam de funcionar**
- Sessões expiram, e sair da conta naquele navegador também invalida os cookies. Exporte de novo.

**A conta foi limitada ou pediu para trocar a senha**
- Pare as rotinas, entre pelo app, conclua a verificação e espere um dia antes de voltar. Use `--delay` maior.

## 6. Segurança

- `cookies.json`, `cookies.txt` e `.env` estão no `.gitignore`. Não faça commit deles.
- Cookies valem como senha: quem tem o `sessionid` entra na conta. Não cole o conteúdo em chats, issues ou prints.
- Se os cookies vazarem, saia da conta no navegador de onde foram exportados (isso invalida a sessão) e troque a senha.
- Nunca envie a senha da conta para o agente. Use cookies ou o cofre de senhas do agente.
