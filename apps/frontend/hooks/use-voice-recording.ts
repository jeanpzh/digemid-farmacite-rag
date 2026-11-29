"use client";

import { useEffect, useRef, useState } from "react";

import { recordingToWav, voiceError } from "@/lib/voice-audio";

type RecordingState = "idle" | "permission" | "recording" | "transcribing";

type Recording = {
  controller: AbortController;
  recorder?: MediaRecorder;
  stream?: MediaStream;
  timer?: ReturnType<typeof setInterval>;
  deadline?: ReturnType<typeof setTimeout>;
};

function releaseMicrophone(recording: Recording) {
  clearInterval(recording.timer);
  clearTimeout(recording.deadline);
  recording.stream?.getTracks().forEach((track) => track.stop());
}

export function useVoiceRecording(
  maxSeconds: number,
  onTranscript: (transcript: string) => void,
) {
  const [state, setState] = useState<RecordingState>("idle");
  const [seconds, setSeconds] = useState(0);
  const [message, setMessage] = useState("");
  const active = useRef<Recording | null>(null);

  useEffect(() => () => {
    if (active.current) {
      active.current.controller.abort();
      releaseMicrophone(active.current);
    }
  }, []);

  function cancel() {
    const recording = active.current;
    if (recording) {
      active.current = null;
      recording.controller.abort();
      if (recording.recorder?.state === "recording") recording.recorder.stop();
      releaseMicrophone(recording);
    }
    setState("idle");
    setMessage("Grabación cancelada.");
  }

  async function start() {
    if (active.current) return;
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder ||
        !window.AudioContext || !window.OfflineAudioContext) {
      setMessage("El micrófono no está disponible. Usa un navegador compatible en una conexión segura o escribe tu consulta.");
      return;
    }

    const recording: Recording = { controller: new AbortController() };
    active.current = recording;
    setSeconds(0);
    setMessage("");
    setState("permission");

    async function transcribe(parts: Blob[], mimeType: string) {
      releaseMicrophone(recording);
      if (recording.controller.signal.aborted) return;
      setState("transcribing");
      try {
        const clip = new Blob(parts, { type: mimeType });
        if (!clip.size) throw new Error("No se detectó audio. Intenta grabar de nuevo.");
        const wav = await recordingToWav(clip);
        const response = await fetch("/api/v1/voice/transcribe", {
          method: "POST",
          headers: { "Content-Type": "audio/wav" },
          body: wav,
          signal: recording.controller.signal,
        });
        if (!response.ok) throw await voiceError(response, "No se pudo transcribir la grabación.");
        const { transcript } = await response.json();
        if (typeof transcript !== "string" || !transcript.trim()) {
          throw new Error("No se detectó voz. Intenta grabar de nuevo.");
        }
        if (!recording.controller.signal.aborted) {
          onTranscript(transcript.trim());
          setMessage("Revisa la transcripción, especialmente las dosis, antes de enviar.");
        }
      } catch (error) {
        if (!recording.controller.signal.aborted) {
          setMessage(error instanceof Error && !(error instanceof DOMException)
            ? error.message : "No se pudo procesar la grabación.");
        }
      } finally {
        if (active.current === recording && !recording.controller.signal.aborted) {
          active.current = null;
          setState("idle");
        }
      }
    }

    try {
      recording.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (recording.controller.signal.aborted) {
        releaseMicrophone(recording);
        return;
      }
      const recorder = new MediaRecorder(recording.stream);
      recording.recorder = recorder;
      const parts: Blob[] = [];
      recorder.ondataavailable = (event) => parts.push(event.data);
      recorder.onstop = () => void transcribe(parts, recorder.mimeType);
      recorder.onerror = () => {
        if (recording.controller.signal.aborted) return;
        recording.controller.abort();
        releaseMicrophone(recording);
        active.current = null;
        setState("idle");
        setMessage("No se pudo grabar desde el micrófono.");
      };
      recorder.start();
      const started = performance.now();
      recording.timer = setInterval(() => {
        setSeconds(Math.min(maxSeconds, Math.floor((performance.now() - started) / 1000)));
      }, 250);
      recording.deadline = setTimeout(() => {
        if (recorder.state === "recording") recorder.stop();
      }, maxSeconds * 1000 - 150);
      setState("recording");
    } catch (error) {
      releaseMicrophone(recording);
      if (recording.controller.signal.aborted) return;
      active.current = null;
      setState("idle");
      const denied = error instanceof DOMException && ["NotAllowedError", "SecurityError"].includes(error.name);
      setMessage(denied
        ? "Permiso del micrófono denegado. Puedes habilitarlo en el navegador o escribir tu consulta."
        : "No se pudo acceder al micrófono. Puedes escribir tu consulta.");
    }
  }

  function finish() {
    const recorder = active.current?.recorder;
    if (recorder?.state === "recording") recorder.stop();
  }

  return { state, seconds, message, start, finish, cancel };
}
