"""E2E tests for the flow-trace checks, over the real MCP server on stdio.

The server runs in its own process with a throwaway home, offline. The trace is
placed where ai-native-sdlc-engine writes it.
"""

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

_ROOT = Path(__file__).resolve().parents[2]
_SESSION = "SESSION-20260101-000000-abcd"


def _engine_run(home: Path, trace_home: Path, steps: list) -> None:
    """Write the engine's session pointer and a flow-trace holding the steps.

    Args:
        home: Home folder, holding .claude.
        trace_home: Engine home the trace is written under.
        steps: Step markers to record.
    """
    pointer = home / ".claude" / "memory" / ".current-session.json"
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(json.dumps({"current_session_id": _SESSION}), encoding="utf-8")
    folder = trace_home / "memory" / "logs" / "sessions" / _SESSION
    folder.mkdir(parents=True)
    trace = {"pipeline": [{"step": step} for step in steps]}
    (folder / "flow-trace.json").write_text(json.dumps(trace), encoding="utf-8")


def _call(home: Path, tool: str, arguments: dict, extra_env: dict = None) -> dict:
    """Start the server on stdio, call one tool and return its JSON answer.

    Args:
        home: Home folder for the server process.
        tool: Tool name.
        arguments: Tool arguments.
        extra_env: Further environment variables.

    Returns:
        dict: The parsed tool result.
    """
    env = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if name in os.environ}
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        PYTHONPATH=os.pathsep.join(filter(None, sys.path)),
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        **(extra_env or {}),
    )
    params = StdioServerParameters(command=sys.executable, args=[str(_ROOT / "server.py")], env=env)

    async def _run():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool(tool, arguments)

    result = asyncio.run(asyncio.wait_for(_run(), 90))
    return json.loads(result.content[0].text)


def _write_call(home: Path, extra_env: dict = None) -> dict:
    """Ask the server whether a Write is allowed."""
    return _call(home, "validate_tool_call", {"tool_name": "Write", "tool_input": "{}"}, extra_env)


def test_engine_trace_without_level2_is_allowed_without_warning(tmp_path: Path) -> None:
    """A complete Level 1 trace under ~/.claude passes; no Level 2 marker is asked for."""
    _engine_run(tmp_path, tmp_path / ".claude", ["LEVEL_1_SESSION", "LEVEL_1_CONTEXT"])

    answer = _write_call(tmp_path)

    assert (answer["allowed"], answer["blocks"], answer["warnings"]) == (True, [], [])


def test_session_step_alone_warns_but_does_not_block(tmp_path: Path) -> None:
    """Under SDLC_HOME, LEVEL_1_SESSION does not stand in for the context read."""
    engine_home = tmp_path / "engine"
    _engine_run(tmp_path, engine_home, ["LEVEL_1_SESSION"])

    answer = _write_call(tmp_path, {"SDLC_HOME": str(engine_home)})

    assert answer["allowed"] is True
    assert [w for w in answer["warnings"] if "LEVEL_1_CONTEXT" in w]
    assert len(answer["warnings"]) == 1


def test_no_trace_gives_no_warning(tmp_path: Path) -> None:
    """Without a trace the checks stay silent."""
    answer = _write_call(tmp_path)

    assert (answer["allowed"], answer["warnings"]) == (True, [])


def test_level_completion_reports_level1_only(tmp_path: Path) -> None:
    """Level completion reads the engine's trace and has no Level 2 entry."""
    _engine_run(tmp_path, tmp_path / ".claude", ["LEVEL_1_SESSION", "LEVEL_1_CONTEXT"])

    answer = _call(tmp_path, "check_level_completion", {})

    assert answer["trace_found"] is True
    assert answer["all_complete"] is True
    assert not [key for key in answer if key.startswith("level2")]
