"""tests/test_docker_manager.py - Docker 操作單元測試"""

import subprocess
from unittest.mock import patch, MagicMock

import pytest

from task_runner.docker_manager import (
    extract_pr_url,
    check_docker_available,
    _get_compose_cmd,
    ensure_skills_repo,
    ensure_docker_image,
    restart_container,
    run_claude_in_container,
)


# ---------------------------------------------------------------------------
# extract_pr_url — 純函數，不需 mock
# ---------------------------------------------------------------------------
class TestExtractPrUrl:
    def test_standard_url(self):
        output = "Created PR https://github.com/org/repo/pull/123 successfully"
        assert extract_pr_url(output) == "https://github.com/org/repo/pull/123"

    def test_url_at_end_of_line(self):
        output = "PR: https://github.com/myorg/my-repo/pull/456"
        assert extract_pr_url(output) == "https://github.com/myorg/my-repo/pull/456"

    def test_multiple_urls_returns_first(self):
        output = (
            "First: https://github.com/org/repo/pull/1\n"
            "Second: https://github.com/org/repo/pull/2\n"
        )
        assert extract_pr_url(output) == "https://github.com/org/repo/pull/1"

    def test_no_url_returns_none(self):
        assert extract_pr_url("No PR created") is None

    def test_empty_string(self):
        assert extract_pr_url("") is None

    def test_url_with_org_containing_hyphens(self):
        output = "https://github.com/my-org/my-repo-name/pull/789"
        assert extract_pr_url(output) == "https://github.com/my-org/my-repo-name/pull/789"


