// SPDX-License-Identifier: Apache-2.0
/**
 * A voice note (S112-32): press to record, press to stop, five minutes at most, then its words. The
 * recording stays in memory until the words came, so that a lost network costs a second press and not a
 * second dictation.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";

export const MAX_SECONDS = 5 * 60;
const TYPES = ["audio/webm;codecs=opus", "audio/mp4"];

export type DictationState = "idle" | "starting" | "recording" | "transcribing" | "failed";
export type DictationError = "refused" | "noMicrophone" | "nothing" | "off" | "busy" | "network";

const recordingType = (): string | undefined =>
  typeof MediaRecorder === "undefined"
    ? undefined
    : TYPES.find((type) => MediaRecorder.isTypeSupported(type));

/** Whether this browser, at this address, can record at all: a microphone needs a secure origin. */
export const canRecord = (): boolean =>
  typeof navigator !== "undefined" &&
  !!navigator.mediaDevices?.getUserMedia &&
  recordingType() !== undefined;

/** An answer, or a failure after `ms`: a request on a weak network may never end by itself. */
export function within<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const late = setTimeout(() => reject(new TypeError("timed out")), ms);
    promise.then(resolve, reject).finally(() => clearTimeout(late));
  });
}

export function useDictation(
  transcribe: (recording: Blob, name: string) => Promise<{ text: string }>,
  onText: (text: string) => void,
) {
  const [state, setState] = useState<DictationState>("idle");
  const [error, setError] = useState<DictationError | null>(null);
  const [level, setLevel] = useState(0);
  const [seconds, setSeconds] = useState(0);
  const kept = useRef<Blob | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const busy = useRef(false);
  const alive = useRef(true);
  const given = useRef({ transcribe, onText });
  useEffect(() => {
    given.current = { transcribe, onText };
  });

  const send = useCallback(async () => {
    const recording = kept.current;
    if (!recording) return;
    busy.current = true;
    setError(null);
    setState("transcribing");
    const name = recording.type.includes("mp4") ? "note.m4a" : "note.webm";
    try {
      const { text } = await within(given.current.transcribe(recording, name), 120_000);
      kept.current = null;
      if (!alive.current) return;
      if (text.trim()) given.current.onText(text.trim());
      else setError("nothing");
      setState("idle");
    } catch (failure) {
      if (!alive.current) return;
      const api = failure instanceof ApiError ? failure : null;
      setError(
        api?.problem.code === "transcription_off"
          ? "off"
          : api?.status === 429
            ? "busy"
            : "network",
      );
      setState("failed");
    } finally {
      busy.current = false;
    }
  }, []);

  const stop = useCallback(() => {
    if (recorder.current?.state === "recording") recorder.current.stop();
  }, []);

  const start = useCallback(async () => {
    // Not over a recording that still waits for its words.
    if (busy.current || kept.current) return;
    busy.current = true;
    setError(null);
    setState("starting");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (failure) {
      busy.current = false;
      const name = (failure as { name?: string }).name;
      setError(name === "NotFoundError" ? "noMicrophone" : "refused");
      setState("idle");
      return;
    }
    const release = () => stream.getTracks().forEach((track) => track.stop());
    if (!alive.current) return release();

    const type = recordingType()!;
    const chunks: Blob[] = [];
    const made = new MediaRecorder(stream, { mimeType: type });
    recorder.current = made;

    // The level that moves; without it the recording is made all the same.
    let meter: AudioContext | null = null;
    let analyser: AnalyserNode | null = null;
    try {
      meter = new AudioContext();
      analyser = meter.createAnalyser();
      analyser.fftSize = 256;
      meter.createMediaStreamSource(stream).connect(analyser);
    } catch {
      analyser = null;
    }
    const samples = new Uint8Array(analyser?.fftSize ?? 0);
    const began = Date.now();
    const tick = setInterval(() => {
      const passed = Math.floor((Date.now() - began) / 1000);
      setSeconds(Math.min(passed, MAX_SECONDS));
      if (analyser) {
        analyser.getByteTimeDomainData(samples);
        const peak = samples.reduce((most, s) => Math.max(most, Math.abs(s - 128)), 0);
        setLevel(Math.min(1, peak / 64));
      }
      if (passed >= MAX_SECONDS) stop();
    }, 100);
    // A phone that locks takes the microphone away: keep what was said until then.
    const hidden = () => {
      if (document.visibilityState === "hidden") stop();
    };
    document.addEventListener("visibilitychange", hidden);

    made.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    made.onstop = () => {
      clearInterval(tick);
      document.removeEventListener("visibilitychange", hidden);
      void meter?.close();
      release();
      recorder.current = null;
      busy.current = false;
      if (!alive.current) return;
      const recording = new Blob(chunks, { type });
      if (recording.size === 0) {
        setError("nothing");
        setState("idle");
        return;
      }
      kept.current = recording;
      void send();
    };
    setSeconds(0);
    setLevel(0);
    made.start(1000);
    setState("recording");
  }, [send, stop]);

  const discard = useCallback(() => {
    kept.current = null;
    setError(null);
    setState("idle");
  }, []);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      stop();
    };
  }, [stop]);

  return { state, error, level, seconds, start, stop, retry: send, discard };
}
