"""tests/test_run_task_core.py - 7 階段 Pipeline 單元測試"""

from pathlib import Path
from unittest.mock import patch, MagicMock

from task_runner.models import Config, WorkItem, ParentInfo
from task_runner.run_task_core import run_task


def _make_config(tmp_path: Path) -> Config:
    """建立測試用 Config。"""
    return Config(
        pat="fake-pat",
        org="fake-org",
        project="fake-project",
        output_dir=tmp_path,
    )


def _make_work_item(wid: int = 100, title: str = "測試任務") -> WorkItem:
    """建立測試用 WorkItem。"""
    return WorkItem(
        id=wid,
        title=title,
        type="Task",
        state="Active",
        description="描述",
        acceptance_criteria="AC",
        assigned_to="tester",
        iteration="Sprint 1",
        url="https://dev.azure.com/org/proj/_workitems/edit/100",
    )


# 所有要 mock 的路徑
_PATCHES = {
    "docker_check": "task_runner.run_task_core.docker_manager.check_docker_available",
    "docker_skills": "task_runner.run_task_core.docker_manager.ensure_skills_repo",
    "docker_image": "task_runner.run_task_core.docker_manager.ensure_docker_image",
    "docker_restart": "task_runner.run_task_core.docker_manager.restart_container",
    "docker_run": "task_runner.run_task_core.docker_manager.run_claude_in_container",
    "docker_pr": "task_runner.run_task_core.docker_manager.extract_pr_url",
    "ado_client": "task_runner.run_task_core.AzureDevOpsClient",
    "clone_repo": "task_runner.run_task_core.clone_repo",
    "create_branch": "task_runner.run_task_core.create_feature_branch",
    "gen_spec": "task_runner.run_task_core.generate_work_item_info",
    "slugify": "task_runner.run_task_core.slugify",
}


def _mock_ado_client(mock_ado_cls, work_item, parent=None):
    """設定 mock ADO client 的共用行為。"""
    mock_ado = MagicMock()
    mock_ado.get_work_item.return_value = work_item
    mock_ado.get_parent.return_value = parent
    mock_ado.list_attachments.return_value = []
    mock_ado_cls.return_value = mock_ado
    return mock_ado


class TestDryRun:
    def test_dry_run_returns_immediately(self, tmp_path):
        config = _make_config(tmp_path)
        result = run_task(
            work_item_id=100,
            repo_url="https://github.com/org/repo",
            config=config,
            dry_run=True,
        )
        assert result.status == "success"
        assert result.phases_completed == ["dry_run"]
        assert result.duration_seconds >= 0


class TestSkipDocker:
    @patch(_PATCHES["slugify"], return_value="test-slug")
    @patch(_PATCHES["create_branch"], return_value=True)
    @patch(_PATCHES["clone_repo"], return_value=True)
    @patch(_PATCHES["gen_spec"])
    @patch(_PATCHES["ado_client"])
    def test_skip_docker_completes_5_phases(
        self, mock_ado_cls, mock_gen, mock_clone, mock_branch, mock_slug, tmp_path
    ):
        _mock_ado_client(mock_ado_cls, _make_work_item())

        result = run_task(
            work_item_id=100,
            repo_url="https://github.com/org/repo",
            config=_make_config(tmp_path),
            skip_docker=True,
        )

        assert result.status == "success"
        assert result.phases_completed == [
            "preflight", "skills_repo", "fetch_work_item",
            "generate_specs", "clone_repo",
        ]
        assert result.work_item_title == "測試任務"


