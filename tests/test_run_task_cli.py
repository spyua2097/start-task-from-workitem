"""tests/test_run_task_cli.py - CLI 入口單元測試"""

import json
from unittest.mock import patch, MagicMock

import pytest

from task_runner.models import TaskResult
from run_task import _parse_args, _load_config, main

_BASE_ARGV = ["run_task.py", "12345", "--repo", "https://github.com/org/repo"]


def _parse_with_argv(argv):
    """以指定 sys.argv 執行 _parse_args。"""
    with patch("sys.argv", argv):
        return _parse_args()


class TestParseArgs:
    """測試 CLI 參數解析。"""

    def test_help_exits_zero(self):
        with patch("sys.argv", ["run_task.py", "--help"]):
            with pytest.raises(SystemExit) as exc_info:
                _parse_args()
            assert exc_info.value.code == 0

    def test_missing_required_repo_exits(self):
        with patch("sys.argv", ["run_task.py", "12345"]):
            with pytest.raises(SystemExit) as exc_info:
                _parse_args()
            assert exc_info.value.code != 0

    def test_valid_args_parsed(self):
        args = _parse_with_argv([
            *_BASE_ARGV, "--skip-docker", "--dry-run", "--prompt", "自訂提示",
        ])
        assert args.work_item_id == 12345
        assert args.repo == "https://github.com/org/repo"
        assert args.skip_docker is True
        assert args.dry_run is True
        assert args.prompt == "自訂提示"

    def test_default_values(self):
        args = _parse_with_argv(_BASE_ARGV)
        assert args.output_dir == "."
        assert args.org == ""
        assert args.project == ""
        assert args.prompt is None
        assert args.all_attachments is False
        assert args.no_download is False
        assert args.branch is None
        assert args.skip_docker is False
        assert args.dry_run is False


class TestLoadConfig:
    """測試 _load_config 的環境變數檢查。"""

    def _load_with_env(self, env):
        """以指定環境變數（禁用 dotenv）執行 _load_config。"""
        args = _parse_with_argv(_BASE_ARGV)
        with patch("run_task.load_dotenv", None), \
             patch.dict("os.environ", env, clear=True):
            return _load_config(args)

    def test_missing_pat_exits(self):
        with pytest.raises(SystemExit) as exc_info:
            self._load_with_env({"AZURE_DEVOPS_ORG": "org", "AZURE_DEVOPS_PROJECT": "proj"})
        assert exc_info.value.code == 1

    def test_missing_org_exits(self):
        with pytest.raises(SystemExit) as exc_info:
            self._load_with_env({"AZURE_DEVOPS_PAT": "fake-pat", "AZURE_DEVOPS_PROJECT": "proj"})
        assert exc_info.value.code == 1

    def test_missing_project_exits(self):
        with pytest.raises(SystemExit) as exc_info:
            self._load_with_env({"AZURE_DEVOPS_PAT": "fake-pat", "AZURE_DEVOPS_ORG": "org"})
        assert exc_info.value.code == 1

    def test_valid_config_created(self):
        config = self._load_with_env({
            "AZURE_DEVOPS_PAT": "fake-pat",
            "AZURE_DEVOPS_ORG": "org",
            "AZURE_DEVOPS_PROJECT": "proj",
        })
        assert config.pat == "fake-pat"
        assert config.org == "org"
        assert config.project == "proj"


class TestMainJsonOutput:
    """測試 main() 的 JSON stdout 輸出。"""

    def _run_main(self, task_result, capsys):
        """mock run_task 並執行 main()，回傳 (exit_code, parsed_json)。"""
        with patch("run_task.run_task", return_value=task_result), \
             patch("run_task._load_config", return_value=MagicMock()), \
             patch("sys.argv", ["run_task.py", "42", "-r", "https://github.com/org/repo"]):
            with pytest.raises(SystemExit) as exc_info:
                main()
        data = json.loads(capsys.readouterr().out)
        return exc_info.value.code, data

    def test_success_outputs_json(self, capsys):
        code, data = self._run_main(
            TaskResult(status="success", work_item_id=42, phases_completed=["dry_run"]),
            capsys,
        )
        assert code == 0
        assert data["status"] == "success"
        assert data["workItemId"] == 42

    def test_error_exits_nonzero(self, capsys):
        code, data = self._run_main(
            TaskResult(status="error", work_item_id=42, errors=["something broke"]),
            capsys,
        )
        assert code == 1
        assert data["status"] == "error"
        assert "something broke" in data["errors"]
