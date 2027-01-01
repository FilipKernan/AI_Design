"""CI minutes are limited, so a push to a pull request's branch must not run the tests twice."""
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).parent.parent / ".github" / "workflows" / "test.yml"


def test_tests_run_on_pull_requests_and_on_pushes_to_main_only():
    triggers = yaml.safe_load(WORKFLOW.read_text())[True]  # YAML reads the key `on` as true
    assert triggers == {"push": {"branches": ["main"]}, "pull_request": None}
