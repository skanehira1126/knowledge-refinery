from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import yaml


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from knowledge_refinery import get_version  # noqa: E402


EXPECTED_SKILLS = {
    "refinery-curate-context",
    "refinery-review-session",
    "refinery-propose-improvements",
    "refinery-project",
    "refinery-experience",
    "refinery-memory",
    "refinery-instructions",
    "refinery-maintenance",
    "refinery-handoff",
    "refinery-issue",
}


def _read_json(path: Path) -> dict[str, object]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return raw


def _skill_header(path: Path) -> dict[str, object]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        raise ValueError(f"Skill is missing YAML front matter: {path}")
    block = text.split("\n---\n", 1)[0][4:]
    raw = yaml.safe_load(block)
    if not isinstance(raw, dict):
        raise ValueError(f"Skill front matter must be a mapping: {path}")
    return raw


def _validate_plugin() -> None:
    plugin = _read_json(ROOT / ".codex-plugin" / "plugin.json")
    if plugin.get("name") != "knowledge-refinery":
        raise ValueError("Plugin name must be knowledge-refinery")
    if plugin.get("version") != get_version():
        raise ValueError(
            f"Plugin/Python version drift: plugin={plugin.get('version')}, python={get_version()}"
        )
    if plugin.get("skills") != "./skills/" or plugin.get("mcpServers") != "./.mcp.json":
        raise ValueError("Plugin skill or MCP path does not match the repository layout")
    interface = plugin.get("interface", {})
    prompts = interface.get("defaultPrompt", []) if isinstance(interface, dict) else []
    if isinstance(prompts, list) and len(prompts) > 3:
        raise ValueError("Codex accepts at most three interface.defaultPrompt entries")


def _validate_mcp(path: Path) -> None:
    mcp = _read_json(path)
    servers = mcp.get("mcpServers")
    if not isinstance(servers, dict) or "knowledge-refinery" not in servers:
        raise ValueError(f"{path} must define the knowledge-refinery server")
    server = servers["knowledge-refinery"]
    if not isinstance(server, dict):
        raise ValueError("knowledge-refinery MCP server config must be an object")
    expected_server = {
        "command": "knowledge-refinery",
        "args": ["mcp", "serve"],
    }
    for key, expected in expected_server.items():
        if server.get(key) != expected:
            raise ValueError(
                f"{path}: MCP server {key} drift: expected={expected}, actual={server.get(key)}"
            )


def _validate_skills() -> None:
    skill_names = {path.parent.name for path in (ROOT / "skills").glob("*/SKILL.md")}
    if skill_names != EXPECTED_SKILLS:
        raise ValueError(
            f"Unexpected distributed skills: expected={sorted(EXPECTED_SKILLS)}, "
            f"actual={sorted(skill_names)}"
        )
    for name in sorted(EXPECTED_SKILLS):
        header = _skill_header(ROOT / "skills" / name / "SKILL.md")
        if header.get("name") != name:
            raise ValueError(f"Skill name does not match its directory: {name}")
        if not isinstance(header.get("description"), str) or not header["description"]:
            raise ValueError(f"Skill description is missing: {name}")
        agent_path = ROOT / "skills" / name / "agents" / "openai.yaml"
        if not agent_path.is_file():
            raise ValueError(f"Skill agent interface is missing: {name}")
        agent = yaml.safe_load(agent_path.read_text(encoding="utf-8"))
        interface = agent.get("interface") if isinstance(agent, dict) else None
        if not isinstance(interface, dict):
            raise ValueError(f"Skill agent interface must be a mapping: {name}")
        default_prompt = interface.get("default_prompt")
        if not isinstance(default_prompt, str) or f"${name}" not in default_prompt:
            raise ValueError(f"Skill default prompt must invoke ${name}")
        if name in {
            "refinery-handoff",
            "refinery-review-session",
            "refinery-propose-improvements",
        }:
            _validate_explicit_skill(name, agent)


def _validate_explicit_skill(name: str, agent: dict[str, object]) -> None:
    policy = agent.get("policy")
    if not isinstance(policy, dict) or policy.get("allow_implicit_invocation") is not False:
        raise ValueError(f"{name} must require explicit invocation")
    if name != "refinery-handoff":
        return
    for reference in ("create.md", "resume.md", "cleanup.md"):
        if not (ROOT / "skills/refinery-handoff/references" / reference).is_file():
            raise ValueError(f"Handoff workflow reference is missing: {reference}")


def _validate_marketplace() -> None:
    marketplace = _read_json(ROOT / ".agents" / "plugins" / "marketplace.json")
    plugins = marketplace.get("plugins")
    if not isinstance(plugins, list) or not any(
        isinstance(item, dict) and item.get("name") == "knowledge-refinery" for item in plugins
    ):
        raise ValueError("Personal marketplace is missing knowledge-refinery")