# ---------------------------------------------------------------------------
# check_docker_available
# ---------------------------------------------------------------------------
class TestCheckDockerAvailable:
    @patch("task_runner.docker_manager.subprocess.run")
    def test_success(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        check_docker_available()  # 不應拋錯
        mock_run.assert_called_once()

    @patch("task_runner.docker_manager.subprocess.run")
    def test_daemon_not_running(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1)
        with pytest.raises(RuntimeError, match="Docker daemon 未啟動"):
            check_docker_available()

    @patch("task_runner.docker_manager.subprocess.run", side_effect=FileNotFoundError)
    def test_docker_not_installed(self, mock_run):
        with pytest.raises(RuntimeError, match="找不到 docker 指令"):
            check_docker_available()

    @patch("task_runner.docker_manager.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="docker info", timeout=15))
    def test_timeout(self, mock_run):
        with pytest.raises(RuntimeError, match="回應逾時"):
            check_docker_available()


# ---------------------------------------------------------------------------
# _get_compose_cmd
# ---------------------------------------------------------------------------
class TestGetComposeCmd:
    @patch("task_runner.docker_manager.subprocess.run")
    def test_v2_preferred(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        assert _get_compose_cmd() == ["docker", "compose"]

    @patch("task_runner.docker_manager.subprocess.run")
    def test_fallback_to_v1(self, mock_run):
        def side_effect(cmd, **kwargs):
            if cmd == ["docker", "compose", "version"]:
                return MagicMock(returncode=1)
            if cmd == ["docker-compose", "version"]:
                return MagicMock(returncode=0)
            return MagicMock(returncode=1)

        mock_run.side_effect = side_effect
        assert _get_compose_cmd() == ["docker-compose"]

    @patch("task_runner.docker_manager.subprocess.run")
    def test_neither_available_raises(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1)
        with pytest.raises(RuntimeError, match="找不到 docker compose"):
            _get_compose_cmd()


# ---------------------------------------------------------------------------
# ensure_skills_repo
# ---------------------------------------------------------------------------
class TestEnsureSkillsRepo:
    @patch("task_runner.docker_manager.subprocess.run")
    def test_clone_when_not_exists(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(returncode=0)
        result = ensure_skills_repo(tmp_path)
        assert result == tmp_path / "skills-repo"
        # 應呼叫 git clone
        call_args = mock_run.call_args[0][0]
        assert "clone" in call_args

    @patch("task_runner.docker_manager.subprocess.run")
    def test_pull_when_exists(self, mock_run, tmp_path):
        skills_dir = tmp_path / "skills-repo"
        skills_dir.mkdir()
        mock_run.return_value = MagicMock(returncode=0)
        result = ensure_skills_repo(tmp_path)
        assert result == skills_dir
        call_args = mock_run.call_args[0][0]
        assert "pull" in call_args

    @patch("task_runner.docker_manager.subprocess.run")
    def test_pull_failure_warns_but_continues(self, mock_run, tmp_path):
        skills_dir = tmp_path / "skills-repo"
        skills_dir.mkdir()
        mock_run.return_value = MagicMock(returncode=1, stderr="merge conflict")
        # 不應拋錯（只是警告）
        result = ensure_skills_repo(tmp_path)
        assert result == skills_dir

    @patch("task_runner.docker_manager.subprocess.run")
    def test_clone_failure_raises(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(returncode=1, stderr="auth failed")
        with pytest.raises(RuntimeError, match="Clone skills repo 失敗"):
            ensure_skills_repo(tmp_path)


# ---------------------------------------------------------------------------
# ensure_docker_image
# ---------------------------------------------------------------------------
class TestEnsureDockerImage:
    @patch("task_runner.docker_manager.subprocess.run")
    def test_image_exists_skips_build(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(returncode=0, stdout="abc123\n")
        ensure_docker_image(tmp_path)
        # 只呼叫 docker images，不呼叫 compose build
        assert mock_run.call_count == 1

    @patch("task_runner.docker_manager._get_compose_cmd", return_value=["docker", "compose"])
    @patch("task_runner.docker_manager.subprocess.run")
    def test_image_not_exists_triggers_build(self, mock_run, mock_compose, tmp_path):
        def side_effect(cmd, **kwargs):
            if "images" in cmd:
                return MagicMock(returncode=0, stdout="")  # 沒有 image
            return MagicMock(returncode=0)  # build 成功

        mock_run.side_effect = side_effect
        ensure_docker_image(tmp_path)
        assert mock_run.call_count == 2  # images check + build

    @patch("task_runner.docker_manager._get_compose_cmd", return_value=["docker", "compose"])
    @patch("task_runner.docker_manager.subprocess.run")
    def test_build_failure_raises(self, mock_run, mock_compose, tmp_path):
        def side_effect(cmd, **kwargs):
            if "images" in cmd:
                return MagicMock(returncode=0, stdout="")
            return MagicMock(returncode=1, stderr="build error")

        mock_run.side_effect = side_effect
        with pytest.raises(RuntimeError, match="Docker image build 失敗"):
            ensure_docker_image(tmp_path)


# ---------------------------------------------------------------------------
# restart_container
# ---------------------------------------------------------------------------
class TestRestartContainer:
    def _make_paths(self, tmp_path):
        """建立測試用的 specs/repo/logs/skills 路徑。"""
        return tmp_path / "specs", tmp_path / "repo", tmp_path / "logs", tmp_path / "skills"

    @patch("task_runner.docker_manager._get_compose_cmd", return_value=["docker", "compose"])
    @patch("task_runner.docker_manager.subprocess.run")
    def test_calls_down_then_up(self, mock_run, mock_compose, tmp_path):
        mock_run.return_value = MagicMock(returncode=0)
        specs, repo, logs, skills = self._make_paths(tmp_path)

        restart_container(tmp_path, specs, repo, logs, skills, work_item_id=42)

        assert mock_run.call_count == 2
        first_call_cmd = mock_run.call_args_list[0][0][0]
        assert "down" in first_call_cmd
        second_call_cmd = mock_run.call_args_list[1][0][0]
        assert "up" in second_call_cmd
        assert "-d" in second_call_cmd

    @patch("task_runner.docker_manager._get_compose_cmd", return_value=["docker", "compose"])
    @patch("task_runner.docker_manager.subprocess.run")
    def test_env_vars_passed(self, mock_run, mock_compose, tmp_path):
        mock_run.return_value = MagicMock(returncode=0)
        specs, repo, logs, skills = self._make_paths(tmp_path)

        restart_container(tmp_path, specs, repo, logs, skills, work_item_id=42)

        env = mock_run.call_args_list[1][1]["env"]
        assert env["SPECS_PATH"] == str(specs)
        assert env["REPO_PATH"] == str(repo)
        assert env["LOGS_PATH"] == str(logs)
        assert env["SKILLS_PATH"] == str(skills)
        assert env["WORK_ITEM_ID"] == "42"

    @patch("task_runner.docker_manager._get_compose_cmd", return_value=["docker", "compose"])
    @patch("task_runner.docker_manager.subprocess.run")
    def test_creates_logs_dir(self, mock_run, mock_compose, tmp_path):
        mock_run.return_value = MagicMock(returncode=0)
        logs = tmp_path / "new_logs_dir"
        assert not logs.exists()

        restart_container(tmp_path, tmp_path / "s", tmp_path / "r", logs, tmp_path / "sk", 1)
        assert logs.exists()

    @patch("task_runner.docker_manager._get_compose_cmd", return_value=["docker", "compose"])
    @patch("task_runner.docker_manager.subprocess.run")
    def test_up_failure_raises(self, mock_run, mock_compose, tmp_path):
        def side_effect(cmd, **kwargs):
            if "up" in cmd:
                return MagicMock(returncode=1, stderr="port conflict")
            return MagicMock(returncode=0)

        mock_run.side_effect = side_effect
        specs, repo, logs, skills = self._make_paths(tmp_path)
        with pytest.raises(RuntimeError, match="Docker container 啟動失敗"):
            restart_container(tmp_path, specs, repo, logs, skills, 1)


# ---------------------------------------------------------------------------
# run_claude_in_container
# ---------------------------------------------------------------------------
class TestRunClaudeInContainer:
    @patch("task_runner.docker_manager.subprocess.run")
    def test_success_returns_stdout(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="PR created successfully")
        result = run_claude_in_container("test prompt")
        assert result == "PR created successfully"

    @patch("task_runner.docker_manager.subprocess.run")
    def test_failure_raises_runtime_error(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stderr="error msg", stdout="")
        with pytest.raises(RuntimeError, match="Claude Code 執行失敗"):
            run_claude_in_container("test prompt")

    @patch("task_runner.docker_manager.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="docker exec", timeout=1800))
    def test_timeout_raises(self, mock_run):
        with pytest.raises(RuntimeError, match="執行逾時"):
            run_claude_in_container("test prompt", timeout=1800)
