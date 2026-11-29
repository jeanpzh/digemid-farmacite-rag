const SAMPLE_RATE = 16_000;

export type VoiceStatus = {
  enabled: boolean;
  max_recording_seconds: number;
};

export async function voiceError(response: Response, fallback: string) {
  const body = await response.json().catch(() => null);
  if (response.status === 429) return new Error("Demasiadas solicitudes de voz. Intenta en un momento.");
  return new Error(typeof body?.detail === "string" ? body.detail : fallback);
}

export async function recordingToWav(recording: Blob) {
  const context = new AudioContext();
  try {
    const decoded = await context.decodeAudioData(await recording.arrayBuffer());
    const frames = Math.ceil(decoded.duration * SAMPLE_RATE);
    const offline = new OfflineAudioContext(1, frames, SAMPLE_RATE);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const samples = (await offline.startRendering()).getChannelData(0);
    const wav = new ArrayBuffer(44 + samples.length * 2);
    const header = new DataView(wav);
    header.setUint32(0, 0x52494646); // RIFF
    header.setUint32(4, wav.byteLength - 8, true);
    header.setUint32(8, 0x57415645); // WAVE
    header.setUint32(12, 0x666d7420); // fmt
    header.setUint32(16, 16, true);
    header.setUint16(20, 1, true); // PCM
    header.setUint16(22, 1, true); // mono
    header.setUint32(24, SAMPLE_RATE, true);
    header.setUint32(28, SAMPLE_RATE * 2, true);
    header.setUint16(32, 2, true);
    header.setUint16(34, 16, true);
    header.setUint32(36, 0x64617461); // data
    header.setUint32(40, samples.length * 2, true);
    samples.forEach((sample, index) => {
      const clamped = Math.min(1, Math.max(-1, sample));
      header.setInt16(44 + index * 2, clamped * (clamped < 0 ? 32768 : 32767), true);
    });
    return wav;
  } finally {
    await context.close();
  }
}

export async function playPcm(
  response: Response,
  context: AudioContext,
  signal: AbortSignal,
  onAudio: () => void,
) {
  const reader = response.body?.getReader();
  if (!reader) throw new Error("No se recibió audio.");

  let end = 0;
  let trailingByte: number | undefined;
  let finished: Promise<void> | undefined;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;

      // Network chunks can end midway through an int16 sample.
      const offset = trailingByte === undefined ? 0 : 1;
      const bytes = new Uint8Array(value.length + offset);
      if (trailingByte !== undefined) bytes[0] = trailingByte;
      bytes.set(value, offset);
      trailingByte = bytes.length % 2 ? bytes[bytes.length - 1] : undefined;
      const frames = Math.floor(bytes.length / 2);
      if (!frames) continue;

      const buffer = context.createBuffer(1, frames, SAMPLE_RATE);
      const samples = buffer.getChannelData(0);
      const view = new DataView(bytes.buffer);
      for (let i = 0; i < frames; i++) samples[i] = view.getInt16(i * 2, true) / 32768;
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      finished = new Promise<void>((resolve) => {
        source.onended = () => {
          source.disconnect();
          resolve();
        };
      });
      if (!end) onAudio();
      const start = end > context.currentTime ? end : context.currentTime + 0.12;
      source.start(start);
      end = start + buffer.duration;
    }
    const completion = finished;
    if (trailingByte !== undefined || !completion) throw new Error("El audio recibido está incompleto.");
    if (signal.aborted) return;
    await new Promise<void>((resolve) => {
      const done = () => {
        signal.removeEventListener("abort", done);
        resolve();
      };
      signal.addEventListener("abort", done, { once: true });
      void completion.then(done);
    });
  } finally {
    reader.releaseLock();
  }
}
