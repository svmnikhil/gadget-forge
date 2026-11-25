"""W-c646a69a: a catalogue agent is switched on with the shell agent's tools, and has its brief."""
from pathlib import Path

import pytest

from swarm import supervisor
from swarm.supervisor import SwarmError

REPO = Path(__file__).resolve().parents[2]
BRIEF = REPO / "swarm" / "agents" / "catalogue" / "brief.md"
MODEL = "claude-fable-5-2"
FILE_TOOLS = ["Read", "Glob", "Grep", "Edit", "Write"]
FORBIDDEN = ["Bash", "BashOutput", "KillShell", "WebFetch", "WebSearch", "NotebookEdit", "Task", "Agent"]


def _cmd(tmp_path, agent="catalogue"):
    return supervisor.command(agent, "p", tmp_path / "mcp.json", MODEL, claude="claude")


def _after(cmd, flag):
    return cmd[cmd.index(flag) + 1].split(",")


def test_the_catalogue_profile_is_the_shell_agents(tmp_path):
    profile = supervisor.PROFILES["catalogue"]
    assert sorted(profile["tools"]) == sorted(FILE_TOOLS)
    assert profile["writes"] is True
    assert not profile.get("off")
    assert sorted(profile["tools"]) == sorted(supervisor.PROFILES["shell"]["tools"])


def test_command_builds_for_catalogue_with_edit_and_write_and_no_shell_or_web(tmp_path):
    cmd = _cmd(tmp_path)
    tools, allowed, denied = _after(cmd, "--tools"), _after(cmd, "--allowedTools"), _after(cmd, "--disallowedTools")
    assert sorted(tools) == sorted(FILE_TOOLS)
    assert "Edit" in allowed and "Write" in allowed
    for t in FORBIDDEN:
        assert t not in tools and t not in allowed, f"{t} is given to the catalogue agent"
    for t in ("Bash", "WebFetch", "WebSearch"):
        assert t in denied, f"{t} is not denied to the catalogue agent"
    assert "Edit" not in denied and "Write" not in denied
    assert [t for t in allowed if t.startswith("mcp__")] == [f"mcp__{supervisor.SERVER}__{t}" for t in supervisor.SWARM_TOOLS]
    assert f"mcp__{supervisor.SERVER}__forge_merge" in denied


def test_the_catalogue_session_is_held_like_every_other(tmp_path):
    cmd = _cmd(tmp_path)
    assert "--restricted" in cmd and "--strict-mcp-config" in cmd and "--no-session-persistence" in cmd
    assert cmd[cmd.index("--permission-prompts") + 1] == "none"
    assert "--resume" not in cmd and "--continue" not in cmd and "--dangerously-skip-permissions" not in cmd
    # apart from the brief it is given, the command is the shell agent's
    assert cmd[:-1] == _cmd(tmp_path, "shell")[:-1]


def test_the_brief_exists_and_is_what_the_session_is_given(tmp_path):
    assert BRIEF.is_file(), "swarm/agents/catalogue/brief.md does not exist"
    text = BRIEF.read_text().strip()
    assert text, "the catalogue brief is empty"
    cmd = _cmd(tmp_path)
    assert cmd[cmd.index("--append-system-prompt") + 1].startswith(text)


def test_the_brief_says_what_the_catalogue_agent_does_and_must_not_do():
    assert BRIEF.is_file(), "swarm/agents/catalogue/brief.md does not exist"
    text = BRIEF.read_text()
    low = text.lower()
    assert "catalogue" in low
    for word in ("swarm_brief", "swarm_submit", "swarm_run", "approach", "handoff", "release", "notebook"):
        assert word in text, f"the brief never mentions {word}"
    assert "one item per turn" in low
    assert "only the files" in low, "the brief must say it edits only the item's files"
    assert "no shell" in low
    assert "datasheet" in low, "the brief must say a number is never presented as a datasheet fact unless sourced"
    assert "judged" in low, "the brief must say anything judged rather than sourced is marked as such"
    assert "webfetch" not in low and "websearch" not in low and "bash" not in low


def test_nothing_else_about_what_agents_may_do_has_changed(tmp_path):
    read = ["Read", "Glob", "Grep"]
    expected = {
        "conductor": (read, False),
        "examiner": (read, False),
        "platform": (FILE_TOOLS, True),
        "viewer": (FILE_TOOLS, True),
        "shell": (FILE_TOOLS, True),
        "catalogue": (FILE_TOOLS, True),
        "corpus": (["WebFetch", "WebSearch"], False),
    }
    assert set(supervisor.PROFILES) == set(expected)
    for agent, (tools, writes) in expected.items():
        assert sorted(supervisor.PROFILES[agent]["tools"]) == sorted(tools), agent
        assert supervisor.PROFILES[agent]["writes"] is writes, agent
        assert bool(supervisor.PROFILES[agent].get("off")) == (agent == "corpus"), agent
    with pytest.raises(SwarmError):
        supervisor.command("corpus", "p", tmp_path / "mcp.json", MODEL)


def test_an_examined_catalogue_item_goes_to_the_catalogue_agent():
    assert supervisor.turn_for({"status": "examined", "element": "catalogue"}) == ("catalogue", "preflight")
    assert "catalogue" in supervisor.PROFILES and not supervisor.PROFILES["catalogue"].get("off")
