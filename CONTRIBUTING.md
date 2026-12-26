# Como contribuir

Obrigado por contribuir com o Instagram Reels Transcriber. Mantenha cada PR pequeno e focado.

## Ambiente

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install pytest
python3 reels.py --doctor
```

O `--doctor` confere Python, `ffmpeg`, dependências e o provedor de transcrição. Corrija o que ele apontar antes de seguir.

## Testes

```bash
pytest
```

Os testes não precisam de cookies do Instagram nem de chaves de API. Rode `pytest` de novo depois de qualquer mudança.

## Pull requests

1. Crie um branch a partir de `main`.
2. Faça uma mudança por PR, com testes quando o comportamento mudar.
3. Rode `pytest` e `python3 reels.py --doctor` antes de abrir o PR.
4. Descreva o que mudou e por quê.
5. Não commite `cookies.json`, `cookies.txt` nem `.env`.
