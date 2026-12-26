# Política de segurança

O Instagram Reels Transcriber lida com sessão do Instagram e com chaves de API. Esta página explica como reportar uma vulnerabilidade e o que nunca deve ir para o repositório.

## Versões suportadas

Correções de segurança entram na branch `main`. Use a versão mais recente antes de reportar um problema.

## Como reportar uma vulnerabilidade

**Não abra issue pública, pull request ou discussão** com detalhes de um problema de segurança.

Prefira o reporte privado do GitHub:

1. Abra a aba **Security** deste repositório.
2. Clique em **Report a vulnerability** (advisory privado).
3. Descreva o impacto, o componente afetado (`reels_transcriber`, CLI, cookies, `.env`, chaves) e passos para reproduzir **sem** colar segredos reais.

Se o reporte privado não estiver disponível, abra uma issue pedindo um canal privado, **sem** incluir cookies, chaves, dumps de `.env` ou trechos de sessão.

Inclua, quando possível:

- versão ou commit
- comando usado (com valores sensíveis substituídos por `***`)
- o que aconteceu e o que deveria acontecer
- se o problema vaza cookies, `OPENAI_API_KEY`, `GROQ_API_KEY` ou conteúdo de `.env`

Não envie `cookies.txt`, `cookies.json`, `.env` nem chaves de API no reporte. Se um segredo já vazou, revogue-o primeiro (veja abaixo) e descreva o vazamento sem repetir o valor.

Vamos confirmar o recebimento, avaliar o impacto e combinar um prazo de correção antes de qualquer divulgação pública.

## Não commite segredos

Estes arquivos e valores **não entram no git**, em issues, prints, logs ou chats:

| Item | Por que é perigoso |
|---|---|
| `cookies.txt` | Cookies Netscape valem como senha da conta do Instagram. Quem tem o `sessionid` entra na sessão. |
| `cookies.json` | Mesmo risco: export da Cookie-Editor com a sessão da conta. |
| `.env` | Costuma guardar `OPENAI_API_KEY`, `GROQ_API_KEY` e outros segredos locais. |
| `OPENAI_API_KEY` | Chave da OpenAI. Uso indevido gera custo e acesso à conta. |
| `GROQ_API_KEY` | Chave da Groq. O mesmo risco de uso indevido e custo. |

Lembretes:

- **Não commite `cookies.txt`.** O arquivo está no `.gitignore`; confira `git status` antes de cada commit.
- **Não commite `.env`.** Prefira variáveis de ambiente no servidor ou no shell.
- **Não commite `OPENAI_API_KEY` nem `GROQ_API_KEY`.** Não as coloque em código, README, exemplos, issues ou histórico de comandos compartilhado.
- Use uma **conta secundária** do Instagram para cookies. Nunca a conta principal da marca.
- O CLI não deve imprimir valores de cookies nem de chaves. Se isso acontecer, trate como vulnerabilidade e reporte em privado.

`cookies.json`, `cookies.txt` e `.env` já estão no `.gitignore`. Isso reduz o risco, mas não substitui a revisão do que vai no commit.

## Se um segredo vazou

1. **Cookies / sessão do Instagram:** saia da conta no navegador de onde os cookies foram exportados (isso invalida a sessão) e troque a senha.
2. **`OPENAI_API_KEY`:** revogue a chave no painel da OpenAI e gere outra.
3. **`GROQ_API_KEY`:** revogue a chave no painel da Groq e gere outra.
4. Remova o valor do histórico se ele já foi commitado e avise no reporte privado. Trocar a chave ou invalidar a sessão vem antes de limpar o git.

## Escopo

Entram nesta política falhas que exponham sessão, chaves, `.env`, arquivos de cookies ou dados locais do usuário.

Uso da ferramenta contra os termos do Instagram, scraping abusivo ou problemas só de rate-limit da Meta ficam fora deste canal, salvo quando houver vazamento de credencial.
