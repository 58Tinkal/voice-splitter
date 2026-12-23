import { describe, expect, it } from "vitest";

import { encodeWav, trimSilence } from "./audio";

const SAMPLE_RATE = 16_000;

function withSignal(total: number, signalStart: number, signalEnd: number): Float32Array {
  const samples = new Float32Array(total);
  for (let index = signalStart; index < signalEnd; index += 1) {
    samples[index] = index % 2 === 0 ? 0.5 : -0.5;
  }
  return samples;
}

describe("trimSilence", () => {
  it("keeps the spoken part plus padding and drops leading/trailing silence", () => {
    const samples = withSignal(SAMPLE_RATE, 4_000, 8_000);
    const { start, end } = trimSilence(samples, SAMPLE_RATE, { paddingMs: 100 });

    // Frame-based detection: the signal is fully inside the kept range and the
    // padding is honoured within one analysis frame (20 ms).
    const frame = 320;
    expect(start).toBeLessThanOrEqual(4_000);
    expect(start).toBeGreaterThanOrEqual(4_000 - 1_600 - frame);
    expect(end).toBeGreaterThanOrEqual(8_000);
    expect(end).toBeLessThanOrEqual(8_000 + 1_600 + frame);
  });

  it("returns an empty range for silence", () => {
    expect(trimSilence(new Float32Array(8_000), SAMPLE_RATE)).toEqual({
      start: 0,
      end: 0,
    });
  });

  it("clamps padding to the sample bounds", () => {
    const samples = withSignal(1_000, 100, 900);
    const { start, end } = trimSilence(samples, SAMPLE_RATE, { paddingMs: 500 });
    expect(start).toBe(0);
    expect(end).toBe(1_000);
  });
});

describe("encodeWav", () => {
  it("writes a valid 16-bit mono PCM header and payload", async () => {
    const samples = new Float32Array([0, 0.5, -0.5]);
    const blob = encodeWav(samples, SAMPLE_RATE);

    expect(blob.type).toBe("audio/wav");
    expect(blob.size).toBe(44 + samples.length * 2);

    const view = new DataView(await blob.arrayBuffer());
    const text = (offset: number, length: number) =>
      String.fromCharCode(
        ...Array.from({ length }, (_, index) => view.getUint8(offset + index)),
      );
    expect(text(0, 4)).toBe("RIFF");
    expect(text(8, 4)).toBe("WAVE");
    expect(text(36, 4)).toBe("data");
    expect(view.getUint16(22, true)).toBe(1); // mono
    expect(view.getUint32(24, true)).toBe(SAMPLE_RATE);
    expect(view.getUint32(40, true)).toBe(samples.length * 2);
    expect(view.getInt16(44, true)).toBe(0);
    expect(view.getInt16(46, true)).toBe(Math.trunc(0.5 * 0x7fff));
  });
});