class TestFullPipeline:
    @patch(_PATCHES["docker_pr"], return_value="https://github.com/org/repo/pull/42")
    @patch(_PATCHES["docker_run"], return_value="PR created https://github.com/org/repo/pull/42")
    @patch(_PATCHES["docker_restart"])
    @patch(_PATCHES["docker_image"])
    @patch(_PATCHES["docker_skills"], return_value=Path("/fake/skills"))
    @patch(_PATCHES["docker_check"])
    @patch(_PATCHES["slugify"], return_value="test-slug")
    @patch(_PATCHES["create_branch"], return_value=True)
    @patch(_PATCHES["clone_repo"], return_value=True)
    @patch(_PATCHES["gen_spec"])
    @patch(_PATCHES["ado_client"])
    def test_full_success(
        self, mock_ado_cls, mock_gen, mock_clone, mock_branch, mock_slug,
        mock_docker_check, mock_skills, mock_image, mock_restart,
        mock_run, mock_pr, tmp_path,
    ):
        _mock_ado_client(mock_ado_cls, _make_work_item(), ParentInfo(id=50, title="Parent"))

        result = run_task(
            work_item_id=100,
            repo_url="https://github.com/org/repo",
            config=_make_config(tmp_path),
        )

        assert result.status == "success"
        assert len(result.phases_completed) == 7
        assert result.phases_completed == [
            "preflight", "skills_repo", "fetch_work_item",
            "generate_specs", "clone_repo", "docker_start", "claude_exec",
        ]
        assert result.pr_url == "https://github.com/org/repo/pull/42"
        assert result.work_item_title == "測試任務"
        assert result.duration_seconds >= 0


class TestPhase3Failure:
    """Phase 3 失敗：取不到 Work Item。"""

    @patch(_PATCHES["docker_skills"], return_value=Path("/fake/skills"))
    @patch(_PATCHES["docker_check"])
    @patch(_PATCHES["ado_client"])
    def test_ado_failure_stops_at_phase3(
        self, mock_ado_cls, mock_docker_check, mock_skills, tmp_path,
    ):
        mock_ado = MagicMock()
        mock_ado.get_work_item.side_effect = Exception("404 Not Found")
        mock_ado_cls.return_value = mock_ado

        result = run_task(
            work_item_id=999,
            repo_url="https://github.com/org/repo",
            config=_make_config(tmp_path),
        )

        assert result.status == "error"
        assert result.phases_completed == ["preflight", "skills_repo"]
        assert any("Work Item" in e for e in result.errors)


class TestPhase5Failure:
    """Phase 5 失敗：clone 失敗。"""

    @patch(_PATCHES["docker_skills"], return_value=Path("/fake/skills"))
    @patch(_PATCHES["docker_check"])
    @patch(_PATCHES["clone_repo"], return_value=False)
    @patch(_PATCHES["gen_spec"])
    @patch(_PATCHES["ado_client"])
    def test_clone_failure_stops_at_phase5(
        self, mock_ado_cls, mock_gen, mock_clone,
        mock_docker_check, mock_skills, tmp_path,
    ):
        _mock_ado_client(mock_ado_cls, _make_work_item())

        result = run_task(
            work_item_id=100,
            repo_url="https://github.com/org/repo",
            config=_make_config(tmp_path),
        )

        assert result.status == "error"
        assert result.phases_completed == [
            "preflight", "skills_repo", "fetch_work_item", "generate_specs",
        ]
        assert any("Clone repo" in e for e in result.errors)


class TestPhase7NoPrUrl:
    """Phase 7 完成但沒有 PR URL → 成功但有 warning。"""

    @patch(_PATCHES["docker_pr"], return_value=None)
    @patch(_PATCHES["docker_run"], return_value="done but no PR")
    @patch(_PATCHES["docker_restart"])
    @patch(_PATCHES["docker_image"])
    @patch(_PATCHES["docker_skills"], return_value=Path("/fake/skills"))
    @patch(_PATCHES["docker_check"])
    @patch(_PATCHES["slugify"], return_value="test-slug")
    @patch(_PATCHES["create_branch"], return_value=True)
    @patch(_PATCHES["clone_repo"], return_value=True)
    @patch(_PATCHES["gen_spec"])
    @patch(_PATCHES["ado_client"])
    def test_no_pr_url_warns(
        self, mock_ado_cls, mock_gen, mock_clone, mock_branch, mock_slug,
        mock_docker_check, mock_skills, mock_image, mock_restart,
        mock_run, mock_pr, tmp_path,
    ):
        _mock_ado_client(mock_ado_cls, _make_work_item())

        result = run_task(
            work_item_id=100,
            repo_url="https://github.com/org/repo",
            config=_make_config(tmp_path),
        )

        assert result.status == "success"
        assert "claude_exec" in result.phases_completed
        assert any("PR URL" in w for w in result.warnings)
        assert result.pr_url == ""
