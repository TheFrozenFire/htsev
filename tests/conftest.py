from __future__ import annotations

from pathlib import Path

import pytest

from htsev.bundle import default_suite_dir, load_suite


@pytest.fixture(scope="session")
def suite_dir() -> Path:
    return default_suite_dir()


@pytest.fixture(scope="session")
def seed_bundles():
    return load_suite()


@pytest.fixture(autouse=True)
def enable_simulate_for_existing_flows(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HTSEV_ENABLE_SIMULATE", "1")
