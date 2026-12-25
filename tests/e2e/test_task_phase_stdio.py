"""E2E tests over stdio: the task-breakdown check is inactive and no data/ tree is made.

The real server runs from a copy of this repository, offline, with a throwaway
home folder.
"""

import asyncio
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

_ROOT = Path(__file__).resolve().parents[2]
_PASSED_ON = ("PATH", "SYSTEMROOT", "TEMP", "TMP")


async def _check(server: Path, home: Path) -> tuple:
    """Start the server and ask for the task-breakdown check.

    Args:
        server: server.py of the copied repository.
        home: Throwaway home folder.

    Returns:
        tuple: The tool description and its JSON reply.
    """
    env = {name: os.environ[name] for name in _PASSED_ON if name in os.environ}
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        PYTHONPATH=os.pathsep.join(filter(None, sys.path)),
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    params = StdioServerParameters(command=sys.executable, args=[str(server)], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            reply = await session.call_tool("check_task_breakdown", {})
    description = next(tool.description for tool in tools if tool.name == "check_task_breakdown")
    return description, json.loads(reply.content[0].text)


@pytest.fixture
def server(tmp_path: Path) -> Path:
    """Copy the repository two levels deep, so a stray data/ folder is visible.

    Args:
        tmp_path: Temporary directory.

    Returns:
        Path: The copied server.py.
    """
    copy = tmp_path / "workspace" / "repo"
    shutil.copytree(_ROOT, copy, ignore=shutil.ignore_patterns(".git", "tests", "__pycache__"))
    return copy / "server.py"


def test_nothing_is_pending_and_no_data_tree_appears_outside_home(tmp_path: Path, server: Path) -> None:
    """A fresh machine has nothing pending, and the fallback folder is under home."""
    home = tmp_path / "home"
    home.mkdir()

    description, reply = asyncio.run(_check(server, home))

    assert "Inactive" in description
    assert reply["pending"] is False
    assert not (tmp_path / "workspace" / "data").exists()
    assert not (tmp_path / "data").exists()
    assert (home / ".claude-insight" / "data").is_dir()


def test_a_flag_written_by_hand_is_still_reported(tmp_path: Path, server: Path) -> None:
    """The check itself still works when a flag file exists."""
    home = tmp_path / "home"
    memory = home / ".claude" / "memory"
    flags = home / ".claude"
    (memory / "config").mkdir(parents=True)
    (memory / "config" / ".current-session.json").write_text(
        json.dumps({"current_session_id": "SESSION-1"}), encoding="utf-8"
    )
    flag = flags / ".task-breakdown-pending-SESSION-1.json"
    flag.write_text(json.dumps({"created_at": datetime.now().isoformat()}), encoding="utf-8")

    _, reply = asyncio.run(_check(server, home))

    assert reply["pending"] is True
