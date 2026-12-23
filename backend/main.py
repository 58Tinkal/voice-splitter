"""FastAPI application for Voice Splitter.

Endpoints
---------
* ``POST /api/auth/signup|login|logout`` and ``GET /api/auth/me`` – server-side
  session authentication with HttpOnly cookies and scrypt password hashes.
* ``GET  /api/groups`` – groups owned by or joined by the signed-in user.
* ``GET  /api/member-suggestions?q=`` – registered users/contacts matching a typed
  member name; selecting a registered user on group creation adds them to the
  group automatically.
* ``POST /api/groups`` – create a group and its members (with optional UPI IDs
  and linked registered user IDs).
* ``POST /api/groups/{group_id}/join`` – idempotently join a group via its
  private invite link so it stays listed across logins.
* ``PATCH /api/groups/{group_id}/members/{member_id}`` – add, change, or clear
  a member's UPI ID so settlement UPI links stay correct; any group member may
  do it.
* ``GET  /api/groups/{group_id}`` – active balances, UPI settlement links, and
  expense history summary. Group reads/writes require the owner or a joined
  member.
* ``GET  /api/groups/{group_id}/audit`` – audit/correction history snapshots.
* ``POST /api/voice-expense`` – accepts JSON transcript or multipart audio /
  transcript, transcribes audio with Groq Whisper when needed, extracts a
  ``ParsedExpense`` via structured LLM output (or deterministic offline
  fallback), computes splits with ``backend.splitter``, and persists the
  expense atomically with ``Idempotency-Key``.
* ``PATCH /api/groups/{group_id}/expenses/{expense_id}`` – creator-only edit
  that stores a new deterministic version.
* ``DELETE /api/groups/{group_id}/expenses/{expense_id}`` – creator-only soft
  delete that removes the bill from active balances while preserving audit
  history.
* ``POST /api/groups/{group_id}/payments`` – record a completed settlement
  payment (UPI or external) and re-simplify the remaining transfers.
* ``DELETE /api/groups/{group_id}/payments/{payment_id}`` – owner/recorder-only
  undo for a completed settlement payment.
* ``POST /api/transcribe`` – audio-only transcription so clarification answers
  can be spoken from any screen.
* ``POST /api/groups/{group_id}/expenses`` – save a server-generated
  clarification patch as a new expense (idempotent).
* ``POST /api/groups/{group_id}/clarify`` – re-interpret the bill with a
  free-form (typed or spoken) answer to a clarification question.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from backend import auth
from backend import expense_service as service
from backend import ledger_export, rate_limit
from backend.config import Settings
from backend.database import init_db, make_engine, make_session_factory
from backend.models import User
from backend.schemas import (
    AuditLogOut,
    AuthLogin,
    AuthSignup,
    ClarifyRequest,
    ExpenseConfirm,
    ExpenseUpdate,
    GroupCreate,
    GroupOut,
    GroupStateResponse,
    MemberAliasCreate,
    MemberUpdate,
    MyBalancesOut,
    ParsedExpense,
    PaymentCreate,
    SuggestionOut,
    TranscriptionOut,
    UserOut,
    VoiceExpenseResponse,
)
from backend.voice import (
    ExpenseExtractor,
    ExtractionError,
    FallbackExpenseExtractor,
    Transcriber,
    UnsupportedTranscriptError,
    VoiceConfigurationError,
    VoiceProviderError,
    build_extractor,
    build_transcriber,
)

MAX_AUDIO_BYTES = 2 * 1024 * 1024  # 2 MB: about 30 s of compressed speech audio
DEFAULT_FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"

LOGIN_LIMIT = rate_limit.Limit(limit=10, window_seconds=60)
VOICE_LIMIT = rate_limit.Limit(limit=20, window_seconds=60)
TRANSCRIBE_LIMIT = rate_limit.Limit(limit=20, window_seconds=60)
CLARIFY_LIMIT = rate_limit.Limit(limit=20, window_seconds=60)

voice_logger = logging.getLogger("voice_splitter.voice")


def _get_session(request: Request):
    session: Session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def _request_is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
    return request.url.scheme == "https" or forwarded == "https"


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key=auth.SESSION_COOKIE_NAME,
        value=token,
        max_age=int(auth.SESSION_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=_request_is_https(request),
        path="/",
    )


def _clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(
        key=auth.SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=_request_is_https(request),
    )


def _get_current_user(request: Request, session: Session = Depends(_get_session)) -> User:
    token = request.cookies.get(auth.SESSION_COOKIE_NAME)
    user = auth.resolve_session(session, token) if token else None
    if user is None:
        raise HTTPException(status_code=401, detail="authentication required")
    return user


def _user_out(user: User) -> dict[str, str]:
    return {
        "id": user.id,
        "email": user.email,
        "name": auth.user_display_name(user),
        "created_at": user.created_at.isoformat(),
    }


def _rate_limit_identity(request: Request, user: User | None = None) -> str:
    if user is not None:
        return f"user:{user.id}"
    host = request.client.host if request.client else "unknown"
    return f"ip:{host}"


def _enforce_rate_limit(
    request: Request,
    bucket: str,
    limit: rate_limit.Limit,
    user: User | None = None,
) -> None:
    wait = rate_limit.retry_after(
        f"{bucket}:{_rate_limit_identity(request, user)}", limit
    )
    if wait is None:
        return
    retry = max(1, math.ceil(wait))
    raise HTTPException(
        status_code=429,
        detail=f"Too many requests. Try again in {retry} seconds.",
        headers={"Retry-After": str(retry)},
    )


def _log_voice_request(
    *,
    whisper_ms: int | None,
    llm_ms: int,
    fallback_used: bool,
    clarification_triggered: bool,
) -> None:
    voice_logger.info(
        "voice_request whisper_ms=%s llm_ms=%s fallback_used=%s clarification_triggered=%s",
        whisper_ms,
        llm_ms,
        fallback_used,
        clarification_triggered,
    )


def _state_etag(state: dict) -> str:
    """Strong ETag over a canonical serialization of the group state."""
    raw = json.dumps(
        state, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )
    return '"' + hashlib.sha256(raw.encode("utf-8")).hexdigest() + '"'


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
        (service.GroupForbiddenError, 403),
        (service.ExpenseNotFoundError, 404),
        (service.ExpenseForbiddenError, 403),
        (service.ExpenseConflictError, 409),
        (service.ExpenseValidationError, 422),
        (service.PaymentNotFoundError, 404),
        (service.PaymentForbiddenError, 403),
        (service.PaymentConflictError, 409),
        (service.PaymentValidationError, 422),
        (service.MemberNotFoundError, 404),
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
    frontend_dist: Path | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    engine = make_engine(resolved_settings.database_url)
    session_factory = make_session_factory(engine)
    resolved_transcriber = transcriber if transcriber is not None else build_transcriber(resolved_settings)
    resolved_extractor = extractor if extractor is not None else build_extractor(resolved_settings)
    resolved_frontend_dist = (
        Path(frontend_dist) if frontend_dist is not None else DEFAULT_FRONTEND_DIST
    )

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
    app.state.frontend_dist = resolved_frontend_dist
    _register_exception_handlers(app)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/auth/signup", response_model=UserOut, status_code=201)
    def signup(
        payload: AuthSignup,
        request: Request,
        response: Response,
        session: Session = Depends(_get_session),
    ) -> dict[str, str]:
        try:
            user = auth.register_user(
                session,
                email=payload.email,
                password=payload.password,
                name=payload.name,
            )
        except auth.EmailAlreadyRegisteredError as exc:
            session.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        token = auth.issue_session(session, user)
        _set_session_cookie(response, request, token)
        return _user_out(user)

    @app.post("/api/auth/login", response_model=UserOut)
    def login(
        payload: AuthLogin,
        request: Request,
        response: Response,
        session: Session = Depends(_get_session),
    ) -> dict[str, str]:
        _enforce_rate_limit(request, "auth-login", LOGIN_LIMIT)
        user = auth.authenticate_user(
            session, email=payload.email, password=payload.password
        )
        if user is None:
            raise HTTPException(status_code=401, detail="invalid email or password")
        token = auth.issue_session(session, user)
        _set_session_cookie(response, request, token)
        return _user_out(user)

    @app.post("/api/auth/logout")
    def logout(
        request: Request,
        response: Response,
        session: Session = Depends(_get_session),
    ) -> dict[str, str]:
        auth.revoke_session(session, request.cookies.get(auth.SESSION_COOKIE_NAME))
        _clear_session_cookie(response, request)
        return {"status": "ok"}

    @app.get("/api/auth/me", response_model=UserOut)
    def me(current_user: User = Depends(_get_current_user)) -> dict[str, str]:
        return _user_out(current_user)

    @app.get("/api/me/balances", response_model=MyBalancesOut)
    def my_balances(
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> dict:
        return service.build_user_net_summary(session, current_user)

    def _group_out(group) -> dict:
        return {
            "id": group.id,
            "name": group.name,
            "members": [
                {
                    "id": member.id,
                    "name": member.name,
                    "upi_id": member.upi_id,
                    "user_id": member.user_id,
                    "aliases": service.member_aliases(member),
                }
                for member in group.members
            ],
            "created_at": group.created_at.isoformat(),
        }

    @app.get("/api/member-suggestions", response_model=list[SuggestionOut])
    def member_suggestions(
        q: str = Query(default="", max_length=80),
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> list[dict]:
        return service.search_member_suggestions(
            session, user_id=current_user.id, query=q
        )

    @app.get("/api/groups", response_model=list[GroupOut])
    def list_groups(
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> list[dict]:
        groups = service.list_groups(session, current_user.id)
        return [_group_out(group) for group in groups]

    @app.post("/api/groups", response_model=GroupOut, status_code=201)
    def create_group(
        payload: GroupCreate,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> dict:
        try:
            group = service.create_group(
                session, payload, owner_user_id=current_user.id
            )
        except IntegrityError as exc:
            session.rollback()
            raise HTTPException(
                status_code=409, detail="member names must be unique within a group"
            ) from exc
        return _group_out(group)

    @app.post("/api/groups/{group_id}/join", response_model=GroupOut)
    def join_group(
        group_id: str,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> dict:
        group = service.join_group(session, group_id, user_id=current_user.id)
        return _group_out(group)

    @app.get("/api/groups/{group_id}", response_model=GroupStateResponse)
    def get_group(
        group_id: str,
        request: Request,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> Response:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        state = service.build_group_state(session, group)
        etag = _state_etag(state)
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag})
        return JSONResponse(content=state, headers={"ETag": etag})

    @app.patch(
        "/api/groups/{group_id}/members/{member_id}",
        response_model=GroupStateResponse,
    )
    def update_member(
        group_id: str,
        member_id: str,
        payload: MemberUpdate,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> dict:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        try:
            service.update_member_upi(
                session,
                group,
                member_id,
                upi_id=payload.upi_id,
                user_id=current_user.id,
            )
        except Exception:
            session.rollback()
            raise
        return service.build_group_state(session, group)

    @app.post(
        "/api/groups/{group_id}/members/{member_id}/aliases",
        response_model=GroupStateResponse,
    )
    def add_member_alias(
        group_id: str,
        member_id: str,
        payload: MemberAliasCreate,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> dict:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        try:
            service.add_member_alias(
                session,
                group,
                member_id,
                alias=payload.alias,
                user_id=current_user.id,
            )
        except Exception:
            session.rollback()
            raise
        return service.build_group_state(session, group)

    @app.delete(
        "/api/groups/{group_id}/members/{member_id}/aliases/{alias}",
        response_model=GroupStateResponse,
    )
    def remove_member_alias(
        group_id: str,
        member_id: str,
        alias: str,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> dict:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        try:
            service.remove_member_alias(
                session,
                group,
                member_id,
                alias=alias,
                user_id=current_user.id,
            )
        except Exception:
            session.rollback()
            raise
        return service.build_group_state(session, group)

    @app.get("/api/groups/{group_id}/audit", response_model=list[AuditLogOut])
    def get_group_audit(
        group_id: str,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> list[dict]:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        return service.build_group_audit(session, group)

    @app.get("/api/groups/{group_id}/export.csv")
    def export_group_csv(
        group_id: str,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> Response:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        content = ledger_export.build_group_csv(session, group)
        filename = f"voice-splitter-{group.id[:8]}.csv"
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.post("/api/voice-expense", response_model=VoiceExpenseResponse, status_code=201)
    async def create_voice_expense(
        request: Request,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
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
                    status_code=413, detail="audio file exceeds the 2 MB transcription limit"
                )

        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        _enforce_rate_limit(request, "voice-extract", VOICE_LIMIT, current_user)

        if audio_bytes is not None:
            request_hash = service.compute_request_hash(
                group_id,
                audio_sha256=hashlib.sha256(audio_bytes).hexdigest(),
                user_id=current_user.id,
            )
            source = "audio"
        else:
            assert transcript is not None
            request_hash = service.compute_request_hash(
                group_id, transcript=transcript, user_id=current_user.id
            )
            source = "text"

        replay = service.find_idempotency_replay(session, key=key, request_hash=request_hash)
        if replay is not None:
            stored_body, stored_status = replay
            return JSONResponse(
                content=stored_body,
                status_code=stored_status,
                headers={"Idempotency-Replayed": "true"},
            )

        member_names = service.member_name_variants(group)
        # Release the read transaction before any slow transcription/LLM I/O.
        session.commit()
        if audio_bytes is not None:
            whisper_started = time.perf_counter()
            transcribed = await run_in_threadpool(
                partial(
                    request.app.state.transcriber.transcribe,
                    audio_bytes,
                    audio_filename or "audio.webm",
                    audio_content_type,
                    prompt=service.build_whisper_prompt(
                        member_names,
                        {
                            member.name: service.member_aliases(member)
                            for member in group.members
                        },
                    ),
                )
            )
            whisper_ms: int | None = int((time.perf_counter() - whisper_started) * 1000)
            transcript = (transcribed or "").strip()
            if not transcript:
                raise HTTPException(status_code=422, detail="transcription returned empty text")
        else:
            whisper_ms = None
        assert transcript is not None

        extractor = request.app.state.extractor
        last_parsed: ParsedExpense | None = None

        async def _extract_and_prepare(feedback: str | None = None):
            nonlocal last_parsed
            extracted = await run_in_threadpool(
                partial(
                    extractor.extract,
                    transcript,
                    member_names=member_names,
                    feedback=feedback,
                )
            )
            last_parsed = extracted
            return service.prepare_expense(group, extracted)

        llm_started = time.perf_counter()
        clarification_triggered = False
        try:
            try:
                prepared = await _extract_and_prepare()
            except service.ExpenseValidationError as first_error:
                # One self-repair attempt: tell the extractor exactly what failed
                # validation (unknown member, total mismatch, ...) and retry once.
                prepared = await _extract_and_prepare(str(first_error))
        except (service.ExpenseValidationError, UnsupportedTranscriptError) as exc:
            clarification_triggered = True
            # Return the transcript and ready-made resolutions so the client can
            # prefill the text tab or pop a clarification question.
            return JSONResponse(
                status_code=422,
                content={
                    "detail": str(exc),
                    "transcript": transcript,
                    "clarifications": (
                        jsonable_encoder(
                            service.build_clarifications(group, last_parsed)
                        )
                        if last_parsed is not None
                        else []
                    ),
                    "parsed": (
                        jsonable_encoder(last_parsed)
                        if last_parsed is not None
                        else None
                    ),
                },
            )
        finally:
            _log_voice_request(
                whisper_ms=whisper_ms,
                llm_ms=int((time.perf_counter() - llm_started) * 1000),
                fallback_used=isinstance(extractor, FallbackExpenseExtractor),
                clarification_triggered=clarification_triggered,
            )

        try:
            expense = service.persist_expense(
                session,
                prepared,
                transcript=transcript,
                source=source,
                created_by_user_id=current_user.id,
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

    @app.post("/api/transcribe", response_model=TranscriptionOut)
    async def transcribe_answer(
        request: Request,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> dict:
        group_id, transcript, audio_bytes, audio_filename, audio_content_type = (
            await _parse_voice_request(request)
        )
        if group_id is None or not group_id.strip():
            raise HTTPException(status_code=422, detail="group_id is required")
        if transcript not in (None, ""):
            raise HTTPException(
                status_code=422, detail="send audio only, without transcript text"
            )
        if audio_bytes is None:
            raise HTTPException(status_code=422, detail="audio file is required")
        if len(audio_bytes) == 0:
            raise HTTPException(status_code=422, detail="audio file must not be empty")
        if len(audio_bytes) > MAX_AUDIO_BYTES:
            raise HTTPException(
                status_code=413,
                detail="audio file exceeds the 2 MB transcription limit",
            )

        group = service.get_group(session, group_id.strip())
        service.assert_group_access(session, group, user_id=current_user.id)
        _enforce_rate_limit(request, "voice-transcribe", TRANSCRIBE_LIMIT, current_user)
        member_names = [member.name for member in group.members]
        session.commit()
        transcribed = await run_in_threadpool(
            partial(
                request.app.state.transcriber.transcribe,
                audio_bytes,
                audio_filename or "audio.webm",
                audio_content_type,
                prompt=service.build_whisper_prompt(member_names),
            )
        )
        text = (transcribed or "").strip()
        if not text:
            raise HTTPException(
                status_code=422, detail="transcription returned empty text"
            )
        return {"transcript": text}

    @app.post(
        "/api/groups/{group_id}/expenses",
        response_model=VoiceExpenseResponse,
        status_code=201,
    )
    async def confirm_expense(
        group_id: str,
        payload: ExpenseConfirm,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        key = (idempotency_key or "").strip()
        if not key:
            raise HTTPException(
                status_code=400, detail="Idempotency-Key header is required"
            )
        if len(key) > 200:
            raise HTTPException(status_code=400, detail="Idempotency-Key is too long")

        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)

        request_hash = service.compute_request_hash(
            group_id,
            transcript=payload.parsed.model_dump_json(),
            user_id=current_user.id,
        )
        replay = service.find_idempotency_replay(
            session, key=key, request_hash=request_hash
        )
        if replay is not None:
            stored_body, stored_status = replay
            return JSONResponse(
                content=stored_body,
                status_code=stored_status,
                headers={"Idempotency-Replayed": "true"},
            )

        try:
            prepared = service.prepare_expense(group, payload.parsed)
        except service.ExpenseValidationError as exc:
            return JSONResponse(
                status_code=422,
                content={
                    "detail": str(exc),
                    "transcript": payload.transcript,
                    "clarifications": jsonable_encoder(
                        service.build_clarifications(group, payload.parsed)
                    ),
                    "parsed": jsonable_encoder(payload.parsed),
                },
            )

        try:
            expense = service.persist_expense(
                session,
                prepared,
                transcript=payload.transcript,
                source="text",
                created_by_user_id=current_user.id,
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

    @app.post("/api/groups/{group_id}/clarify")
    async def clarify_expense(
        group_id: str,
        payload: ClarifyRequest,
        request: Request,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> JSONResponse:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        _enforce_rate_limit(request, "voice-clarify", CLARIFY_LIMIT, current_user)
        member_names = service.member_name_variants(group)

        try:
            service.prepare_expense(group, payload.parsed)
            previous_error = "the parsed bill was already valid"
        except service.ExpenseValidationError as exc:
            previous_error = str(exc)
        session.commit()

        feedback = (
            f"A previous extraction failed validation with: {previous_error}\n"
            f"The user answered a clarification question: {payload.answer}\n"
            "Re-extract the whole bill using that answer."
        )
        resolved = await run_in_threadpool(
            partial(
                request.app.state.extractor.extract,
                payload.transcript,
                member_names=member_names,
                feedback=feedback,
            )
        )

        try:
            service.prepare_expense(group, resolved)
        except service.ExpenseValidationError as exc:
            return JSONResponse(
                status_code=422,
                content={
                    "detail": str(exc),
                    "transcript": payload.transcript,
                    "clarifications": jsonable_encoder(
                        service.build_clarifications(group, resolved)
                    ),
                    "parsed": jsonable_encoder(resolved),
                },
            )
        return JSONResponse(
            content={"resolved": resolved.model_dump()}, status_code=200
        )

    @app.patch(
        "/api/groups/{group_id}/expenses/{expense_id}",
        response_model=VoiceExpenseResponse,
    )
    async def edit_expense(
        group_id: str,
        expense_id: str,
        payload: ExpenseUpdate,
        request: Request,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> JSONResponse:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        service.get_expense_for_update(
            session,
            group,
            expense_id,
            user_id=current_user.id,
            expected_version=payload.expected_version,
        )
        member_names = service.member_name_variants(group)
        # Release the read transaction before any slow extractor I/O.
        session.commit()
        session.expire_all()
        parsed = await run_in_threadpool(
            partial(
                request.app.state.extractor.extract,
                payload.transcript,
                member_names=member_names,
            )
        )
        try:
            group = service.get_group(session, group_id)
            service.assert_group_access(session, group, user_id=current_user.id)
            target = service.get_expense_for_update(
                session,
                group,
                expense_id,
                user_id=current_user.id,
                expected_version=payload.expected_version,
                lock=True,
            )
            prepared = service.prepare_expense_update(group, target, parsed)
            expense = service.persist_expense(
                session,
                prepared,
                transcript=payload.transcript,
                source="text",
                created_by_user_id=current_user.id,
                audit_action="expense_edited",
            )
            response_body = service.build_voice_expense_response(
                session, group, prepared, expense
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
        return JSONResponse(content=response_body, status_code=200)

    @app.delete(
        "/api/groups/{group_id}/expenses/{expense_id}",
        response_model=GroupStateResponse,
    )
    def delete_expense(
        group_id: str,
        expense_id: str,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> dict:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        service.delete_expense(session, group, expense_id, user_id=current_user.id)
        return service.build_group_state(session, group)

    @app.post(
        "/api/groups/{group_id}/payments",
        response_model=GroupStateResponse,
        status_code=201,
    )
    def record_payment(
        group_id: str,
        payload: PaymentCreate,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> dict:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        try:
            service.record_payment(
                session,
                group,
                from_member_id=payload.from_member_id,
                to_member_id=payload.to_member_id,
                amount_paise=payload.amount_paise,
                method=payload.method,
                upi_ref=payload.upi_ref,
                note=payload.note,
                user_id=current_user.id,
            )
        except Exception:
            session.rollback()
            raise
        return service.build_group_state(session, group)

    @app.delete(
        "/api/groups/{group_id}/payments/{payment_id}",
        response_model=GroupStateResponse,
    )
    def undo_payment(
        group_id: str,
        payment_id: str,
        session: Session = Depends(_get_session),
        current_user: User = Depends(_get_current_user),
    ) -> dict:
        group = service.get_group(session, group_id)
        service.assert_group_access(session, group, user_id=current_user.id)
        try:
            service.undo_payment(
                session, group, payment_id, user_id=current_user.id
            )
        except Exception:
            session.rollback()
            raise
        return service.build_group_state(session, group)

    @app.api_route(
        "/{full_path:path}",
        methods=["GET", "HEAD"],
        include_in_schema=False,
    )
    def serve_frontend(full_path: str) -> FileResponse:
        """Serve the built Vite PWA with SPA fallback for non-API routes."""
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="not found")

        dist_dir = app.state.frontend_dist.resolve()
        index_path = dist_dir / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=404, detail="frontend build not found")

        if full_path:
            candidate = (dist_dir / full_path).resolve()
            if not candidate.is_relative_to(dist_dir):
                raise HTTPException(status_code=404, detail="not found")
            if candidate.is_file():
                cache_control = (
                    "public, max-age=31536000, immutable"
                    if full_path.startswith("assets/")
                    else "no-cache"
                )
                return FileResponse(
                    candidate, headers={"Cache-Control": cache_control}
                )
            if candidate.suffix:
                raise HTTPException(status_code=404, detail="not found")

        return FileResponse(index_path, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
