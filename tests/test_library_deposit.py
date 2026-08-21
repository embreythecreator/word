"""WO-FACE/MEDIA-1 — Word auto-deposits finished podcast audio into the Face library.

The deposit is a two-call wire contract against Face's ``/api/library_deposit``:

1. ``POST ?delivery_id=&part=<filename>`` with the raw audio bytes as the body
   (the ``part`` query parameter is the wire discriminator).
2. ``POST`` with JSON ``{"delivery_id", "manifest"}`` to commit the pallet.

Both calls carry ``Authorization: Bearer $OBLIVION_ORGAN_TOKEN``. Failure
semantics are what make the procrastinate jobs table a usable outbox:

- 5xx / connection errors raise as-is so the retry strategy retries.
- 400 / 413 / 422 are PERMANENT for a delivery_id — the deposit raises
  ``ValueError``, which ``stop_on=(ValueError, ...)`` turns into a no-retry,
  dead-lettered job instead of ten pointless attempts.
- 401 / 403 / 404 / 408 / 429 are configuration, deployment, or transient
  states and raise ``HTTPStatusError`` so the retry strategy retries.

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
    # Name carries the id suffix: duplicate episode names would otherwise
    # collide in the library and 422 permanently.
    assert manifest["name"] == "My Episode-uuid-1"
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


@pytest.mark.parametrize("status_code", [401, 404])
@pytest.mark.asyncio
async def test_commit_configuration_status_is_retryable_http_error(
    tmp_path, monkeypatch, status_code
):
    import httpx

    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(library_deposit, "LIBRARY_URL", "http://face.test")
    rel, _ = _write_episode_audio(tmp_path, monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("part"):
            return httpx.Response(200, json={"staged": True})
        return httpx.Response(status_code, text="configuration unavailable")

    with pytest.raises(httpx.HTTPStatusError) as excinfo:
        await library_deposit.deposit_audio(
            "My Episode",
            "episode:uuid-1",
            rel,
            transport=httpx.MockTransport(handler),
        )
    assert excinfo.value.response.status_code == status_code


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


@pytest.mark.asyncio
async def test_bare_and_prefixed_ids_produce_the_same_delivery_id():
    """The commit is idempotent on delivery_id: ``episode:<uuid>`` and the
    bare ``<uuid>`` MUST key to the same delivery or a retry from the other
    caller shape deposits the same audio twice."""
    from open_notebook import library_deposit

    assert library_deposit.delivery_id_for(
        "episode:abcdef12-3456"
    ) == library_deposit.delivery_id_for("abcdef12-3456")
    assert library_deposit.delivery_id_for("abcdef12-3456") == (
        "word-episode-abcdef12-3456"
    )


@pytest.mark.asyncio
async def test_part_upload_sends_octet_stream_content_type(tmp_path, monkeypatch):
    """Face routes the part call on the raw-bytes content type; anything else
    (httpx's default for a bytes body) is a silently different contract."""
    import httpx

    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(library_deposit, "LIBRARY_URL", "http://face.test")
    rel, _ = _write_episode_audio(tmp_path, monkeypatch)

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.params.get("part"):
            return httpx.Response(200, json={"staged": True})
        return httpx.Response(200, json={"id": "audio/x.pallet"})

    await library_deposit.deposit_audio(
        "My Episode",
        "episode:uuid-1",
        rel,
        transport=httpx.MockTransport(handler),
    )

    assert seen[0].headers["Content-Type"] == "application/octet-stream"


@pytest.mark.asyncio
async def test_manifest_name_is_disambiguated_and_carries_created_at(
    tmp_path, monkeypatch
):
    """Two episodes can share a name, and a Face name collision is a 422 —
    permanent poison. The id suffix keeps names unique WITHOUT touching
    delivery_id (which stays the idempotency key)."""
    import httpx

    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(library_deposit, "LIBRARY_URL", "http://face.test")
    rel, _ = _write_episode_audio(tmp_path, monkeypatch)

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.params.get("part"):
            return httpx.Response(200, json={"staged": True})
        return httpx.Response(200, json={"id": "audio/x.pallet"})

    await library_deposit.deposit_audio(
        "My Episode",
        "episode:abcdef12-3456-7890",
        rel,
        created_at="2026-08-20T12:00:00+00:00",
        transport=httpx.MockTransport(handler),
    )

    manifest = json.loads(seen[1].content)["manifest"]
    assert manifest["name"] == "My Episode-abcdef12"
    assert manifest["provenance"]["createdAt"] == "2026-08-20T12:00:00+00:00"
    # delivery_id is unchanged by the name disambiguation.
    assert seen[1].url.params.get("part") is None
    assert json.loads(seen[1].content)["delivery_id"] == (
        "word-episode-abcdef12-3456-7890"
    )


@pytest.mark.asyncio
async def test_created_at_defaults_to_now_not_empty_string(tmp_path, monkeypatch):
    """An empty createdAt renders as a blank date on every Word pallet."""
    import httpx

    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(library_deposit, "LIBRARY_URL", "http://face.test")
    rel, _ = _write_episode_audio(tmp_path, monkeypatch)

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.params.get("part"):
            return httpx.Response(200, json={"staged": True})
        return httpx.Response(200, json={"id": "audio/x.pallet"})

    await library_deposit.deposit_audio(
        "My Episode", "episode:uuid-1", rel, transport=httpx.MockTransport(handler)
    )

    created_at = json.loads(seen[1].content)["manifest"]["provenance"]["createdAt"]
    assert created_at
    from datetime import datetime

    datetime.fromisoformat(created_at)  # parses, so the UI can format it


@pytest.mark.asyncio
async def test_redirect_is_retryable_not_a_json_explosion(tmp_path, monkeypatch):
    """A 3xx used to fall through _check as success and then blow up inside
    r.json() ten times over. Only 2xx is success."""
    import httpx

    from open_notebook import library_deposit

    monkeypatch.setattr(library_deposit, "ORGAN_TOKEN", "test-token")
    monkeypatch.setattr(library_deposit, "LIBRARY_URL", "http://face.test")
    rel, _ = _write_episode_audio(tmp_path, monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://elsewhere.test"})

    with pytest.raises(httpx.HTTPStatusError):
        await library_deposit.deposit_audio(
            "My Episode",
            "episode:uuid-1",
            rel,
            transport=httpx.MockTransport(handler),
        )


# =============================================================================
# The generation hook: does the deposit actually get queued?
#
# These drive the real generate_podcast_command. Every DB seam is patched —
# including submit_command, which is what makes the difference between a unit
# test and a row in the production procrastinate queue.
# =============================================================================


def _run_generation(
    tmp_path,
    monkeypatch,
    *,
    audio_path,
    episode_id="episode:uuid-1",
    submit_side_effect=None,
):
    """Drive generate_podcast_command with every DB/queue seam mocked.

    Returns (coroutine, submit_mock). ``audio_path`` is handed to the fake
    podcast-creator as ``final_output_file_path``; pass an ``"ERROR: ..."``
    string to exercise the in-band audio-combination failure.
    """
    from unittest.mock import AsyncMock, patch

    from commands.podcast_commands import (
        PodcastGenerationInput,
        generate_podcast_command,
    )
    from open_notebook.podcasts.models import (
        EpisodeProfile,
        PodcastEpisode,
        SpeakerProfile,
    )

    episode_profile = EpisodeProfile(
        id="episode_profile:ep1",
        name="Test Episode Profile",
        speaker_config="speaker_profile:sp1",
        outline_llm="model:llm",
        transcript_llm="model:llm",
        default_briefing="brief",
        num_segments=3,
    )
    speaker_profile = SpeakerProfile(
        id="speaker_profile:sp1",
        name="Tech Experts",
        voice_model="model:tts",
        speakers=[
            {
                "name": "Alex",
                "voice_id": "v1",
                "backstory": "b",
                "personality": "p",
            }
        ],
    )

    async def fake_repo_query(query, *args, **kwargs):
        if "episode_profile" in query:
            return [
                {
                    "id": "episode_profile:ep1",
                    "name": "Test Episode Profile",
                    "speaker_config": "speaker_profile:sp1",
                    "default_briefing": "brief",
                    "num_segments": 3,
                }
            ]
        return [{"id": "speaker_profile:sp1", "name": "Tech Experts"}]

    async def fake_save(self):
        # The real save() assigns the record id; the deposit hook is guarded
        # on a truthy episode.id, so a save that leaves it None would silently
        # make this test assert nothing.
        self.id = episode_id

    submit_mock = AsyncMock(side_effect=submit_side_effect)
    resolved: tuple = ("openai", "model-name", {})

    stack = [
        patch.object(
            EpisodeProfile, "get_by_name", new=AsyncMock(return_value=episode_profile)
        ),
        patch.object(
            SpeakerProfile, "resolve", new=AsyncMock(return_value=speaker_profile)
        ),
        patch(
            "open_notebook.podcasts.models._resolve_model_config",
            new=AsyncMock(return_value=resolved),
        ),
        patch(
            "commands.podcast_commands._resolve_model_config",
            new=AsyncMock(return_value=resolved),
        ),
        patch("commands.podcast_commands.repo_query", new=fake_repo_query),
        patch("commands.podcast_commands.configure", new=lambda k, v: None),
        patch(
            "commands.podcast_commands.create_podcast",
            new=AsyncMock(
                return_value={
                    "final_output_file_path": audio_path,
                    "transcript": {},
                    "outline": {},
                }
            ),
        ),
        patch("open_notebook.podcasts.audio_paths.PODCASTS_FOLDER", str(tmp_path)),
        patch(
            "commands.podcast_commands.build_episode_output_dir",
            new=lambda *a: ("ep-dir", tmp_path / "ep-dir"),
        ),
        patch.object(PodcastEpisode, "save", new=fake_save),
        patch("commands.podcast_commands.submit_command", new=submit_mock),
    ]

    return (
        generate_podcast_command,
        PodcastGenerationInput(
            episode_profile="Test Episode Profile",
            episode_name="Test Episode",
            content="test content",
        ),
        stack,
        submit_mock,
    )


@pytest.mark.asyncio
async def test_generation_success_queues_exactly_one_deposit(tmp_path, monkeypatch):
    import contextlib

    from open_notebook.library_deposit import LIBRARY_DEPOSIT_COMMAND

    command, input_data, stack, submit_mock = _run_generation(
        tmp_path,
        monkeypatch,
        audio_path=str(tmp_path / "episodes" / "ep-dir" / "out.mp3"),
    )

    with contextlib.ExitStack() as es:
        for p in stack:
            es.enter_context(p)
        result = await command(input_data)

    assert result.success is True
    assert submit_mock.await_count == 1
    args, _ = submit_mock.await_args
    assert args[1] == LIBRARY_DEPOSIT_COMMAND
    assert args[2] == {"episode_id": "episode:uuid-1"}


@pytest.mark.asyncio
async def test_generation_succeeds_when_deposit_defer_fails(tmp_path, monkeypatch):
    import contextlib

    command, input_data, stack, submit_mock = _run_generation(
        tmp_path,
        monkeypatch,
        audio_path=str(tmp_path / "episodes" / "ep-dir" / "out.mp3"),
        submit_side_effect=RuntimeError("postgres unavailable"),
    )

    with contextlib.ExitStack() as es:
        for p in stack:
            es.enter_context(p)
        result = await command(input_data)

    assert result.success is True
    submit_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_audio_error_queues_no_deposit(tmp_path, monkeypatch):
    """An in-band 'ERROR: ...' from podcast-creator means there is no playable
    audio; depositing it would be a 10-attempt read of a file that isn't there."""
    import contextlib

    command, input_data, stack, submit_mock = _run_generation(
        tmp_path, monkeypatch, audio_path="ERROR: ffmpeg exploded"
    )

    with contextlib.ExitStack() as es:
        for p in stack:
            es.enter_context(p)
        with pytest.raises(RuntimeError):
            await command(input_data)

    assert submit_mock.await_count == 0
