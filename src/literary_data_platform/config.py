"""Settings read from environment variables.

Values are never hard-coded: they come from the environment. Command line entry
points first call ``load_env_file``, which adds the variables of ``.env`` (see
``.env.example``) to the environment. A missing variable is an error with a clear
message, not a silent default, so a misconfigured run stops before doing any work.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from dotenv import find_dotenv, load_dotenv
from psycopg.conninfo import make_conninfo


def load_env_file() -> Path | None:
    """Add the variables of the nearest ``.env`` to the process environment.

    The file is searched from the current directory upwards, so it is found when a
    command runs from the repository or one of its folders. Values follow the dotenv
    format: quotes around a value are removed and ``#`` starts a comment.

    Variables already set in the environment win over ``.env`` (``override=False``):
    ``DATA_DIR=/tmp/x make ...`` uses ``/tmp/x``. Returns the file loaded, or None if
    there is no ``.env``, which is normal in CI and in containers.
    """
    path = find_dotenv(usecwd=True)
    if not path:
        return None
    load_dotenv(path, override=False)
    return Path(path)


class SettingError(Exception):
    """A setting is missing or has an invalid value."""


class MissingSettingError(SettingError):
    """A required environment variable is not set."""


class InvalidSettingError(SettingError):
    """An environment variable is set to a value that cannot be used."""


def require_env(name: str, environ: Mapping[str, str] | None = None) -> str:
    """Value of the environment variable ``name``; error if it is missing or empty.

    Args:
        name: name of the variable.
        environ: where to read it from; ``os.environ`` if not given. Tests pass a dict.
    """
    environ = os.environ if environ is None else environ
    value = environ.get(name, "").strip()
    if not value:
        raise MissingSettingError(f"{name} is not set: copy .env.example to .env and fill it in")
    return value


def require_path(name: str, environ: Mapping[str, str] | None = None) -> Path:
    """Value of the environment variable ``name`` as an absolute path.

    A leading ``~`` is expanded to the home folder. A relative path is an error
    (decision D14): it would be resolved against the folder the process starts from,
    so a command started elsewhere, or an Airflow worker, would silently write to
    another place.
    """
    path = Path(require_env(name, environ)).expanduser()
    if not path.is_absolute():
        raise InvalidSettingError(
            f"{name} must be an absolute path (or start with ~), got {str(path)!r}"
        )
    return path


# Settings of the PostgreSQL connection, read from the environment (.env.example).
POSTGRES_SETTINGS = {
    "host": "POSTGRES_HOST",
    "port": "POSTGRES_PORT",
    "user": "POSTGRES_USER",
    "password": "POSTGRES_PASSWORD",
    "dbname": "POSTGRES_DB",
}


def postgres_conninfo(environ: Mapping[str, str] | None = None) -> str:
    """Connection string for PostgreSQL, built from the ``POSTGRES_*`` variables.

    Every variable is required: a missing one is an error here, not a connection to
    a default database. ``make_conninfo`` quotes the values, so a password with
    spaces or quotes cannot break the string.
    """
    return make_conninfo(
        **{key: require_env(name, environ) for key, name in POSTGRES_SETTINGS.items()}
    )
