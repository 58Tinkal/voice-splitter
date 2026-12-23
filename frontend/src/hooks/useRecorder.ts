import { useCallback, useEffect, useRef, useState } from "react";

import { prepareRecording } from "../lib/audio";
import { inAppBrowserName } from "../lib/mic";

export type RecorderState = "idle" | "requesting" | "recording";

interface UseRecorderOptions {
  disabled?: boolean;
  onRecordingReady: (blob: Blob, filename: string) => void;
  onError: (message: string) => void;
}

const MAX_RECORDING_SECONDS = 60;
const MIN_RECORDING_MS = 500;
const AUDIO_CONSTRAINTS: MediaTrackConstraints = {
  channelCount: 1,
  noiseSuppression: true,
  echoCancellation: false,
  autoGainControl: true,
};
const MIME_CANDIDATES = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/mp4",
  "audio/ogg;codecs=opus",
];

function pickSupportedMimeType(): string | undefined {
  if (
    typeof MediaRecorder === "undefined" ||
    typeof MediaRecorder.isTypeSupported !== "function"
  ) {
    return undefined;
  }
  return MIME_CANDIDATES.find((type) => MediaRecorder.isTypeSupported(type));
}

function extensionForMime(mimeType: string): string {
  const lower = mimeType.toLowerCase();
  if (lower.includes("mp4")) {
    return "mp4";
  }
  if (lower.includes("ogg")) {
    return "ogg";
  }
  if (lower.includes("wav")) {
    return "wav";
  }
  return "webm";
}

function microphoneErrorMessage(error: unknown): string {
  const app =
    typeof navigator !== "undefined" ? inAppBrowserName(navigator.userAgent) : null;
  if (error instanceof DOMException) {
    if (error.name === "NotAllowedError" || error.name === "SecurityError") {
      if (app) {
        return `${app}'s in-app browser blocks the microphone. Open this page in Chrome or Safari, or use the transcript fallback.`;
      }
      return "Microphone permission was denied. Click the lock icon in the address bar, set Microphone to Allow, reload, then try again - or use the transcript fallback.";
    }
    if (error.name === "NotFoundError" || error.name === "DevicesNotFoundError") {
      return "No microphone was found on this device. Use the transcript fallback instead.";
    }
    if (error.name === "NotReadableError") {
      return "Your microphone is busy in another app. Close it and try again.";
    }
  }
  return "Could not start the microphone. Check permissions and try again.";
}

export function useRecorder({
  disabled = false,
  onRecordingReady,
  onError,
}: UseRecorderOptions) {
  const [state, setState] = useState<RecorderState>("idle");
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);
  const startedAtRef = useRef(0);
  const pressActiveRef = useRef(false);
  const startingRef = useRef(false);

  const disabledRef = useRef(disabled);
  const onReadyRef = useRef(onRecordingReady);
  const onErrorRef = useRef(onError);

  useEffect(() => {
    disabledRef.current = disabled;
  }, [disabled]);
  useEffect(() => {
    onReadyRef.current = onRecordingReady;
  }, [onRecordingReady]);
  useEffect(() => {
    onErrorRef.current = onError;
  }, [onError]);

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const stopTracks = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
  }, []);

  const stop = useCallback(() => {
    pressActiveRef.current = false;
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      try {
        recorder.stop();
      } catch {
        // Recorder already stopped.
      }
    }
  }, []);

  const start = useCallback(async () => {
    if (disabledRef.current || startingRef.current || recorderRef.current) {
      return;
    }

    if (typeof window !== "undefined" && !window.isSecureContext) {
      onErrorRef.current(
        "Microphone capture needs a secure connection (HTTPS). Use the transcript fallback instead.",
      );
      return;
    }
    const mediaDevices = typeof navigator !== "undefined" ? navigator.mediaDevices : undefined;
    if (!mediaDevices || typeof mediaDevices.getUserMedia !== "function") {
      onErrorRef.current(
        "Microphone capture needs a secure connection (HTTPS or localhost). Use the transcript fallback instead.",
      );
      return;
    }
    if (typeof MediaRecorder === "undefined") {
      onErrorRef.current(
        "Audio recording is not supported in this browser. Use the transcript fallback instead.",
      );
      return;
    }

    pressActiveRef.current = true;
    startingRef.current = true;
    setState("requesting");
    setElapsedSeconds(0);

    try {
      const stream = await mediaDevices.getUserMedia({ audio: AUDIO_CONSTRAINTS });
      if (!pressActiveRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        startingRef.current = false;
        setState("idle");
        onErrorRef.current("Hold the button while you speak, then release to split.");
        return;
      }

      const mimeType = pickSupportedMimeType();
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);

      streamRef.current = stream;
      recorderRef.current = recorder;
      chunksRef.current = [];

      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          chunksRef.current.push(event.data);
        }
      };

      recorder.onerror = () => {
        recorder.onstop = null;
        clearTimer();
        stopTracks();
        try {
          if (recorder.state !== "inactive") {
            recorder.stop();
          }
        } catch {
          // Recorder already stopped.
        }
        recorderRef.current = null;
        startingRef.current = false;
        pressActiveRef.current = false;
        setState("idle");
        setElapsedSeconds(0);
        onErrorRef.current("Recording failed. Please try again.");
      };

      recorder.onstop = () => {
        const chunks = chunksRef.current;
        chunksRef.current = [];
        const type = recorder.mimeType || mimeType || "audio/webm";
        const blob = new Blob(chunks, { type });
        const durationMs = Date.now() - startedAtRef.current;

        clearTimer();
        stopTracks();
        recorderRef.current = null;
        startingRef.current = false;
        setState("idle");
        setElapsedSeconds(0);

        if (blob.size === 0) {
          onErrorRef.current("That recording was empty. Hold the button and speak a little longer.");
        } else if (durationMs < MIN_RECORDING_MS) {
          onErrorRef.current("That recording was too short. Hold the button and speak your bill.");
        } else {
          void prepareRecording(blob).then((prepared) => {
            onReadyRef.current(
              prepared,
              `voice-bill.${extensionForMime(prepared.type || type)}`,
            );
          });
        }
      };

      recorder.start();
      startedAtRef.current = Date.now();
      setState("recording");

      timerRef.current = window.setInterval(() => {
        const seconds = Math.floor((Date.now() - startedAtRef.current) / 1000);
        setElapsedSeconds(Math.min(seconds, MAX_RECORDING_SECONDS));
        if (seconds >= MAX_RECORDING_SECONDS && recorderRef.current) {
          stop();
        }
      }, 250);
    } catch (caught) {
      stopTracks();
      startingRef.current = false;
      pressActiveRef.current = false;
      setState("idle");
      setElapsedSeconds(0);
      onErrorRef.current(microphoneErrorMessage(caught));
    }
  }, [clearTimer, stop, stopTracks]);

  useEffect(() => {
    return () => {
      clearTimer();
      pressActiveRef.current = false;
      const recorder = recorderRef.current;
      if (recorder) {
        recorder.onstop = null;
        recorder.ondataavailable = null;
        recorder.onerror = null;
        if (recorder.state !== "inactive") {
          try {
            recorder.stop();
          } catch {
            // Ignore teardown errors.
          }
        }
      }
      recorderRef.current = null;
      stopTracks();
    };
  }, [clearTimer, stopTracks]);

  return {
    state,
    elapsedSeconds,
    maxSeconds: MAX_RECORDING_SECONDS,
    start,
    stop,
  };
}
