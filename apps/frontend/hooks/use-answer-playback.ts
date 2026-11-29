"use client";

import { useEffect, useRef, useState } from "react";

import { playPcm, voiceError } from "@/lib/voice-audio";

export function useAnswerPlayback() {
  const [playingId, setPlayingId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<{ id: string; message: string } | null>(null);
  const active = useRef<{ controller: AbortController; context: AudioContext } | null>(null);

  function releasePlayback() {
    const playback = active.current;
    if (playback) {
      active.current = null;
      playback.controller.abort();
      void playback.context.close().catch(() => {});
    }
  }

  useEffect(() => releasePlayback, []);

  function stop() {
    releasePlayback();
    setPlayingId(null);
    setLoading(false);
  }

  async function play(id: string, text: string, urgent: boolean) {
    stop();
    setError(null);
    if (!window.AudioContext) {
      setError({ id, message: "El navegador no admite la reproducción por voz." });
      return;
    }
    let playback: NonNullable<typeof active.current> | undefined;
    try {
      playback = { controller: new AbortController(), context: new AudioContext() };
      const { controller, context } = playback;
      active.current = playback;
      setPlayingId(id);
      setLoading(true);
      await context.resume();
      const response = await fetch("/api/v1/voice/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, urgent }),
        signal: controller.signal,
      });
      if (!response.ok) throw await voiceError(response, "No se pudo reproducir la respuesta.");
      await playPcm(response, context, controller.signal, () => {
        if (!controller.signal.aborted) setLoading(false);
      });
    } catch (cause) {
      if (!playback?.controller.signal.aborted) {
        setError({
          id,
          message: cause instanceof Error && !(cause instanceof TypeError)
            ? cause.message : "No se pudo reproducir la respuesta.",
        });
      }
    } finally {
      if (playback && active.current === playback) stop();
    }
  }

  return { playingId, loading, error, play, stop };
}