def _validate_claude_distribution() -> None:
    root = ROOT / ".claude-plugin"
    manifest = _read_json(root / "plugin.json")
    marketplace = _read_json(root / "marketplace.json")
    (entry,) = marketplace["plugins"]
    if entry["name"] != manifest["name"] or entry["source"] != "./":
        raise ValueError("Claude marketplace must install the plugin from this repository")
    paths = [ROOT / path for path in entry["skills"]]
    if {path.name for path in paths} != EXPECTED_SKILLS or len(paths) != len(EXPECTED_SKILLS):
        raise ValueError("Claude marketplace must expose each distributed skill once")
    for path in paths:
        header = _skill_header(path / "SKILL.md")
        canonical = ROOT / "skills" / path.name
        agent = yaml.safe_load((canonical / "agents/openai.yaml").read_text(encoding="utf-8"))
        manual = agent.get("policy", {}).get("allow_implicit_invocation") is False
        if (
            header.get("name") != path.name
            or header.get("disable-model-invocation", False) is not manual
        ):
            raise ValueError(f"Claude skill identity or invocation policy differs: {path.name}")
        if manual:
            target = "${CLAUDE_PLUGIN_ROOT}/skills/" + path.name + "/SKILL.md"
            if target not in (path / "SKILL.md").read_text(encoding="utf-8"):
                raise ValueError(f"Claude skill must load the shared workflow: {path.name}")
        elif path != canonical:
            raise ValueError(f"Claude skill must use the shared source: {path.name}")


async def _validate_codex_loading() -> None:
    """Check what the actual Codex host discovers, without installing the plugin."""
    with TemporaryDirectory(prefix="refinery-codex-") as directory:
        server = await asyncio.create_subprocess_exec(
            "codex",
            "app-server",
            "--stdio",
            cwd=directory,
            env={**os.environ, "CODEX_HOME": directory},
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        assert server.stdin is not None and server.stdout is not None
        writer, reader = server.stdin, server.stdout

        async def request(request_id: int, method: str, params: dict) -> dict:
            message = {"id": request_id, "method": method, "params": params}
            writer.write(json.dumps(message).encode() + b"\n")
            await writer.drain()
            while line := await reader.readline():
                response = json.loads(line)
                if response.get("id") == request_id:
                    if "error" in response:
                        raise ValueError(f"Codex {method}: {response['error']}")
                    return response["result"]
            raise ValueError(f"Codex stopped before replying to {method}")

        try:
            async with asyncio.timeout(30):
                await request(
                    1,
                    "initialize",
                    {
                        "clientInfo": {"name": "refinery_validation", "version": "1"},
                        "capabilities": {"experimentalApi": True},
                    },
                )
                writer.write(b'{"method":"initialized"}\n')
                result = await request(
                    2,
                    "plugin/read",
                    {
                        "marketplacePath": str(ROOT / ".agents/plugins/marketplace.json"),
                        "pluginName": "knowledge-refinery",
                    },
                )
        finally:
            if server.returncode is None:
                server.terminate()
            await server.wait()

    plugin = result["plugin"]
    events = sorted(hook["eventName"] for hook in plugin["hooks"])
    if events != [
        "postToolUse",
        "preToolUse",
        "sessionStart",
        "subagentStart",
        "userPromptSubmit",
    ]:
        raise ValueError(f"Unexpected hooks discovered by Codex: {events}")
    if plugin["mcpServers"] != ["knowledge-refinery"]:
        raise ValueError(f"Unexpected MCP servers discovered by Codex: {plugin['mcpServers']}")
    if {skill["name"] for skill in plugin["skills"]} != {
        f"knowledge-refinery:{name}" for name in EXPECTED_SKILLS
    }:
        raise ValueError("Codex did not discover the expected plugin skills")


def validate() -> None:
    _validate_plugin()
    sidebar = ROOT / "src" / "knowledge_refinery" / "data" / "sidebar" / "index.html"
    if not sidebar.read_text(encoding="utf-8").startswith("<!doctype html>"):
        raise ValueError("Missing Sidebar App bundle. Run npm run build in ui/sidebar.")
    _validate_mcp(ROOT / ".mcp.json")
    _validate_mcp(ROOT / ".claude-plugin" / "plugin.json")
    _validate_skills()
    _validate_marketplace()
    _validate_claude_distribution()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--codex", action="store_true", help="also load the plugin in Codex CLI")
    args = parser.parse_args()
    validate()
    if args.codex:
        asyncio.run(_validate_codex_loading())
    print("Distribution validation passed")
