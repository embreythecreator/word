"""WO-FACE/MEDIA-1 — deposit finished podcast audio into the Face library.

The procrastinate jobs table IS the durable outbox: the defer is a pg row,
retries with backoff survive Face downtime, and a stuck job is visible in
the jobs table (dead-letter past max_attempts). Silent loss is forbidden.

Failure semantics follow the codebase's convention (``stop_on`` in
``open_notebook.jobs.retry_strategy``): ``ValueError`` means *permanent* —
never retried — and everything else is transient and retried with
exponential backoff. Concretely:

- 400, 413, and 422 from Face are permanent for that ``delivery_id``; the
  deposit raises ``ValueError``.
- Other non-2xx responses and connection errors raise as-is so the job is
  retried. This includes configuration and deployment states such as 401,
  403, and 404, plus transient 408 and 429 responses.

The commit call is idempotent on ``delivery_id``, so a retry after a
half-delivered attempt replays safely and returns the identical ack.
"""

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx
from loguru import logger

from open_notebook.jobs import (
    COMMAND_APP,
    CommandInput,
    CommandOutput,
    app,
    retry_strategy,
    run_task_handler,
    task_name,
)
from open_notebook.podcasts.audio_paths import resolve_contained_audio_path

# These are read at import time. That is safe for the worker too: the launchd
# entrypoint sources ``word/.env`` (``zsh -c 'set -a; source .../word/.env;
# set +a; ... exec procrastinate worker'``), so a kickstarted worker process
# already has these vars in its environment before Python starts.
LIBRARY_URL = os.environ.get("OBLIVION_LIBRARY_URL", "http://host.docker.internal:3000")
ORGAN_TOKEN = os.environ.get("OBLIVION_ORGAN_TOKEN", "")

#: Command name to hand :func:`open_notebook.jobs.submit_command`. Importing
#: this constant also registers the task below on the shared procrastinate
#: app, which is how ``commands.podcast_commands`` (a ``COMMAND_MODULES``
#: entry) pulls this module into the worker's import graph.
LIBRARY_DEPOSIT_COMMAND = "deposit_episode_to_library"

# Face's part-filename allowlist is [A-Za-z0-9._-]; a stored audio suffix is
# the only variable part of the name we build, so keep it conservative.
_SAFE_SUFFIX = set("abcdefghijklmnopqrstuvwxyz0123456789")


def _check(response: httpx.Response, what: str) -> None:
    """Turn a Face response into the right kind of failure.

    Only 2xx is success. Request-validation failures 400, 413, and 422 become
    ValueError (permanent, dead-letter). Every other non-2xx becomes an
    HTTPStatusError (retried by the strategy). A 3xx used to fall through as
    "success" and then explode inside ``r.json()`` as an opaque JSONDecodeError
    ten times over.
    """
    if 200 <= response.status_code < 300:
        return
    if response.status_code in {400, 413, 422}:
        raise ValueError(
            f"library deposit {what} rejected with {response.status_code}: "
            f"{response.text[:400]}"
        )
    raise httpx.HTTPStatusError(
        f"library deposit {what} got unexpected status {response.status_code}",
        request=response.request,
        response=response,
    )


def _part_name(audio_path: Path) -> str:
    suffix = audio_path.suffix.lower().lstrip(".")
    if suffix and all(c in _SAFE_SUFFIX for c in suffix):
        return f"audio.{suffix}"
    return "audio"


def _bare_episode_id(episode_id: str) -> str:
    """Strip the ``episode:`` table prefix off a record id.

    ``str(episode.id)`` is ``episode:<uuid>``; API callers sometimes hold the
    bare uuid. Both must produce the SAME delivery_id, or the commit's
    idempotency key changes between attempts and the same audio lands twice.
    """
    return episode_id.split(":", 1)[1] if ":" in episode_id else episode_id


def delivery_id_for(episode_id: str) -> str:
    """Stable, idempotent delivery key for one episode."""
    return f"word-episode-{_bare_episode_id(episode_id)}"


