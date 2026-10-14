import pytest

from contract_tests.conftest import refuse_non_contract_database

BASE = "postgresql://u:p@localhost:5432/"


@pytest.mark.parametrize(
    "url",
    [
        BASE + "sanadi_contract",
        BASE + "sanadi_contract?sslmode=disable",
        "postgresql+psycopg://u:p@localhost:5432/sanadi_contract",
    ],
)
def test_guard_allows_contract_databases(url):
    refuse_non_contract_database(url)


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        BASE + "sanadi",
        BASE + "sanadi?x=_contract",
        BASE + "sanadi_contract/",
        BASE + "sanadi_contract?dbname=sanadi",
        BASE,
    ],
)
def test_guard_refuses_everything_else(url):
    with pytest.raises(RuntimeError):
        refuse_non_contract_database(url)


@pytest.mark.parametrize("ci", ["true", "0", "false", "1"])
def test_ci_variable_never_unlocks_a_dev_database(monkeypatch, ci):
    monkeypatch.setenv("CI", ci)
    with pytest.raises(RuntimeError, match="'sanadi'"):
        refuse_non_contract_database(BASE + "sanadi")
