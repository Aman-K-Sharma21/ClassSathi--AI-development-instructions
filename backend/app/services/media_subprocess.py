"""Restricted subprocess runner for media inspection and processing tools.

The child process receives only an explicit allowlist of harmless operating
system variables. Application configuration, database credentials, signing
keys, and provider API keys are never inherited from ``os.environ``.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
import os
from pathlib import Path
import subprocess
import tempfile

MEDIA_SUBPROCESS_ENV_ALLOWLIST: frozenset[str] = frozenset(
    {
        # Executable and library lookup paths.
        "PATH",
        "PATHEXT",
        # Temporary directories used by ffmpeg/ffprobe.
        "TMPDIR",
        "TMP",
        "TEMP",
        # Required Windows runtime variables.
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        # Locale/timezone settings used for safe text handling.
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TZ",
    }
)
MAX_MEDIA_SUBPROCESS_STDOUT_BYTES = 1_000_000
MAX_MEDIA_SUBPROCESS_STDERR_BYTES = 64_000
DEFAULT_MEDIA_PROBE_TIMEOUT_SECONDS = 15.0
DEFAULT_MEDIA_CHUNK_TIMEOUT_SECONDS = 120.0


class MediaSubprocessError(Exception):
    """A media tool could not be executed safely."""


class MediaSubprocessTimeout(MediaSubprocessError):
    """A media tool exceeded its bounded execution time."""


@dataclass(frozen=True)
class MediaSubprocessResult:
    returncode: int
    stdout: str
    stderr: str
    stdout_truncated: bool = False
    stderr_truncated: bool = False


def build_media_subprocess_env(
    source: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return a minimal environment for ffprobe or ffmpeg.

    Matching is case-insensitive so Windows variables such as ``SystemRoot``
    work consistently. Values are copied; the source/parent environment is
    never modified. No variable outside the explicit allowlist can pass.
    """

    source_env = os.environ if source is None else source
    restricted: dict[str, str] = {}
    for key, value in source_env.items():
        if not isinstance(key, str) or not isinstance(value, str) or not value:
            continue
        normalized_key = key.upper()
        if (
            normalized_key in MEDIA_SUBPROCESS_ENV_ALLOWLIST
            and normalized_key not in restricted
        ):
            restricted[normalized_key] = value
    return restricted


def _read_bounded(file_object, limit: int) -> tuple[str, bool]:
    file_object.seek(0)
    data = file_object.read(limit + 1)
    truncated = len(data) > limit
    return data[:limit].decode("utf-8", errors="replace"), truncated


def run_media_subprocess(
    command: Sequence[str],
    *,
    timeout_seconds: float = DEFAULT_MEDIA_PROBE_TIMEOUT_SECONDS,
) -> MediaSubprocessResult:
    """Run an ffprobe/ffmpeg command with restricted env, shell=False, timeout.

    Output is captured into temporary files and read with fixed byte limits.
    Errors contain no command output, environment values, or secrets.
    """

    if isinstance(command, (str, bytes)) or not command:
        raise MediaSubprocessError("media command must be a non-empty argument list")
    arguments = list(command)
    if any(not isinstance(argument, str) or not argument for argument in arguments):
        raise MediaSubprocessError("media command arguments must be non-empty strings")
    if any("\x00" in argument for argument in arguments):
        raise MediaSubprocessError("media command arguments must not contain null bytes")
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise MediaSubprocessError("media timeout must be a positive finite number")

    try:
        with tempfile.TemporaryFile() as stdout_file, tempfile.TemporaryFile() as stderr_file:
            try:
                completed = subprocess.run(
                    arguments,
                    stdout=stdout_file,
                    stderr=stderr_file,
                    check=False,
                    timeout=timeout_seconds,
                    shell=False,
                    env=build_media_subprocess_env(),
                )
            except subprocess.TimeoutExpired:
                raise MediaSubprocessTimeout from None
            except (OSError, ValueError, subprocess.SubprocessError):
                raise MediaSubprocessError from None
            stdout, stdout_truncated = _read_bounded(
                stdout_file,
                MAX_MEDIA_SUBPROCESS_STDOUT_BYTES,
            )
            stderr, stderr_truncated = _read_bounded(
                stderr_file,
                MAX_MEDIA_SUBPROCESS_STDERR_BYTES,
            )
    except MediaSubprocessError:
        raise
    except OSError:
        raise MediaSubprocessError from None

    return MediaSubprocessResult(
        returncode=completed.returncode,
        stdout=stdout,
        stderr=stderr,
        stdout_truncated=stdout_truncated,
        stderr_truncated=stderr_truncated,
    )
