"""Tests for the stdlib MCP JSON-RPC 2.0 stdio server."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from reels_transcriber.mcp_server import MCP_PROTOCOL_VERSION, handle_request
from reels_transcriber.models import ReelComment, ReelMetadata, ReelRecord
from reels_transcriber.store import default_db_path, save_record_to_db


def test_mcp_initialize_ping_and_tools_list() -> None:
    init = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init is not None
    assert init["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert init["result"]["serverInfo"]["name"] == "instagram-reels-transcriber"

    assert handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert handle_request({"jsonrpc": "2.0", "id": 2, "method": "ping"}) == {
        "jsonrpc": "2.0",
        "id": 2,
        "result": {},
    }

    tools_resp = handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert tools_resp is not None
    names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert names == {"doctor", "transcribe_reel", "list_reels", "get_reel_detail", "get_sna_report", "export_artifacts"}

    unknown = handle_request({"jsonrpc": "2.0", "id": 4, "method": "no/such"})
    assert unknown is not None and unknown["error"]["code"] == -32601


def test_mcp_db_tools_and_error_handling(tmp_path: Path) -> None:
    missing = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "list_reels", "arguments": {"output_dir": str(tmp_path)}},
        }
    )
    assert missing is not None and missing["result"]["isError"] is True

    db_path = default_db_path(tmp_path)
    save_record_to_db(
        db_path,
        ReelRecord(
            metadata=ReelMetadata(
                shortcode="MCP01",
                url="https://www.instagram.com/reel/MCP01/",
                author="creator_mcp",
                caption="Teste @hub_mcp #mcp",
                likes=500,
                comments=20,
            ),
            transcript="hello world",
            provider="openai",
            model="gpt-transcribe",
            comments=[ReelComment(text="Muito bom!", author="viewer_1", likes=3)],
            analytics={"hashtags": ["#mcp"], "sentiment": {"overall_label": "positive", "average_score": 1.0}},
        ),
    )

    listed = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "list_reels", "arguments": {"output_dir": str(tmp_path), "author": "@creator_mcp"}},
        }
    )
    assert listed is not None and listed["result"]["isError"] is False
    payload = json.loads(listed["result"]["content"][0]["text"])
    assert payload["count"] == 1
    assert payload["reels"][0]["shortcode"] == "MCP01"

    detail = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 111,
            "method": "tools/call",
            "params": {"name": "get_reel_detail", "arguments": {"output_dir": str(tmp_path), "shortcode": "MCP01"}},
        }
    )
    assert detail is not None and detail["result"]["isError"] is False
    detail_data = json.loads(detail["result"]["content"][0]["text"])
    assert detail_data["transcript"] == "hello world"
    assert detail_data["top_comments"][0]["author"] == "viewer_1"

    missing_detail = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 112,
            "method": "tools/call",
            "params": {"name": "get_reel_detail", "arguments": {"output_dir": str(tmp_path), "shortcode": "NOPE"}},
        }
    )
    assert missing_detail is not None and missing_detail["result"]["isError"] is True

    sna_resp = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "get_sna_report", "arguments": {"output_dir": str(tmp_path)}},
        }
    )
    assert sna_resp is not None and sna_resp["result"]["isError"] is False
    sna = json.loads(sna_resp["result"]["content"][0]["text"])
    assert sna["summary"]["reels_count"] == 1

    exp_resp = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 13,
            "method": "tools/call",
            "params": {
                "name": "export_artifacts",
                "arguments": {"output_dir": str(tmp_path), "targets": ["sna", "dataset", "dashboard"]},
            },
        }
    )
    assert exp_resp is not None and exp_resp["result"]["isError"] is False
    assert (tmp_path / "dashboard.html").is_file()
    assert (tmp_path / "sna_report.md").is_file()
    assert (tmp_path / "reels_features.csv").is_file()


def test_mcp_stdio_subprocess_roundtrip() -> None:
    req = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        + "\n"
    )
    proc = subprocess.run(
        [sys.executable, "reels.py", "--mcp"],
        input=req,
        text=True,
        capture_output=True,
        timeout=15,
        check=True,
    )
    lines = [json.loads(line) for line in proc.stdout.strip().splitlines()]
    assert len(lines) == 2
    assert lines[0]["id"] == 1
    assert lines[1]["id"] == 2
    assert len(lines[1]["result"]["tools"]) == 6
