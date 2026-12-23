"""FastAPI application for Voice Splitter.

Endpoints
---------
* ``POST /api/groups`` – create a group and its members (with optional UPI IDs).
* ``GET  /api/groups/{group_id}`` – active balances, UPI settlement links, and
  expense history summary.
* ``GET  /api/groups/{group_id}/audit`` – audit/correction history snapshots.
* ``POST /api/voice-expense`` – accepts JSON transcript or multipart audio /
  transcript, transcribes audio with Groq Whisper when needed, extracts a
  ``ParsedExpense`` via structured LLM output (or deterministic offline
  fallback), computes splits with ``backend.splitter``, and persists the
  expense atomically with ``Idempotency-Key``.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import asynccontextmanager
from functools import partial

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from backend import expense_service as service
from backend.config import Settings
from backend.database import init_db, make_engine, make_session_factory
from backend.schemas import (
    AuditLogOut,
    GroupCreate,
    GroupOut,
    GroupStateResponse,
    VoiceExpenseResponse,
)
from backend.voice import (
    ExpenseExtractor,
    ExtractionError,
    Transcriber,
    UnsupportedTranscriptError,
    VoiceConfigurationError,
    VoiceProviderError,
    build_extractor,
    build_transcriber,
)

MAX_AUDIO_BYTES = 25 * 1024 * 1024  # Whisper API upload limit


def _get_session(request: Request):
    session: Session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


async def _parse_voice_request(
    request: Request,
) -> tuple[str | None, str | None, bytes | None, str | None, str | None]:
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()

    if content_type == "application/json":
        try:
            payload = json.loads(await request.body())
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="invalid JSON body") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="JSON body must be an object")
        extra = set(payload) - {"group_id", "transcript"}
        if extra:
            raise HTTPException(
                status_code=422,
                detail=f"unexpected JSON field(s): {', '.join(sorted(extra))}",
            )
        group_id = payload.get("group_id")
        transcript = payload.get("transcript")
        if group_id is not None and not isinstance(group_id, str):
            raise HTTPException(status_code=422, detail="group_id must be a string")
        if transcript is not None and not isinstance(transcript, str):
            raise HTTPException(status_code=422, detail="transcript must be a string")
        return group_id, transcript, None, None, None

    if content_type in {"multipart/form-data", "application/x-www-form-urlencoded"}:
        try:
            form = await request.form()
        except Exception as exc:  # noqa: BLE001 - malformed multipart body
            raise HTTPException(status_code=400, detail="invalid form body") from exc
        group_id = form.get("group_id")
        transcript = form.get("transcript")
        audio = form.get("audio")
        if group_id is not None and not isinstance(group_id, str):
            raise HTTPException(status_code=422, detail="group_id must be a string")
        if transcript is not None and not isinstance(transcript, str):
            raise HTTPException(status_code=422, detail="transcript must be a text field")

        audio_bytes: bytes | None = None
        filename: str | None = None
        audio_content_type: str | None = None
        if audio not in (None, ""):
            if not isinstance(audio, UploadFile):
                raise HTTPException(status_code=422, detail="audio must be an uploaded file")
            audio_bytes = await audio.read()
            filename = audio.filename
            audio_content_type = audio.content_type
            await audio.close()
        return group_id, transcript, audio_bytes, filename, audio_content_type

    raise HTTPException(
        status_code=415,
        detail="Content-Type must be application/json or multipart/form-data",
    )


def _register_exception_handlers(app: FastAPI) -> None:
    error_statuses: list[tuple[type[Exception], int]] = [
        (service.GroupNotFoundError, 404),
        (service.ExpenseValidationError, 422),
        (service.IdempotencyConflictError, 409),
        (VoiceConfigurationError, 503),
        (VoiceProviderError, 502),
        (ExtractionError, 502),
        (UnsupportedTranscriptError, 422),
    ]
    for error_type, status_code in error_statuses:

        async def _handler(request: Request, exc: Exception, code: int = status_code) -> JSONResponse:
            return JSONResponse(status_code=code, content={"detail": str(exc)})

        app.add_exception_handler(error_type, _handler)


def create_app(
    settings: Settings | None = None,
    *,
    transcriber: Transcriber | None = None,
    extractor: ExpenseExtractor | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    engine = make_engine(resolved_settings.database_url)
    session_factory = make_session_factory(engine)
    resolved_transcriber = transcriber if transcriber is not None else build_transcriber(resolved_settings)
    resolved_extractor = extractor if extractor is not None else build_extractor(resolved_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(engine)
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="Voice Splitter API", version="0.2.0", lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.transcriber = resolved_transcriber
    app.state.extractor = resolved_extractor
    _register_exception_handlers(app)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/groups", response_model=GroupOut, status_code=201)
    def create_group(payload: GroupCreate, session: Session = Depends(_get_session)) -> dict:
        try:
            group = service.create_group(session, payload)
        except IntegrityError as exc:
            session.rollback()
            raise HTTPException(
                status_code=409, detail="member names must be unique within a group"
            ) from exc
        return {
            "id": group.id,
            "name": group.name,
            "members": [
                {"id": member.id, "name": member.name, "upi_id": member.upi_id}
                for member in group.members
            ],
            "created_at": group.created_at.isoformat(),
        }

    @app.get("/api/groups/{group_id}", response_model=GroupStateResponse)
    def get_group(group_id: str, session: Session = Depends(_get_session)) -> dict:
        group = service.get_group(session, group_id)
        return service.build_group_state(session, group)

    @app.get("/api/groups/{group_id}/audit", response_model=list[AuditLogOut])
    def get_group_audit(group_id: str, session: Session = Depends(_get_session)) -> list[dict]:
        group = service.get_group(session, group_id)
        return service.build_group_audit(session, group)

    @app.post("/api/voice-expense", response_model=VoiceExpenseResponse, status_code=201)
    async def create_voice_expense(
        request: Request,
        session: Session = Depends(_get_session),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        key = (idempotency_key or "").strip()
        if not key:
            raise HTTPException(status_code=400, detail="Idempotency-Key header is required")
        if len(key) > 200:
            raise HTTPException(status_code=400, detail="Idempotency-Key is too long")

        group_id, transcript, audio_bytes, audio_filename, audio_content_type = (
            await _parse_voice_request(request)
        )
        if group_id is None or not group_id.strip():
            raise HTTPException(status_code=422, detail="group_id is required")
        group_id = group_id.strip()
        if transcript is not None:
            transcript = transcript.strip()
        if (transcript is None or transcript == "") and audio_bytes is None:
            raise HTTPException(status_code=422, detail="provide transcript text or an audio file")
        if audio_bytes is not None and transcript not in (None, ""):
            raise HTTPException(
                status_code=422, detail="provide either audio or transcript, not both"
            )
        if audio_bytes is not None:
            if len(audio_bytes) == 0:
                raise HTTPException(status_code=422, detail="audio file must not be empty")
            if len(audio_bytes) > MAX_AUDIO_BYTES:
                raise HTTPException(
                    status_code=413, detail="audio file exceeds the 25 MB transcription limit"
                )

        group = service.get_group(session, group_id)

        if audio_bytes is not None:
            request_hash = service.compute_request_hash(
                group_id, audio_sha256=hashlib.sha256(audio_bytes).hexdigest()
            )
            source = "audio"
        else:
            assert transcript is not None
            request_hash = service.compute_request_hash(group_id, transcript=transcript)
            source = "text"

        replay = service.find_idempotency_replay(session, key=key, request_hash=request_hash)
        if replay is not None:
            stored_body, stored_status = replay
            return JSONResponse(
                content=stored_body,
                status_code=stored_status,
                headers={"Idempotency-Replayed": "true"},
            )

        member_names = [member.name for member in group.members]
        # Release the read transaction before any slow transcription/LLM I/O.
        session.commit()
        if audio_bytes is not None:
            transcribed = await run_in_threadpool(
                partial(
                    request.app.state.transcriber.transcribe,
                    audio_bytes,
                    audio_filename or "audio.webm",
                    audio_content_type,
                )
            )
            transcript = (transcribed or "").strip()
            if not transcript:
                raise HTTPException(status_code=422, detail="transcription returned empty text")
        assert transcript is not None

        parsed = await run_in_threadpool(
            partial(
                request.app.state.extractor.extract,
                transcript,
                member_names=member_names,
            )
        )
        prepared = service.prepare_expense(group, parsed)

        try:
            expense = service.persist_expense(
                session, prepared, transcript=transcript, source=source
            )
            response_body = service.build_voice_expense_response(
                session, group, prepared, expense
            )
            body, replayed = service.commit_with_idempotency(
                session,
                key=key,
                group_id=group.id,
                request_hash=request_hash,
                response=response_body,
                expense_id=expense.id,
                status_code=201,
            )
        except Exception:
            session.rollback()
            raise

        headers = {"Idempotency-Replayed": "true"} if replayed else {}
        return JSONResponse(content=body, status_code=201, headers=headers)

    return app


app = create_app()
