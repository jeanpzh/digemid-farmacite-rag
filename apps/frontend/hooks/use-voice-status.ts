"use client";

import { useEffect, useState } from "react";

import type { VoiceStatus } from "@/lib/voice-audio";

const VOICE_DISABLED: VoiceStatus = { enabled: false, max_recording_seconds: 20 };

export function useVoiceStatus(): VoiceStatus | null {
  const [voice, setVoice] = useState<VoiceStatus | null>(null);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    fetch("/api/v1/voice/status", { signal: controller.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!cancelled) setVoice(data ?? VOICE_DISABLED);
      })
      .catch(() => {
        if (!cancelled) setVoice(VOICE_DISABLED);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, []);

  return voice;
}
