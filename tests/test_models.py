"""tests/test_models.py - TaskResult 單元測試"""

from task_runner.models import TaskResult


class TestTaskResultDefaults:
    """測試 TaskResult 預設值。"""

    def _make_default(self):
        return TaskResult(status="success", work_item_id=1)

    def test_default_lists_are_empty(self):
        r = self._make_default()
        assert r.phases_completed == []
        assert r.errors == []
        assert r.warnings == []

    def test_default_strings_are_empty(self):
        r = self._make_default()
        assert r.work_item_title == ""
        assert r.branch_name == ""
        assert r.pr_url == ""
        assert r.specs_path == ""
        assert r.repo_path == ""
        assert r.logs_path == ""

    def test_default_duration_is_zero(self):
        r = self._make_default()
        assert r.duration_seconds == 0.0

    def test_lists_are_independent_between_instances(self):
        r1 = TaskResult(status="success", work_item_id=1)
        r2 = TaskResult(status="success", work_item_id=2)
        r1.phases_completed.append("test")
        assert r2.phases_completed == []


class TestTaskResultToDict:
    """測試 TaskResult.to_dict() 輸出。"""

    def test_keys_are_camel_case(self):
        r = TaskResult(status="success", work_item_id=1)
        d = r.to_dict()
        expected_keys = {
            "status", "workItemId", "workItemTitle", "branchName",
            "prUrl", "specsPath", "repoPath", "logsPath",
            "phasesCompleted", "errors", "warnings", "durationSeconds",
        }
        assert set(d.keys()) == expected_keys

    def test_values_match_fields(self):
        r = TaskResult(
            status="success",
            work_item_id=42,
            work_item_title="測試標題",
            branch_name="feature/42-test",
            pr_url="https://github.com/org/repo/pull/1",
            specs_path="/tmp/specs",
            repo_path="/tmp/repo",
            logs_path="/tmp/logs",
            phases_completed=["preflight", "clone_repo"],
            errors=[],
            warnings=["warn1"],
            duration_seconds=12.5,
        )
        d = r.to_dict()
        assert d["status"] == "success"
        assert d["workItemId"] == 42
        assert d["workItemTitle"] == "測試標題"
        assert d["branchName"] == "feature/42-test"
        assert d["prUrl"] == "https://github.com/org/repo/pull/1"
        assert d["specsPath"] == "/tmp/specs"
        assert d["repoPath"] == "/tmp/repo"
        assert d["logsPath"] == "/tmp/logs"
        assert d["phasesCompleted"] == ["preflight", "clone_repo"]
        assert d["errors"] == []
        assert d["warnings"] == ["warn1"]
        assert d["durationSeconds"] == 12.5

    def test_error_status(self):
        r = TaskResult(
            status="error",
            work_item_id=99,
            errors=["something failed"],
        )
        d = r.to_dict()
        assert d["status"] == "error"
        assert d["errors"] == ["something failed"]
