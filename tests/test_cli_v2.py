import json
from pathlib import Path

import pytest
import yaml

from knowledge_refinery.cli import build_parser
from knowledge_refinery.cli import main
from tests._support import register_tags


@pytest.mark.parametrize(
    "args",
    [["status"], ["status", "--project-path", "."], ["project", "status", "--project-path=."]],
)
def test_status_mistakes_show_repo_command(
    args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as failure:
        main(args)
    assert failure.value.code == 2
    assert "knowledge-refinery project status --target <repo> --json" in capsys.readouterr().err


@pytest.mark.parametrize("args", [["deep-search", "status"], ["issue", "list"]])
def test_parser_rejects_removed_commands(
    args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """Check that help omits the removed command and capsys captures an error for its old args."""
    parser = build_parser()
    assert args[0] not in parser.format_help()
    with pytest.raises(SystemExit) as error:
        parser.parse_args(args)
    assert error.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_parser_exposes_v2_commands(tmp_path: Path) -> None:
    project = tmp_path / "pybr"
    vault = tmp_path / "refinery"
    args = build_parser().parse_args(
        [
            "project",
            "setup",
            "--target",
            str(project),
            "--vault",
            str(vault),
            "--project-id",
            "pybr",
        ]
    )

    assert args.command == "project"
    assert args.project_command == "setup"
    assert args.project_id == "pybr"
    assert args.agents is False
    assert args.summary is None
    assert args.tag is None
    assert args.technology is None

    alias = build_parser().parse_args(
        ["project", "setup", "--project", str(project), "--vault", str(vault)]
    )
    assert alias.target == str(project)
    experience_alias = build_parser().parse_args(
        ["experience", "search", "--target", str(project)]
    )
    assert experience_alias.project == str(project)


def test_project_status_returns_nonzero_when_unconfigured(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "unconfigured"
    project.mkdir()

    assert main(["project", "status", "--target", str(project), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["state"] == "unconfigured"


def test_vault_configure_reports_previous_vault_and_config_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    first = tmp_path / "first"
    second = tmp_path / "second"
    assert main(["vault", "init", "--root", str(first)]) == 0
    capsys.readouterr()
    assert main(["vault", "init", "--root", str(second)]) == 0
    capsys.readouterr()

    assert main(["vault", "configure", "--root", str(first)]) == 0
    output = capsys.readouterr().out
    assert f"Previous active vault: {second.resolve()}" in output
    assert f"Active vault: {first.resolve()}" in output
    assert f"Config file: {tmp_path / 'config.yaml'}" in output

    monkeypatch.setenv("REFINERY_VAULT", str(first))
    assert main(["vault", "configure", "--root", str(second)]) == 0
    output = capsys.readouterr().out
    assert f"Configured vault: {second.resolve()}" in output
    assert f"Active vault: {first.resolve()}" in output
    assert "REFINERY_VAULT" in output


def test_cli_initializes_and_connects_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "refinery"
    project = tmp_path / "pybr"
    project.mkdir()

    assert main(["vault", "init", "--root", str(vault)]) == 0
    initialization = capsys.readouterr().out
    assert f"Active vault: {vault.resolve()}" in initialization
    assert f"Config file: {tmp_path / 'config.yaml'}" in initialization
    assert (
        main(
            [
                "project",
                "setup",
                "--target",
                str(project),
                "--vault",
                str(vault),
                "--project-id",
                "pybr",
                "--project-name",
                "Pybr",
                "--summary",
                "特徴量選択ツール",
                "--tag",
                "ml",
                "--technology",
                "Python",
            ]
        )
        == 0
    )
    assert not (project / ".refinery").exists()
    assert (vault / "projects" / "pybr" / "experiences").is_dir()
    metadata = yaml.safe_load(
        (vault / "projects" / "pybr" / "project.yaml").read_text(encoding="utf-8")
    )
    assert metadata["name"] == "Pybr"
    assert metadata["summary"] == "特徴量選択ツール"
    assert metadata["tags"] == ["ml"]
    assert metadata["technologies"] == ["Python"]
    assert not (project / "AGENTS.md").exists()


def test_cli_reads_and_updates_project_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "refinery"
    project = tmp_path / "product"
    project.mkdir()
    assert main(["vault", "init", "--root", str(vault)]) == 0
    assert (
        main(
            [
                "project",
                "setup",
                "--target",
                str(project),
                "--vault",
                str(vault),
                "--project-id",
                "product",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert main(["project", "metadata", "show", "--target", str(project), "--json"]) == 0
    current = json.loads(capsys.readouterr().out)
    assert current["name"] == "product"
    assert (
        main(
            [
                "project",
                "metadata",
                "update",
                "--target",
                str(project),
                "--name",
                "Product API",
                "--summary",
                "顧客向けAPI",
                "--tag",
                "backend",
                "--technology",
                "Python",
                "--expected-updated-at",
                current["updated_at"],
                "--json",
            ]
        )
        == 0
    )
    updated = json.loads(capsys.readouterr().out)
    assert updated["name"] == "Product API"
    assert updated["summary"] == "顧客向けAPI"
    assert updated["tags"] == ["backend"]
    assert updated["technologies"] == ["Python"]

    assert (
        main(
            [
                "project",
                "metadata",
                "update",
                "--target",
                str(project),
                "--tag",
                "customer-facing",
                "--expected-updated-at",
                updated["updated_at"],
                "--json",
            ]
        )
        == 0
    )
    tag_only = json.loads(capsys.readouterr().out)
    assert tag_only["name"] == "Product API"
    assert tag_only["summary"] == "顧客向けAPI"
    assert tag_only["tags"] == ["customer-facing"]
    assert tag_only["technologies"] == ["Python"]

    assert (
        main(
            [
                "project",
                "metadata",
                "update",
                "--target",
                str(project),
                "--clear-technologies",
                "--expected-updated-at",
                tag_only["updated_at"],
                "--json",
            ]
        )
        == 0
    )
    cleared = json.loads(capsys.readouterr().out)
    assert cleared["tags"] == ["customer-facing"]
    assert cleared["technologies"] == []


def test_cli_upsert_preserves_omitted_fields_and_exact_get_returns_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "refinery"
    project = tmp_path / "product"
    project.mkdir()
    assert main(["vault", "init", "--root", str(vault)]) == 0
    assert (
        main(
            [
                "project",
                "setup",
                "--target",
                str(project),
                "--vault",
                str(vault),
                "--project-id",
                "product",
            ]
        )
        == 0
    )
    capsys.readouterr()

    register_tags(vault, "domain/test")
    for experience_id in ("related", "old"):
        assert (
            main(
                [
                    "experience",
                    "upsert",
                    "--project",
                    str(project),
                    "--experience-id",
                    experience_id,
                    "--title",
                    experience_id,
                    "--purpose",
                    "support relationship validation",
                    "--tag",
                    "domain/test",
                ]
            )
            == 0
        )
    capsys.readouterr()

    assert (
        main(
            [
                "experience",
                "upsert",
                "--target",
                str(project),
                "--experience-id",
                "source",
                "--title",
                "Source",
                "--purpose",
                "Test updates",
                "--status",
                "inconclusive",
                "--tag",
                "domain/test",
                "--evidence",
                "url:https://example.com",
                "--related-experience",
                "related",
                "--supersedes",
                "old",
                "--confidence",
                "high",
                "--body",
                "original body",
            ]
        )
        == 0
    )
    capsys.readouterr()
    experience_path = vault / "projects" / "product" / "experiences" / "source.md"
    current = yaml.safe_load(experience_path.read_text(encoding="utf-8").split("---")[1])
    assert (
        main(
            [
                "experience",
                "upsert",
                "--project",
                str(project),
                "--experience-id",
                "source",
                "--title",
                "Updated source",
                "--purpose",
                "背景\n---\n目的",
                "--expected-updated-at",
                current["updated_at"],
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["experience", "get", "source", "--project", str(project)]) == 0
    experience = json.loads(capsys.readouterr().out)
    assert experience["header"]["status"] == "inconclusive"
    assert experience["header"]["purpose"] == "背景\n---\n目的"
    assert experience["header"]["tags"] == ["domain/test"]
    assert experience["header"]["evidence"][0]["uri"] == "https://example.com"
    assert experience["header"]["related_experiences"] == ["related"]
    assert experience["header"]["supersedes"] == ["old"]
    assert experience["header"]["confidence"] == "high"
    assert experience["body"] == "original body"

    assert (
        main(
            [
                "memory",
                "upsert",
                "--project",
                str(project),
                "--memory-id",
                "rule",
                "--title",
                "Rule",
                "--summary",
                "Original",
                "--source-experience",
                "source",
                "--tag",
                "domain/test",
                "--confidence",
                "high",
            ]
        )
        == 0
    )
    capsys.readouterr()
    memory_path = vault / "projects" / "product" / "memory" / "rule.md"
    current_memory = yaml.safe_load(memory_path.read_text(encoding="utf-8").split("---")[1])
    assert (
        main(
            [
                "memory",
                "upsert",
                "--target",
                str(project),
                "--memory-id",
                "rule",
                "--title",
                "Rule",
                "--summary",
                "Updated",
                "--expected-updated-at",
                current_memory["updated_at"],
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["memory", "get", "rule", "--target", str(project)]) == 0
    memory = json.loads(capsys.readouterr().out)
    assert memory["header"]["source_experiences"] == ["source"]
    assert memory["header"]["tags"] == ["domain/test"]
    assert memory["header"]["confidence"] == "high"

    assert (
        main(
            [
                "memory",
                "archive",
                "rule",
                "--project",
                str(project),
                "--reason",
                "Format retired",
                "--expected-updated-at",
                memory["header"]["updated_at"],
            ]
        )
        == 0
    )
    retired = json.loads(capsys.readouterr().out)
    assert retired["archive_reason"] == "Format retired"
    assert retired["superseded_by"] is None
    query = ["memory", "search", "--project", str(project), "--tag", "domain/test"]
    assert main(query) == 0
    assert capsys.readouterr().out == ""
    assert main([*query, "--include-archived"]) == 0
    line = capsys.readouterr().out
    assert 'id="rule"' in line and 'status="archived"' in line
    assert 'address="domain/test"' in line
    assert main(["memory", "get", "rule", "--project", str(project)]) == 0
    assert json.loads(capsys.readouterr().out)["header"] == retired


def test_cli_setup_can_append_managed_guidance_when_requested(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "refinery"
    project = tmp_path / "pybr"
    project.mkdir()
    agents_path = project / "AGENTS.md"
    agents_path.write_text("# Project Guide\n", encoding="utf-8")

    assert main(["vault", "init", "--root", str(vault)]) == 0
    assert (
        main(
            [
                "project",
                "setup",
                "--target",
                str(project),
                "--vault",
                str(vault),
                "--project-id",
                "pybr",
                "--agents",
            ]
        )
        == 0
    )

    content = agents_path.read_text(encoding="utf-8")
    assert content.startswith("# Project Guide\n")
    assert "knowledge-refinery:agents:start" in content


def test_cli_browses_searches_and_describes_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "refinery"
    project = tmp_path / "product"
    project.mkdir()
    assert main(["vault", "init", "--root", str(vault)]) == 0
    assert (
        main(
            [
                "project",
                "setup",
                "--target",
                str(project),
                "--vault",
                str(vault),
                "--project-id",
                "product",
            ]
        )
        == 0
    )
    register_tags(vault, "domain/test", "issue/performance", "issue/performance/timeout")
    assert (
        main(
            [
                "experience",
                "upsert",
                "--project",
                str(project),
                "--experience-id",
                "search-timeout",
                "--title",
                "検索timeout",
                "--purpose",
                "原因を調べる",
                "--tag",
                "issue/performance/timeout",
                "--tag",
                "domain/test",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert main(["tag", "browse", "--project", str(project), "--parent", "issue"]) == 0
    browsed = json.loads(capsys.readouterr().out)
    assert [item["tag"] for item in browsed["tags"]] == ["issue/performance"]
    assert (
        main(
            [
                "tag",
                "describe",
                "--project",
                str(project),
                "--tag",
                "issue/performance",
                "--description",
                "実行速度と資源効率の問題",
                "--expected-updated-at",
                browsed["taxonomy_updated_at"],
            ]
        )
        == 0
    )
    described = json.loads(capsys.readouterr().out)
    assert described["taxonomy_updated_at"]
    assert (
        main(
            [
                "tag",
                "search",
                "資源効率",
                "--project",
                str(project),
            ]
        )
        == 0
    )
    searched = json.loads(capsys.readouterr().out)
    assert [item["tag"] for item in searched["tags"]] == ["issue/performance"]


def test_cli_can_disable_status_and_reenable_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "refinery"
    project = tmp_path / "pybr"
    project.mkdir()
    assert main(["vault", "init", "--root", str(vault)]) == 0
    assert (
        main(
            [
                "project",
                "setup",
                "--target",
                str(project),
                "--vault",
                str(vault),
                "--project-id",
                "pybr",
                "--link",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert main(["project", "disable", "--target", str(project)]) == 0
    assert not (project / ".refinery").exists()
    assert not (project / "AGENTS.md").exists()
    capsys.readouterr()

    assert main(["project", "status", "--target", str(project), "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["state"] == "disabled"
    assert status["enabled"] is False
    assert status["vault_registered"] is True
    assert status["project_metadata"]["project_id"] == "pybr"
    assert status["project_metadata_valid"] is True
    assert status["project_metadata_error"] is None
    assert status["link_state"] == "absent"
    assert status["managed_guidance"] is False
    assert status["ready_for_tools"] is False

    assert main(["doctor", "--project", str(project), "--json"]) == 0
    disabled_diagnosis = json.loads(capsys.readouterr().out)
    assert disabled_diagnosis["ok"] is True
    assert disabled_diagnosis["project"]["ready_for_tools"] is False
    project_check = next(
        check for check in disabled_diagnosis["runtime"] if check["name"] == "project"
    )
    assert project_check == {
        "name": "project",
        "ok": True,
        "detail": "disabled (healthy opt-out; tools unavailable)",
    }

    assert main(["project", "enable", "--target", str(project)]) == 0
    capsys.readouterr()
    assert not (project / "AGENTS.md").exists()
    assert main(["doctor", "--target", str(project), "--json"]) == 0
    diagnosis = json.loads(capsys.readouterr().out)
    assert diagnosis["ok"] is True
    assert diagnosis["project"]["ready"] is True

    assert main(["project", "disable", "--target", str(project)]) == 0
    capsys.readouterr()
    assert main(["project", "enable", "--target", str(project), "--agents"]) == 0
    capsys.readouterr()
    assert (project / "AGENTS.md").is_file()

    assert (
        main(
            [
                "doctor",
                "--target",
                str(project),
                "--mcp-version",
                "0.1.0",
                "--json",
            ]
        )
        == 1
    )
    drift = json.loads(capsys.readouterr().out)
    assert drift["ok"] is False
    assert drift["runtime"][-1] == {
        "name": "version_match",
        "ok": False,
        "detail": "cli=0.12.1, mcp=0.1.0",
    }


def test_doctor_reports_malformed_vault_documents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "refinery"
    project = tmp_path / "project"
    project.mkdir()
    assert main(["vault", "init", "--root", str(vault)]) == 0
    assert (
        main(
            [
                "project",
                "setup",
                "--target",
                str(project),
                "--vault",
                str(vault),
                "--project-id",
                "project",
            ]
        )
        == 0
    )
    (vault / "projects" / "project" / "experiences" / "broken.md").write_text(
        "not front matter\n", encoding="utf-8"
    )
    capsys.readouterr()

    assert main(["doctor", "--target", str(project), "--json"]) == 1
    diagnosis = json.loads(capsys.readouterr().out)
    documents = next(check for check in diagnosis["runtime"] if check["name"] == "vault_documents")
    assert documents["ok"] is False
    assert documents["detail"] == "checked=2, errors=1"
    assert documents["errors"] == [
        {
            "path": "projects/project/experiences/broken.md",
            "error": "Markdown knowledge file is missing YAML front matter.",
        }
    ]


def test_cli_reports_malformed_project_yaml_without_raising(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "broken"
    project.mkdir()
    (project / ".refinery.yaml").write_text("project_id: [\n", encoding="utf-8")

    assert main(["project", "disable", "--target", str(project)]) == 2
    assert "error: Invalid project config YAML" in capsys.readouterr().err


def test_cli_handoff_create_replace_resume_and_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "vault"
    project = tmp_path / "product"
    project.mkdir()
    assert main(["vault", "init", "--root", str(vault)]) == 0
    assert main(["project", "setup", "--target", str(project), "--vault", str(vault)]) == 0
    capsys.readouterr()
    body = tmp_path / "handoff.md"
    body.write_text(
        "## 作業状態\n\n変更ファイル: src/search.py\n未検証: cacheの影響\n", encoding="utf-8"
    )
    create_args = [
        "--title",
        "検索修正",
        "--goal",
        "検索バグを直す",
        "--done-when",
        "回帰テストが通る",
        "--body-file",
        str(body),
        "--project",
        str(project),
    ]
    assert main(["handoff", "create", "--id", "first", *create_args]) == 0
    first = json.loads(capsys.readouterr().out)
    assert (
        main(
            [
                "handoff",
                "create",
                "--id",
                "second",
                "--supersedes",
                "first",
                "--expected-updated-at",
                first["header"]["updated_at"],
                *create_args,
            ]
        )
        == 0
    )
    second = json.loads(capsys.readouterr().out)
    assert second["header"]["task_id"] == "first"
    assert main(["handoff", "list", "--project", str(project)]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 1 and listed[0]["header"]["handoff_id"] == "second"
    assert "body" not in listed[0]
    assert main(["handoff", "get", "first", "--project", str(project)]) == 0
    old = json.loads(capsys.readouterr().out)
    assert old["body"] == first["body"]
    assert old["header"]["status"] == "archived"
    assert (
        main(
            [
                "handoff",
                "archive",
                "second",
                "--project",
                str(project),
                "--expected-updated-at",
                second["header"]["updated_at"],
            ]
        )
        == 0
    )
    archived = json.loads(capsys.readouterr().out)
    assert (
        main(
            [
                "handoff",
                "delete",
                "second",
                "--project",
                str(project),
                "--expected-updated-at",
                second["header"]["updated_at"],
            ]
        )
        == 2
    )
    assert "stale" in capsys.readouterr().err
    assert (
        main(
            [
                "handoff",
                "delete",
                "second",
                "--project",
                str(project),
                "--expected-updated-at",
                archived["header"]["updated_at"],
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["deleted"] is True
    assert main(["handoff", "get", "second", "--project", str(project)]) == 2
    capsys.readouterr()
    assert main(["project", "disable", "--target", str(project)]) == 0
    capsys.readouterr()
    assert main(["handoff", "list", "--project", str(project)]) == 2
    assert "disabled" in capsys.readouterr().err


def test_cli_handoff_reads_by_project_id_without_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "vault"
    assert main(["vault", "init", "--root", str(vault)]) == 0
    for name in ("first", "second"):
        project = tmp_path / name
        project.mkdir()
        assert main(["project", "setup", "--target", str(project), "--vault", str(vault)]) == 0
        assert (
            main(
                [
                    "handoff",
                    "create",
                    "--project",
                    str(project),
                    "--id",
                    "same",
                    "--title",
                    name,
                    "--goal",
                    "Goal",
                    "--done-when",
                    "Done",
                    "--body",
                    name,
                ]
            )
            == 0
        )
        project.rename(tmp_path / f"unavailable-{name}")
    capsys.readouterr()
    monkeypatch.chdir(tmp_path)
    assert main(["handoff", "list"]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert [row["header"]["project_id"] for row in listing] == ["second", "first"]
    assert main(["handoff", "list", "--project-id", "first"]) == 0
    assert json.loads(capsys.readouterr().out) == [listing[1]]
    assert main(["handoff", "get", "same", "--project-id", "second"]) == 0
    assert json.loads(capsys.readouterr().out)["body"].strip() == "second"
    assert main(["handoff", "get", "same", "--project-id", "unknown"]) == 2
    assert "Unknown refinery project" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        build_parser().parse_args(["handoff", "get", "same"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(
            ["handoff", "list", "--project-id", "first", "--project", str(tmp_path)]
        )


def test_vault_status_is_read_only_and_rejects_an_inactive_vault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "vault"
    other = tmp_path / "other"
    assert main(["vault", "init", "--root", str(other)]) == 0
    assert main(["vault", "init", "--root", str(vault)]) == 0
    capsys.readouterr()
    before = {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()}
    monkeypatch.chdir(vault)
    assert main(["vault", "status", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ready"] is True
    assert result["vault_context"]["vault_path"] == str(vault)
    assert result["vault_context"]["project_id"] is None
    assert {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()} == before
    assert main(["vault", "status", "--target", str(other), "--json"]) == 2
    assert "does not match the active vault" in capsys.readouterr().err


def test_tag_cli_confirms_new_roots_and_rejects_unknown_document_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "vault"
    project = tmp_path / "product"
    project.mkdir()
    assert main(["vault", "init", "--root", str(vault)]) == 0
    assert main(["project", "setup", "--target", str(project), "--vault", str(vault)]) == 0
    capsys.readouterr()
    assert main(["tag", "browse", "--project", str(project)]) == 0
    revision = json.loads(capsys.readouterr().out)["taxonomy_updated_at"]
    command = [
        "tag",
        "describe",
        "--project",
        str(project),
        "--tag",
        "region",
        "--description",
        "地域",
        "--expected-updated-at",
        revision,
    ]
    assert main(command) == 2
    assert "approval" in capsys.readouterr().err
    assert main([*command, "--approve-new-root"]) == 0
    assert json.loads(capsys.readouterr().out)["taxonomy_schema_version"] == 2
    assert (
        main(
            [
                "experience",
                "upsert",
                "--project",
                str(project),
                "--title",
                "Trial",
                "--purpose",
                "Test",
                "--tag",
                "domain/missing",
            ]
        )
        == 2
    )
    assert "Unregistered" in capsys.readouterr().err
