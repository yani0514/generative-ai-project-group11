"""Choose which calibration recording to gate without calling a model."""

import json

import pytest

import judge
from loader import repo_root, traces_path


def pytest_addoption(parser):
    parser.addoption("--judge-panel", choices=("auto", "course", "live"), default="auto",
                     help="auto selects the local live panel when present")
    parser.addoption("--judge-threshold", type=float, default=judge.THRESHOLD)


def pytest_configure(config):
    config.addinivalue_line("markers", "judged: checks recorded judge scores against human labels")


@pytest.fixture(scope="session")
def panel(pytestconfig):
    choice = pytestconfig.getoption("--judge-panel")
    live = repo_root() / "artifacts/week10/live_judgments.json"
    if choice == "live" or (choice == "auto" and live.exists()):
        if not live.is_file():
            pytest.fail(f"No live panel at {live}")
        data = json.loads(live.read_bytes())
        return judge.read_live(data)
    course = judge.load_recorded()
    if not course:
        pytest.skip("No course judgments have been recorded")
    return course


@pytest.fixture(scope="session")
def threshold(pytestconfig):
    return pytestconfig.getoption("--judge-threshold")


def pytest_terminal_summary(terminalreporter):
    path, reference = traces_path()
    choice = terminalreporter.config.getoption("--judge-panel")
    if choice == "auto":
        choice = "live" if (repo_root() / "artifacts/week10/live_judgments.json").exists() else "course"
    terminalreporter.write_line(f"Trace source: {'course reference' if reference else 'project'} ({path.name})")
    terminalreporter.write_line(f"Selected judge recording: {choice}")
