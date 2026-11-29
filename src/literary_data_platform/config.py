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


class MissingSettingError(Exception):
    """A required environment variable is not set."""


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
