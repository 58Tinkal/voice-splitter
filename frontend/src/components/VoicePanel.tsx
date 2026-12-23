import { useEffect, useState, type FormEvent, type KeyboardEvent, type PointerEvent } from "react";

import type { VoiceAttempt, VoiceExpenseSubmission } from "../api/voice";
import { useRecorder } from "../hooks/useRecorder";
import { useVoiceSubmission } from "../hooks/useVoiceSubmission";
import { formatSeconds, shortId } from "../lib/format";
import { inAppBrowserName } from "../lib/mic";
import type { GroupState } from "../types";
import { ClarifyDialog } from "./ClarifyDialog";
import {
  AlertIcon,
  MicIcon,
  SparklesIcon,
  StopIcon,
  WifiOffIcon,
  XIcon,
} from "./Icons";

interface VoicePanelProps {
  group: GroupState;
  onExpenseCreated: (submission: VoiceExpenseSubmission, attempt: VoiceAttempt) => void;
}

const WAVE_HEIGHTS = ["h-4", "h-7", "h-10", "h-6", "h-9", "h-5", "h-8", "h-4"];

function exampleTranscript(memberNames: string[]): string {
  const names = memberNames.slice(0, 3);
  if (names.length >= 3) {
    const [payer, second, third] = names;
    return `${payer} ne 1200 rupees diye. Paneer tikka 400, biryani 500, beer 300. ${third} ko beer se exclude karo. ${payer}, ${second}, ${third} share karenge.`;
  }
  if (names.length === 2) {
    const [payer, second] = names;
    return `${payer} ne 900 rupees diye. Paneer tikka 400, biryani 500. ${payer}, ${second} share karenge.`;
  }
  const [payer] = names;
  return `${payer} ne 500 rupees diye. ${payer} share karega.`;
}

