"""Command-line interface for Instagram Reels transcription and profile monitoring."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .cookies import CookieError, cookie_safe_summary, load_cookies, resolve_cookies_path
from .dashboard import export_dashboard
from .doctor import run_doctor
from .envfile import load_dotenv
from .output import FORMAT_CHOICES
from .pipeline import PipelineConfig, collect_targets, run_pipeline
from .profile import parse_since
from .sna import export_sna
from .store import default_db_path, export_datasets
from .transcribe import PROVIDER_CHOICES, TranscriptionError, resolve_provider, setup_help_message

SECONDARY_ACCOUNT_WARNING = (
    "Aviso: use uma conta secundária do Instagram para cookies e monitoramento de perfis. "
    "Scraping pode limitar a conta. Nunca compartilhe cookies.txt, cookies.json ou .env."
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reels-transcriber",
        description=(
            "Baixa e transcreve Reels do Instagram (URL única, lista ou perfis de referência) "
            "para Markdown/JSON com métricas de engajamento."
        ),
    )
    parser.add_argument(
        "targets",
        nargs="*",
        help="URL de Reel/Post, @username ou URL de perfil.",
    )
    parser.add_argument("--file", "-f", help="Arquivo com uma URL ou perfil por linha.")
    parser.add_argument("--profile", "-p", help="Monitorar um perfil (@username ou URL).")
    parser.add_argument(
        "--profiles-file",
        help="Arquivo de perfis de referência (um @username ou URL por linha).",
    )
    parser.add_argument("--limit", type=int, default=12, help="Quantidade máxima de Reels por perfil (padrão: 12).")
    parser.add_argument("--since", help="Filtrar posts a partir desta data (YYYY-MM-DD).")
    parser.add_argument(
        "--provider",
        choices=PROVIDER_CHOICES,
        default="auto",
        help="Provedor de transcrição: auto, openai, groq ou local.",
    )
    parser.add_argument("--model", help="Modelo de transcrição (sobrescreve o padrão do provedor).")
    parser.add_argument("--language", help="Idioma do áudio (ex.: pt, en). Omita para detectar.")
    parser.add_argument(
        "--output-dir",
        "-o",
        default="output",
        help="Diretório de saída (padrão: ./output).",
    )
    parser.add_argument(
        "--format",
        choices=FORMAT_CHOICES,
        default="both",
        dest="fmt",
        help="Formato de saída: md, json ou both (padrão).",
    )
    parser.add_argument("--force", action="store_true", help="Retranscrever Reels já existentes.")
    parser.add_argument("--cookies", help="Arquivo cookies.txt (Netscape) ou cookies.json (Cookie-Editor).")
    parser.add_argument(
        "--delay",
        type=float,
        default=3.0,
        help="Pausa em segundos entre pedidos ao Instagram (padrão: 3.0).",
    )
    parser.add_argument(
        "--extract-frames",
        action="store_true",
        help="Extrair frames representativos para leitura de texto na tela.",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=4,
        help="Quantidade máxima de frames por Reel (padrão: 4).",
    )
    parser.add_argument(
        "--scene-frames",
        action="store_true",
        help="Priorizar frame do gancho (0.5s) e mudanças de cena detectadas pelo ffmpeg.",
    )
    parser.add_argument(
        "--fetch-comments",
        action="store_true",
        help="Coletar comentários do Reel (costuma exigir --cookies de conta secundária).",
    )
    parser.add_argument(
        "--max-comments",
        type=int,
        default=50,
        help="Quantidade máxima de comentários por Reel (padrão: 50).",
    )
    parser.add_argument(
        "--fetch-replies",
        action="store_true",
        help="Coletar respostas dos comentários (threads reply_to) para análise de rede (SNA).",
    )
    parser.add_argument(
        "--max-replies-per-comment",
        type=int,
        default=5,
        help="Quantidade máxima de respostas por comentário (padrão: 5).",
    )
    parser.add_argument(
        "--analyze-llm",
        action="store_true",
        help="Pedir um resumo qualitativo opcional via Groq/OpenAI (desligado por padrão).",
    )
    parser.add_argument(
        "--classify-comments",
        action="store_true",
        help="Classificar intenção e ironia dos comentários em lote via LLM (1 chamada por Reel).",
    )
    parser.add_argument(
        "--db",
        help="Caminho do banco SQLite de histórico/snapshots (padrão: <output-dir>/reels.db).",
    )
    parser.add_argument(
        "--no-db",
        action="store_true",
        help="Desativar persistência automática no banco SQLite.",
    )
    parser.add_argument(
        "--export-sna",
        action="store_true",
        help="Exportar relatório e grafo SNA (sna_report.md, sna_edges.csv, sna_graph.json) do SQLite.",
    )
    parser.add_argument(
        "--export-dataset",
        action="store_true",
        help="Exportar Feature Store tabular (reels_features.csv, comments_dataset.csv, features_report.md).",
    )
    parser.add_argument(
        "--export-dashboard",
        action="store_true",
        help="Exportar dashboard HTML interativo autossuficiente (dashboard.html) sobre o SQLite.",
    )
    parser.add_argument(
        "--subtitles",
        action="store_true",
        help="Exportar legendas .srt/.vtt com timestamps (Groq, faster-whisper local ou OpenAI whisper-1).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Workers paralelos pós-download para ffmpeg, transcrição e LLM (padrão: 1).",
    )
    parser.add_argument(
        "--mcp",
        action="store_true",
        help="Executar servidor MCP (JSON-RPC 2.0 via stdio) para agentes de IA.",
    )
    parser.add_argument("--doctor", action="store_true", help="Checar dependências e provedores.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)

    if args.doctor:
        code, report = run_doctor()
        sys.stdout.write(report)
        return code

    if args.mcp:
        from .mcp_server import serve_stdio

        return serve_stdio()

    if args.limit is not None and args.limit <= 0:
        sys.stderr.write("--limit deve ser um inteiro positivo.\n")
        return 2
    if args.delay < 0:
        sys.stderr.write("--delay não pode ser negativo.\n")
        return 2
    if args.max_frames <= 0:
        sys.stderr.write("--max-frames deve ser um inteiro positivo.\n")
        return 2
    if args.max_comments <= 0:
        sys.stderr.write("--max-comments deve ser um inteiro positivo.\n")
        return 2
    if args.max_replies_per_comment < 0:
        sys.stderr.write("--max-replies-per-comment não pode ser negativo.\n")
        return 2
    if args.workers <= 0:
        sys.stderr.write("--workers deve ser um inteiro positivo.\n")
        return 2

    try:
        since = parse_since(args.since)
        targets = collect_targets(
            args.targets,
            file_path=args.file,
            profile=args.profile,
            profiles_file=args.profiles_file,
        )
    except (ValueError, FileNotFoundError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 2

    output_dir = Path(args.output_dir)
    db_path = Path(args.db) if args.db else default_db_path(output_dir)

    if not targets:
        if args.export_sna or args.export_dataset or args.export_dashboard:
            if not db_path.is_file():
                sys.stderr.write(f"Banco SQLite não encontrado: {db_path}\n")
                return 2
            if args.export_sna:
                sna_files = export_sna(db_path, output_dir)
                print(f"SNA: {sna_files['markdown']}")
                print(f"Arestas CSV: {sna_files['csv']}")
            if args.export_dataset:
                ds_files = export_datasets(db_path, output_dir)
                print(f"Features CSV: {ds_files['reels_csv']}")
                print(f"Comentários CSV: {ds_files['comments_csv']}")
                print(f"Relatório DS: {ds_files['report_md']}")
            if args.export_dashboard:
                dash_path = export_dashboard(db_path, output_dir)
                print(f"Dashboard HTML: {dash_path}")
            return 0
        sys.stderr.write(
            "Informe uma URL, --file, --profile, --profiles-file, --export-sna, --export-dataset, --export-dashboard ou use --doctor.\n"
        )
        return 2

    cookies_path = None
    try:
        resolved = resolve_cookies_path(args.cookies)
        if resolved:
            cookies_path = resolved
            cookies = load_cookies(resolved)
            print(f"Cookies carregados de {resolved.name} ({cookie_safe_summary(cookies)}).")
            print(SECONDARY_ACCOUNT_WARNING)
        elif any(target.kind == "profile" for target in targets) or args.fetch_comments:
            print(SECONDARY_ACCOUNT_WARNING)
        if args.fetch_comments:
            print(
                "Aviso: --fetch-comments costuma exigir cookies de uma conta secundária. "
                "Se o Instagram bloquear, a transcrição segue e o erro fica em comments_error."
            )
    except CookieError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2

    try:
        provider = resolve_provider(args.provider)
    except TranscriptionError as exc:
        sys.stderr.write(f"{exc}\n")
        if str(exc) != setup_help_message():
            sys.stderr.write(setup_help_message() + "\n")
        return 2

    print(f"Provedor de transcrição: {provider}")
    config = PipelineConfig(
        output_dir=output_dir,
        fmt=args.fmt,
        provider=args.provider,
        model=args.model,
        language=args.language,
        force=args.force,
        delay=args.delay,
        extract_frames=args.extract_frames,
        max_frames=args.max_frames,
        scene_frames=args.scene_frames,
        cookies_path=cookies_path,
        limit=args.limit,
        since=since,
        fetch_comments=args.fetch_comments,
        max_comments=args.max_comments,
        fetch_replies=args.fetch_replies,
        max_replies_per_comment=args.max_replies_per_comment,
        analyze_llm=args.analyze_llm,
        classify_comments=args.classify_comments,
        use_db=not args.no_db,
        db_path=db_path if not args.no_db else None,
        export_sna=args.export_sna,
        export_dataset=args.export_dataset,
        export_dashboard=args.export_dashboard,
        subtitles=args.subtitles,
        workers=args.workers,
    )
    result = run_pipeline(targets, config)
    ok = sum(1 for item in result.items if item.status == "ok")
    skipped = sum(1 for item in result.items if item.status == "skipped")
    errors = sum(1 for item in result.items if item.status == "error")
    print(f"Concluído: {ok} ok, {skipped} pulados, {errors} erros.")
    metrics = result.run_metrics or {}
    if metrics.get("duration_sec_total") is not None:
        avg = metrics.get("avg_sec_per_reel")
        avg_txt = f" ({avg}s/Reel)" if avg is not None else ""
        print(f"Telemetria: {metrics['duration_sec_total']}s total{avg_txt}")
    if result.index_path:
        print(f"Índice: {result.index_path}")
    return 1 if errors and not ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
