import os

import pytest

from literary_data_platform.config import MissingSettingError, load_env_file, require_env

NAMES = ("DATA_DIR", "HTTP_USER_AGENT")


@pytest.fixture
def clean_env(monkeypatch):
    """Remove the variables from the environment and restore them after the test.

    setenv first, so that monkeypatch also undoes what load_dotenv adds later.
    """
    for name in NAMES:
        monkeypatch.setenv(name, "placeholder")
        monkeypatch.delenv(name)
    return monkeypatch


def test_returns_value_without_surrounding_spaces():
    assert require_env("DATA_DIR", {"DATA_DIR": " data "}) == "data"


@pytest.mark.parametrize("environ", [{}, {"DATA_DIR": ""}, {"DATA_DIR": "   "}])
def test_missing_or_empty_value_is_an_error(environ):
    with pytest.raises(MissingSettingError, match="DATA_DIR"):
        require_env("DATA_DIR", environ)


def test_env_file_is_found_upwards_and_follows_dotenv_syntax(clean_env, tmp_path):
    # The quotes and the trailing comment are what Make used to keep in the values.
    (tmp_path / ".env").write_text("DATA_DIR=\"data dir\"  # a comment\nHTTP_USER_AGENT='ua/1'\n")
    sub = tmp_path / "src"
    sub.mkdir()
    clean_env.chdir(sub)

    loaded = load_env_file()

    assert loaded == tmp_path / ".env"
    assert os.environ["DATA_DIR"] == "data dir"
    assert os.environ["HTTP_USER_AGENT"] == "ua/1"


def test_shell_variables_win_over_env_file(clean_env, tmp_path):
    (tmp_path / ".env").write_text("DATA_DIR=data\n")
    clean_env.chdir(tmp_path)
    clean_env.setenv("DATA_DIR", "/from/shell")

    load_env_file()

    assert os.environ["DATA_DIR"] == "/from/shell"


def test_no_env_file_is_not_an_error(clean_env, tmp_path):
    clean_env.chdir(tmp_path)

    assert load_env_file() is None
    assert "DATA_DIR" not in os.environ