export function VoicePanel({ group, onExpenseCreated }: VoicePanelProps) {
  const [tab, setTab] = useState<"voice" | "text">("voice");
  const [transcript, setTranscript] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const [micPermission, setMicPermission] = useState<PermissionState | "unknown">(
    "unknown",
  );

  const inAppBrowser =
    typeof navigator !== "undefined" ? inAppBrowserName(navigator.userAgent) : null;
  const micBlocked = micPermission === "denied" || inAppBrowser !== null;

  useEffect(() => {
    // The Permissions API is unavailable in Safari: keep "unknown" and let the
    // recorder error message guide the user instead.
    if (typeof navigator === "undefined" || !navigator.permissions?.query) {
      return;
    }
    let active = true;
    let status: PermissionStatus | null = null;
    const onChange = () => {
      if (active && status) {
        setMicPermission(status.state);
      }
    };
    navigator.permissions
      .query({ name: "microphone" as PermissionName })
      .then((result) => {
        if (!active) {
          return;
        }
        status = result;
        setMicPermission(result.state);
        result.onchange = onChange;
      })
      .catch(() => {
        // Some browsers do not expose microphone permission state.
      });
    return () => {
      active = false;
      if (status) {
        status.onchange = null;
      }
    };
  }, []);

  const submission = useVoiceSubmission({
    groupId: group.id,
    onSuccess: (result, attempt) => {
      if (attempt.kind === "transcript") {
        setTranscript("");
      }
      onExpenseCreated(result, attempt);
    },
  });

  const { sending, pendingAttempt, error, errorTranscript, clarification, submit, retry, discard, clearError } =
    submission;
  const busy = sending || pendingAttempt !== null;

  useEffect(() => {
    setTranscript("");
    setLocalError(null);
  }, [group.id]);

  useEffect(() => {
    if (errorTranscript && !clarification) {
      // The backend returned the transcript with the validation error so the
      // user can fix one word instead of re-recording.
      setTab("text");
      setTranscript(errorTranscript);
    }
  }, [clarification, errorTranscript]);

  const recorder = useRecorder({
    disabled: busy,
    onRecordingReady: (blob, filename) => {
      setLocalError(null);
      submit({ kind: "audio", groupId: group.id, audio: blob, filename });
    },
    onError: (message) => {
      setLocalError(message);
      clearError();
    },
  });

  const isRecording = recorder.state === "recording";
  const isRequesting = recorder.state === "requesting";
  const isSendingNew = sending && pendingAttempt === null;
  const alertMessage = localError ?? (pendingAttempt ? null : error);

  const handlePointerDown = (event: PointerEvent<HTMLButtonElement>) => {
    if (event.pointerType === "mouse" && event.button !== 0) {
      return;
    }
    event.preventDefault();
    setLocalError(null);
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // Pointer capture is best-effort.
    }
    void recorder.start();
  };

  const handlePointerEnd = (event: PointerEvent<HTMLButtonElement>) => {
    event.preventDefault();
    try {
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
    } catch {
      // Ignore release errors.
    }
    recorder.stop();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if ((event.key === " " || event.key === "Enter") && !event.repeat) {
      event.preventDefault();
      setLocalError(null);
      void recorder.start();
    }
  };

  const handleKeyUp = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === " " || event.key === "Enter") {
      event.preventDefault();
      recorder.stop();
    }
  };

  const handleTranscriptSubmit = (event?: FormEvent<HTMLFormElement>) => {
    event?.preventDefault();
    const value = transcript.trim();
    if (!value || busy) {
      return;
    }
    setLocalError(null);
    submit({ kind: "transcript", groupId: group.id, transcript: value });
  };

  const handleTranscriptKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
      event.preventDefault();
      handleTranscriptSubmit();
    }
  };

  const handleRetry = () => {
    setLocalError(null);
    retry();
  };

  const handleDiscard = () => {
    setLocalError(null);
    discard();
  };

  const handleDismissError = () => {
    if (localError) {
      setLocalError(null);
    } else {
      clearError();
    }
  };

  return (
    <section className="card relative overflow-hidden p-5 sm:p-6">
      <div className="pointer-events-none absolute -right-16 -top-20 h-52 w-52 rounded-full bg-sun/15 blur-2xl" />
      <div className="relative">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="eyebrow">Voice capture</p>
            <h2 className="mt-1 text-2xl font-bold tracking-tight text-ink">
              Speak the bill
            </h2>
            <p className="mt-1.5 max-w-md text-sm leading-relaxed text-ink/60">
              Hold the mic and describe who paid, what you ate, and who to leave out.
              Release when you&apos;re done.
            </p>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-sea-200 bg-sea-50 px-3 py-1.5 text-[11px] font-bold uppercase tracking-wide text-sea-700">
            <SparklesIcon className="h-3.5 w-3.5" />
            Paise-exact backend
          </span>
        </div>

        <div
          role="tablist"
          aria-label="Bill input mode"
          className="mt-5 inline-flex rounded-2xl border border-ink/10 bg-paper/70 p-1"
        >
          <button
            type="button"
            role="tab"
            aria-selected={tab === "voice"}
            disabled={recorder.state !== "idle" || sending}
            onClick={() => setTab("voice")}
            className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition ${
              tab === "voice" ? "bg-white text-ink shadow-sm" : "text-ink/55 hover:text-ink"
            } disabled:cursor-not-allowed disabled:opacity-60`}
          >
            <MicIcon className="h-4 w-4" />
            Hold to speak
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "text"}
            disabled={recorder.state !== "idle" || sending}
            onClick={() => setTab("text")}
            className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition ${
              tab === "text" ? "bg-white text-ink shadow-sm" : "text-ink/55 hover:text-ink"
            } disabled:cursor-not-allowed disabled:opacity-60`}
          >
            Type instead
          </button>
        </div>

        {pendingAttempt ? (
          <div
            role="alert"
            className="mt-4 rounded-2xl border border-amber-300/70 bg-amber-50 p-4 animate-fade-in"
          >
            <div className="flex items-start gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl bg-amber-100 text-amber-800">
                <WifiOffIcon className="h-5 w-5" />
              </span>
              <div className="min-w-0">
                <p className="text-sm font-bold text-amber-950">Upload not confirmed yet</p>
                <p className="mt-1 text-sm leading-relaxed text-amber-900/80">
                  {error ??
                    "The network dropped before we heard back from the server. Retry to resend the same request."}
                </p>
                <p className="mt-1.5 font-mono text-[11px] text-amber-900/60">
                  Idempotency key {shortId(pendingAttempt.idempotencyKey)}… · will be reused
                  on retry
                </p>
              </div>
            </div>
            <div className="mt-3 flex gap-2">
              <button
                type="button"
                onClick={handleRetry}
                disabled={sending}
                className="btn-primary flex-1 py-2.5"
              >
                {sending ? (
                  <>
                    <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                    Retrying same request…
                  </>
                ) : (
                  "Retry same request"
                )}
              </button>
              <button
                type="button"
                onClick={handleDiscard}
                disabled={sending}
                className="btn-secondary"
              >
                Discard
              </button>
            </div>
          </div>
        ) : null}

        {alertMessage ? (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 animate-fade-in"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span className="min-w-0 flex-1">{alertMessage}</span>
            <button
              type="button"
              onClick={handleDismissError}
              className="rounded-full p-1 text-rose-500 transition hover:bg-rose-100 hover:text-rose-700"
              aria-label="Dismiss error"
            >
              <XIcon className="h-4 w-4" />
            </button>
          </div>
        ) : null}

        {tab === "voice" ? (
          <div className="mt-6 flex flex-col items-center rounded-3xl border border-ink/10 bg-gradient-to-b from-white/75 to-sea-50/50 px-4 py-7 text-center sm:py-8">
            {micBlocked ? (
              <div className="mb-5 w-full rounded-2xl border border-amber-300/70 bg-amber-50 px-4 py-3 text-left">
                <p className="text-sm font-bold text-amber-950">
                  {inAppBrowser
                    ? `Microphone is blocked in ${inAppBrowser}`
                    : "Microphone is blocked for this site"}
                </p>
                <p className="mt-1 text-xs leading-relaxed text-amber-900/80">
                  {inAppBrowser
                    ? "In-app browsers usually block recording. Open this page in Chrome or Safari, or type the bill instead."
                    : "Click the lock icon in the address bar, set Microphone to Allow, and reload. You can also type the bill instead."}
                </p>
                <button
                  type="button"
                  onClick={() => setTab("text")}
                  className="mt-2 text-xs font-bold text-amber-900 underline decoration-amber-400 underline-offset-4 transition hover:text-amber-950"
                >
                  Type the bill instead
                </button>
              </div>
            ) : null}
            {isRecording ? (
              <div className="mb-4 flex h-8 items-end justify-center gap-1.5" aria-hidden="true">
                {WAVE_HEIGHTS.map((height, index) => (
                  <span
                    key={index}
                    className={`wave-bar w-1.5 rounded-full bg-rose-500 ${height}`}
                    style={{ animationDelay: `${index * 90}ms` }}
                  />
                ))}
              </div>
            ) : (
              <span className="mb-4 inline-flex items-center gap-1.5 rounded-full bg-white/80 px-3 py-1 text-xs font-semibold text-ink/55">
                <MicIcon className="h-3.5 w-3.5" />
                Press &amp; hold
              </span>
            )}

            <div className="relative flex h-40 w-40 items-center justify-center sm:h-44 sm:w-44">
              {isRecording ? (
                <>
                  <span className="recording-pulse absolute inset-0 rounded-full bg-rose-400/35" />
                  <span className="recording-pulse absolute inset-0 rounded-full bg-rose-400/20 [animation-delay:450ms]" />
                </>
              ) : null}
              <button
                type="button"
                aria-label={
                  isRecording
                    ? "Release to stop recording"
                    : "Press and hold to record your bill"
                }
                aria-pressed={isRecording}
                disabled={busy}
                onPointerDown={handlePointerDown}
                onPointerUp={handlePointerEnd}
                onPointerCancel={handlePointerEnd}
                onKeyDown={handleKeyDown}
                onKeyUp={handleKeyUp}
                onContextMenu={(event) => event.preventDefault()}
                onDragStart={(event) => event.preventDefault()}
                className={`relative flex h-32 w-32 touch-none select-none items-center justify-center rounded-full text-white shadow-[0_20px_40px_-16px_rgba(12,86,73,0.9)] transition duration-200 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-sea-500/30 active:scale-95 disabled:cursor-not-allowed disabled:opacity-50 sm:h-36 sm:w-36 ${
                  isRecording
                    ? "bg-gradient-to-br from-rose-500 to-rose-700 shadow-[0_20px_40px_-16px_rgba(190,18,60,0.9)]"
                    : "bg-gradient-to-br from-sea-500 to-sea-800 hover:from-sea-400 hover:to-sea-700"
                }`}
              >
                {isSendingNew ? (
                  <span className="flex flex-col items-center gap-2">
                    <span className="h-7 w-7 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                    <span className="text-[11px] font-bold uppercase tracking-wide text-white/85">
                      Splitting
                    </span>
                  </span>
                ) : isRecording ? (
                  <span className="flex flex-col items-center gap-1.5">
                    <StopIcon className="h-9 w-9" />
                    <span className="text-[11px] font-bold uppercase tracking-wide text-white/85">
                      Release
                    </span>
                  </span>
                ) : isRequesting ? (
                  <span className="flex flex-col items-center gap-2">
                    <span className="h-7 w-7 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                    <span className="text-[11px] font-bold uppercase tracking-wide text-white/85">
                      Mic
                    </span>
                  </span>
                ) : (
                  <span className="flex flex-col items-center gap-1.5">
                    <MicIcon className="h-9 w-9" />
                    <span className="text-[11px] font-bold uppercase tracking-wide text-white/85">
                      Hold
                    </span>
                  </span>
                )}
              </button>
            </div>

            <div className="mt-5 min-h-[3.5rem]">
              {isRecording ? (
                <>
                  <p className="text-base font-bold text-rose-700">
                    Listening… <span className="tabular-nums">{formatSeconds(recorder.elapsedSeconds)}</span>
                    <span className="font-medium text-rose-500/70">
                      {" "}/ {formatSeconds(recorder.maxSeconds)}
                    </span>
                  </p>
                  <p className="mt-1 text-xs text-ink/50">
                    Release to stop and split your bill.
                  </p>
                </>
              ) : isRequesting ? (
                <>
                  <p className="text-base font-bold text-ink">Waiting for microphone…</p>
                  <p className="mt-1 text-xs text-ink/50">
                    Allow mic access in your browser, then keep holding.
                  </p>
                </>
              ) : isSendingNew ? (
                <>
                  <p className="text-base font-bold text-ink">Splitting your bill…</p>
                  <p className="mt-1 text-xs text-ink/50">
                    Extracting the items, then splitting deterministically in paise.
                  </p>
                </>
              ) : (
                <>
                  <p className="text-base font-bold text-ink">Hold to speak your bill</p>
                  <p className="mt-1 text-xs text-ink/50">
                    Release when you&apos;re done · up to {formatSeconds(recorder.maxSeconds)}
                  </p>
                </>
              )}
            </div>

            <p className="mt-2 max-w-sm text-xs leading-relaxed text-ink/45">
              Speak in Hinglish or English. Mention who paid, each item and its amount, and
              any exclusions — for example, “Aman ko beer se exclude karo.”
            </p>
          </div>
        ) : (
          <form
            onSubmit={handleTranscriptSubmit}
            className="mt-6 rounded-3xl border border-ink/10 bg-white/65 p-4 sm:p-5"
          >
            <label htmlFor="transcript-input" className="block text-sm font-semibold text-ink/80">
              Type the bill instead
            </label>
            <p className="mt-1 text-xs leading-relaxed text-ink/50">
              Handy for testing or when the mic isn&apos;t available. Same extractor, same
              deterministic split.
            </p>
            <textarea
              id="transcript-input"
              value={transcript}
              onChange={(event) => setTranscript(event.target.value)}
              onKeyDown={handleTranscriptKeyDown}
              rows={5}
              disabled={busy}
              placeholder="Rahul ne 1200 rupees diye. Paneer tikka 400, biryani 500, beer 300. Aman ko beer se exclude karo. Rahul, Priya, Aman share karenge."
              className="field mt-3 resize-y leading-relaxed"
            />
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => setTranscript(exampleTranscript(group.members.map((member) => member.name)))}
                disabled={busy}
                className="text-xs font-bold text-sea-700 underline decoration-sea-300 underline-offset-4 transition hover:text-sea-900 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Try an example with this group
              </button>
              <span className="text-[11px] text-ink/40">Ctrl / ⌘ + Enter to split</span>
            </div>
            <button
              type="submit"
              disabled={busy || !transcript.trim()}
              className="btn-primary mt-4 w-full py-3"
            >
              {sending ? (
                <>
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                  Splitting in paise…
                </>
              ) : (
                <>
                  <SparklesIcon className="h-4 w-4" />
                  Split this bill
                </>
              )}
            </button>
          </form>
        )}
      </div>

      {clarification ? (
        <ClarifyDialog
          groupId={group.id}
          transcript={clarification.transcript}
          parsed={clarification.parsed}
          clarifications={clarification.clarifications}
          onSaved={(result) => {
            clearError();
            onExpenseCreated(
              { data: result, replayed: false },
              {
                kind: "transcript",
                groupId: group.id,
                transcript: "",
                idempotencyKey: "clarified",
              },
            );
          }}
          onEditTranscript={(text) => {
            setTab("text");
            setTranscript(text);
            clearError();
          }}
          onClose={clearError}
        />
      ) : null}
    </section>
  );
}
