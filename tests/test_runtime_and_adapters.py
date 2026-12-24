"""Tests for the high-level Runtime SDK, OpenAI-compatible adapter, and stdio MCP server."""
from __future__ import annotations

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest

from skillpm import Runtime, formats
from skillpm.adapters import mcp_server
from skillpm.adapters.openai_compat import inject_cards_into_messages
from skillpm.manager import session

REPO_ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def mock_openai_server(responder):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            content = responder(body)
            reply = json.dumps({
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "model": body["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/v1"
    finally:
        srv.shutdown()
        srv.server_close()


class RuntimeAndAdaptersTests(unittest.TestCase):
    def _install_blender(self, root: Path) -> Path:
        home = root / "store"
        zpath = root / "blender-4-5-1.2.0.cartridge.zip"
        h = formats.build(REPO_ROOT / "cartridges" / "blender-4-5", zpath)
        with session(home) as db:
            db.install(file=zpath, pin=h)
        return home

    def test_runtime_prepare_and_inject_cards(self):
        with tempfile.TemporaryDirectory() as td:
            home = self._install_blender(Path(td))
            rt = Runtime.from_store(home)
            ctx = rt.prepare(
                query="bmesh.ops.bevel SUPERELLIPSE miter_outer",
                packages=["blender-4-5"],
                model_id="Qwen/Qwen4-35B-A3B",
                output_contract="script_block",
            )
            self.assertEqual(ctx.packages, ("osc/blender-4-5",))
            self.assertIsNone(ctx.active_reflex)
            self.assertGreaterEqual(len(ctx.cards), 1)
            self.assertIn("SUPERELLIPSE", ctx.system_block)

            msgs = inject_cards_into_messages(
                [{"role": "system", "content": "You are a helper."}, {"role": "user", "content": "Help"}],
                ctx.system_block,
            )
            self.assertEqual(len(msgs), 2)
            self.assertIn("You are a helper.", msgs[0]["content"])
            self.assertIn("SUPERELLIPSE", msgs[0]["content"])

    def test_openai_adapter_cards_and_subtract_before_add_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            home = self._install_blender(Path(td))
            rt = Runtime.from_store(home)
            seen_calls = []

            def responder(body):
                seen_calls.append(body)
                has_cards = any("Verified Local Skill Reference" in str(m.get("content", "")) for m in body["messages"])
                # Simulate small-model double-bracket card distraction on attempt 1, clean on bare retry!
                return "[[true, false, true]]" if has_cards else "[true, false, true]"

            with mock_openai_server(responder) as url:
                res = rt.chat_completion(
                    base_url=url,
                    model="Qwen/Qwen3-4B",
                    messages=[{"role": "user", "content": "Return tris_convert_to_quads flags."}],
                    packages=["blender-4-5"],
                    output_contract="json_array",
                    recipe="bbb",
                    fallback_bare_on_violation=True,
                )
            self.assertTrue(res["ok"])
            self.assertEqual(res["content"], "[true, false, true]")
            self.assertEqual([a["mode"] for a in res["attempts"]], ["cards_only", "bare_base"])
            self.assertEqual(len(seen_calls), 2)

    def test_mcp_server_protocol_and_tools(self):
        with tempfile.TemporaryDirectory() as td:
            home = self._install_blender(Path(td))

            init_resp = mcp_server.handle_message(home, {"jsonrpc": "2.0", "id": 1, "method": "initialize"})
            self.assertEqual(init_resp["result"]["serverInfo"]["name"], "osc-skillpm")

            list_tools = mcp_server.handle_message(home, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            tool_names = {t["name"] for t in list_tools["result"]["tools"]}
            self.assertEqual(tool_names, {"list_skills", "search_cards", "get_card", "plan_skill"})

            skills_resp = mcp_server.handle_message(
                home, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_skills", "arguments": {}}}
            )
            self.assertFalse(skills_resp["result"]["isError"])
            skills_data = json.loads(skills_resp["result"]["content"][0]["text"])
            self.assertEqual(skills_data["skills"][0]["id"], "osc/blender-4-5")

            search_resp = mcp_server.handle_message(
                home,
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "search_cards", "arguments": {"query": "Emission Color", "limit": 3}},
                },
            )
            hits = json.loads(search_resp["result"]["content"][0]["text"])["hits"]
            self.assertGreaterEqual(len(hits), 1)
            card_id = hits[0]["id"]

            card_resp = mcp_server.handle_message(
                home,
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "get_card", "arguments": {"package": "blender-4-5", "card_id": card_id}},
                },
            )
            card_data = json.loads(card_resp["result"]["content"][0]["text"])
            self.assertEqual(card_data["card"]["id"], card_id)