async def deposit_audio(
    episode_name: str,
    episode_id: str,
    audio_file_rel: str,
    *,
    created_at: Optional[str] = None,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> dict:
    """Push one episode's audio to /api/library_deposit.

    Raises on any failure so procrastinate retries (or, for ``ValueError``,
    permanently fails the job); returns the Face ack.
    """
    if not ORGAN_TOKEN:
        raise ValueError("OBLIVION_ORGAN_TOKEN is not configured")
    audio_path = resolve_contained_audio_path(audio_file_rel)
    if audio_path is None:
        raise ValueError(f"episode audio path failed containment: {audio_file_rel}")
    data = Path(audio_path).read_bytes()
    bare_id = _bare_episode_id(episode_id)
    delivery_id = delivery_id_for(episode_id)
    part = _part_name(Path(audio_path))
    headers = {"Authorization": f"Bearer {ORGAN_TOKEN}"}
    url = f"{LIBRARY_URL}/api/library_deposit"

    async with httpx.AsyncClient(timeout=120, transport=transport) as client:
        r = await client.post(
            url,
            params={"delivery_id": delivery_id, "part": part},
            content=data,
            headers={**headers, "Content-Type": "application/octet-stream"},
        )
        _check(r, f"part upload ({part})")

        # Two episodes may share a name; Face answers a name collision with a
        # 422, which is PERMANENT (stop_on ValueError) — the deposit would
        # dead-letter forever. Suffixing the id keeps every pallet name unique.
        # delivery_id is untouched, so idempotency on replay is unaffected.
        manifest: dict[str, Any] = {
            "name": f"{episode_name}-{bare_id[:8]}",
            "kind": "audio",
            "primary": part,
            "parts": {
                part: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
            },
            "provenance": {
                "organ": "word",
                "sourceId": f"episode:{bare_id}",
                "parents": [],
                # An empty string renders as a blank date in the library UI.
                "createdAt": created_at
                or datetime.now(timezone.utc).isoformat(),
            },
        }
        r = await client.post(
            url,
            json={"delivery_id": delivery_id, "manifest": manifest},
            headers=headers,
        )
        _check(r, "commit")
        ack = r.json()
        logger.info(f"Deposited episode {episode_id} to library as {ack.get('id')}")
        return ack


# =============================================================================
# Command: deposit_episode_to_library
# =============================================================================


class LibraryDepositInput(CommandInput):
    episode_id: str


class LibraryDepositOutput(CommandOutput):
    success: bool
    episode_id: str
    library_id: Optional[str] = None


async def deposit_episode_to_library_command(
    input_data: LibraryDepositInput,
) -> LibraryDepositOutput:
    # Imported here (not at module scope) so this module stays importable from
    # the procrastinate CLI without dragging the podcast domain in eagerly.
    from open_notebook.podcasts.models import PodcastEpisode

    # ObjectModel.get() raises NotFoundError for a missing row AND for any
    # transient DB error (it wraps every exception). It is therefore NOT in
    # stop_on: a deleted episode costs 10 doomed attempts, but a database
    # blip never permanently loses a deposit. Loss is the worse failure.
    episode = await PodcastEpisode.get(input_data.episode_id)
    if not episode.audio_file:
        raise ValueError(f"Episode has no audio file: {input_data.episode_id}")

    created = getattr(episode, "created", None)
    created_at = created.isoformat() if hasattr(created, "isoformat") else None

    ack = await deposit_audio(
        episode.name,
        str(episode.id),
        episode.audio_file,
        created_at=created_at,
    )
    return LibraryDepositOutput(
        success=True,
        episode_id=str(episode.id),
        library_id=ack.get("id"),
    )


@app.task(
    name=task_name(COMMAND_APP, LIBRARY_DEPOSIT_COMMAND),
    pass_context=True,
    retry=retry_strategy(
        max_attempts=10,
        wait_min=1,
        wait_max=900,
        stop_on=(ValueError,),
    ),
)
async def deposit_episode_to_library_task(
    context,
    *,
    episode_id: str,
) -> dict:
    return await run_task_handler(
        context=context,
        command_name=LIBRARY_DEPOSIT_COMMAND,
        input_model=LibraryDepositInput,
        handler=deposit_episode_to_library_command,
        task_kwargs={"episode_id": episode_id},
    )
