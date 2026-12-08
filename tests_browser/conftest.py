"""pytest hooks for the browser tests (version 2.10.0): expose each phase's report to fixtures."""
import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    rep = (yield).get_result()
    setattr(item, "rep_" + rep.when, rep)
