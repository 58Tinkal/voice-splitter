/**
 * Pure audio helpers for voice uploads.
 *
 * Recordings are trimmed to their spoken part, downsampled to 16 kHz mono and
 * encoded as 16-bit WAV before upload, which keeps payloads small without any
 * server-side audio processing.
 */

export const TARGET_SAMPLE_RATE = 16_000;
export const MAX_UPLOAD_BYTES = 2 * 1024 * 1024;

export interface TrimResult {
  /** First kept sample index (inclusive). */
  start: number;
  /** Last kept sample index (exclusive). */
  end: number;
}

interface TrimOptions {
  threshold?: number;
  paddingMs?: number;
  frameMs?: number;
}

/**
 * Find the first and last frame above an RMS threshold, keeping `paddingMs` of
 * context on both sides. Silence everywhere returns an empty range.
 */
export function trimSilence(
  samples: Float32Array,
  sampleRate: number,
  options: TrimOptions = {},
): TrimResult {
  const threshold = options.threshold ?? 0.01;
  const padding = Math.floor(((options.paddingMs ?? 120) / 1000) * sampleRate);
  const frame = Math.max(1, Math.floor(((options.frameMs ?? 20) / 1000) * sampleRate));

  let first = -1;
  let last = -1;
  for (let offset = 0; offset < samples.length; offset += frame) {
    const end = Math.min(offset + frame, samples.length);
    let energy = 0;
    for (let index = offset; index < end; index += 1) {
      energy += samples[index] * samples[index];
    }
    const rms = Math.sqrt(energy / (end - offset));
    if (rms >= threshold) {
      if (first === -1) {
        first = offset;
      }
      last = end;
    }
  }

  if (first === -1) {
    return { start: 0, end: 0 };
  }
  return {
    start: Math.max(0, first - padding),
    end: Math.min(samples.length, last + padding),
  };
}

/** Encode mono float samples as a 16-bit PCM WAV blob. */
export function encodeWav(samples: Float32Array, sampleRate: number): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeString = (offset: number, value: string) => {
    for (let index = 0; index < value.length; index += 1) {
      view.setUint8(offset + index, value.charCodeAt(index));
    }
  };

  writeString(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeString(8, "WAVE");
  writeString(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, "data");
  view.setUint32(40, samples.length * 2, true);

  let offset = 44;
  for (const sample of samples) {
    const clamped = Math.max(-1, Math.min(1, sample));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }
  return new Blob([view], { type: "audio/wav" });
}

/**
 * Trim, resample to 16 kHz mono, and encode a recording as WAV.
 *
 * Returns the original blob when WebAudio is unavailable or the recording is
 * too short to trim, so the backend's own validation stays authoritative.
 */
export async function prepareRecording(blob: Blob): Promise<Blob> {
  try {
    const AudioContextCtor =
      window.AudioContext ??
      (window as unknown as { webkitAudioContext?: typeof AudioContext })
        .webkitAudioContext;
    if (!AudioContextCtor) {
      return blob;
    }

    const context = new AudioContextCtor();
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    await context.close();

    const samples = decoded.getChannelData(0);
    const { start, end } = trimSilence(samples, decoded.sampleRate);
    if (end - start < decoded.sampleRate * 0.2) {
      return blob;
    }

    const trimmed = samples.slice(start, end);
    const targetLength = Math.max(
      1,
      Math.ceil((trimmed.length / decoded.sampleRate) * TARGET_SAMPLE_RATE),
    );
    const offline = new OfflineAudioContext(1, targetLength, TARGET_SAMPLE_RATE);
    const mono = offline.createBuffer(1, trimmed.length, decoded.sampleRate);
    mono.copyToChannel(trimmed, 0);
    const source = offline.createBufferSource();
    source.buffer = mono;
    source.connect(offline.destination);
    source.start();

    const rendered = await offline.startRendering();
    const wav = encodeWav(rendered.getChannelData(0), TARGET_SAMPLE_RATE);
    return wav.size <= MAX_UPLOAD_BYTES ? wav : blob;
  } catch {
    return blob;
  }
}
