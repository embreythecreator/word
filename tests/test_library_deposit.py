"""WO-FACE/MEDIA-1 — Word auto-deposits finished podcast audio into the Face library.

The deposit is a two-call wire contract against Face's ``/api/library_deposit``:

1. ``POST ?delivery_id=&part=<filename>`` with the raw audio bytes as the body
   (the ``part`` query parameter is the wire discriminator).
2. ``POST`` with JSON ``{"delivery_id", "manifest"}`` to commit the pallet.

Both calls carry ``Authorization: Bearer $OBLIVION_ORGAN_TOKEN``. Failure
semantics are what make the procrastinate jobs table a usable outbox:

- 5xx / connection errors raise as-is so the retry strategy retries.
- 4xx (401, 413, 422) are PERMANENT for a delivery_id — the deposit raises
  ``ValueError``, which ``stop_on=(ValueError, ...)`` turns into a
  no-retry, dead-lettered job instead of ten pointless attempts.

Imports live inside the test bodies: one test elsewhere in the suite wipes
``sys.modules``, so module references captured at collection time go dead and
``monkeypatch`` silently misses.
"""

import hashlib
import json

import pytest


def _write_episode_audio(tmp_path, monkeypatch, data: bytes = b"ID3 fake mp3 bytes"):
    """Lay down an episode audio file under a monkeypatched podcasts root."""
    monkeypatch.setattr(
        "open_notebook.podcasts.audio_paths.PODCASTS_FOLDER", str(tmp_path)
    )
    rel = "episodes/uuid-1/audio/uuid-1.mp3"
    audio = tmp_path / rel
    audio.parent.mkdir(parents=True, exist_ok=True)
    audio.write_bytes(data)
    return rel, data


@pytest.mark.asyncio
async def test_deposit_audio_posts_part_then_manifest(tmp_path, monkeypatch):
    import httpx

    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(library_deposit, "LIBRARY_URL", "http://face.test")
    rel, data = _write_episode_audio(tmp_path, monkeypatch)

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.params.get("part"):
            return httpx.Response(200, json={"staged": True})
        return httpx.Response(
            200, json={"id": "audio/my-episode.pallet", "path": "/x/y.pallet"}
        )

    ack = await library_deposit.deposit_audio(
        "My Episode",
        "episode:uuid-1",
        rel,
        transport=httpx.MockTransport(handler),
    )

    assert ack["id"] == "audio/my-episode.pallet"
    assert len(seen) == 2

    part_req, commit_req = seen
    for req in seen:
        assert req.method == "POST"
        assert str(req.url).startswith("http://face.test/api/library_deposit")
        assert req.headers["Authorization"] == "Bearer test-token"

    # Call 1: raw bytes body, part + delivery_id on the query string.
    assert part_req.url.params["part"] == "audio.mp3"
    delivery_id = part_req.url.params["delivery_id"]
    assert ":" not in delivery_id
    assert "uuid-1" in delivery_id
    assert part_req.content == data

    # Call 2: JSON manifest, no part discriminator.
    assert "part" not in commit_req.url.params
    body = json.loads(commit_req.content)
    assert body["delivery_id"] == delivery_id
    manifest = body["manifest"]
    assert manifest["name"] == "My Episode"
    assert manifest["kind"] == "audio"
    assert manifest["primary"] == "audio.mp3"
    assert manifest["parts"]["audio.mp3"]["sha256"] == hashlib.sha256(data).hexdigest()
    assert manifest["parts"]["audio.mp3"]["bytes"] == len(data)
    assert manifest["provenance"]["organ"] == "word"
    assert manifest["provenance"]["sourceId"] == "episode:uuid-1"
    assert manifest["provenance"]["parents"] == []


@pytest.mark.asyncio
async def test_commit_500_raises_retryable_http_error(tmp_path, monkeypatch):
    import httpx

    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(library_deposit, "LIBRARY_URL", "http://face.test")
    rel, _ = _write_episode_audio(tmp_path, monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("part"):
            return httpx.Response(200, json={"staged": True})
        return httpx.Response(500, text="boom")

    with pytest.raises(httpx.HTTPStatusError):
        await library_deposit.deposit_audio(
            "My Episode",
            "episode:uuid-1",
            rel,
            transport=httpx.MockTransport(handler),
        )


@pytest.mark.asyncio
async def test_commit_422_is_permanent_value_error(tmp_path, monkeypatch):
    """A rejected manifest is poisoned for that delivery_id — never retry it."""
    import httpx

    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(library_deposit, "LIBRARY_URL", "http://face.test")
    rel, _ = _write_episode_audio(tmp_path, monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("part"):
            return httpx.Response(200, json={"staged": True})
        return httpx.Response(422, json={"error": "bad manifest"})

    with pytest.raises(ValueError) as excinfo:
        await library_deposit.deposit_audio(
            "My Episode",
            "episode:uuid-1",
            rel,
            transport=httpx.MockTransport(handler),
        )
    assert "422" in str(excinfo.value)


@pytest.mark.asyncio
async def test_part_upload_413_is_permanent_value_error(tmp_path, monkeypatch):
    import httpx

    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(library_deposit, "LIBRARY_URL", "http://face.test")
    rel, _ = _write_episode_audio(tmp_path, monkeypatch)

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(413, text="too large")

    with pytest.raises(ValueError):
        await library_deposit.deposit_audio(
            "My Episode",
            "episode:uuid-1",
            rel,
            transport=httpx.MockTransport(handler),
        )
    # The commit must not be attempted after a failed part upload.
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_part_upload_connection_error_propagates(tmp_path, monkeypatch):
    """Face being down is transient: raise so procrastinate retries."""
    import httpx

    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(library_deposit, "LIBRARY_URL", "http://face.test")
    rel, _ = _write_episode_audio(tmp_path, monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(httpx.ConnectError):
        await library_deposit.deposit_audio(
            "My Episode",
            "episode:uuid-1",
            rel,
            transport=httpx.MockTransport(handler),
        )


@pytest.mark.asyncio
async def test_missing_organ_token_is_permanent(tmp_path, monkeypatch):
    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "")
    rel, _ = _write_episode_audio(tmp_path, monkeypatch)

    with pytest.raises(ValueError):
        await library_deposit.deposit_audio("My Episode", "episode:uuid-1", rel)


@pytest.mark.asyncio
async def test_containment_failure_is_permanent(tmp_path, monkeypatch):
    """An absolute/escaping stored path can never become valid — no retry."""
    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(
        "open_notebook.podcasts.audio_paths.PODCASTS_FOLDER", str(tmp_path)
    )

    with pytest.raises(ValueError):
        await library_deposit.deposit_audio(
            "My Episode", "episode:uuid-1", "../../etc/passwd"
        )


def test_task_registered_on_the_command_app():
    """The worker resolves tasks by name off the shared procrastinate app."""
    import open_notebook.library_deposit  # noqa: F401  (registers the task)
    from open_notebook.jobs import COMMAND_APP, app, task_name

    assert task_name(COMMAND_APP, "deposit_episode_to_library") in app.tasks


def test_deposit_task_never_retries_value_error():
    """ValueError is the codebase's permanent-failure marker (stop_on)."""
    import open_notebook.library_deposit  # noqa: F401
    from open_notebook.jobs import COMMAND_APP, app, task_name

    task = app.tasks[task_name(COMMAND_APP, "deposit_episode_to_library")]
    strategy = task.retry_strategy
    assert strategy.max_attempts == 10
    assert strategy.wait_max == 900
    assert ValueError in strategy.stop_on
