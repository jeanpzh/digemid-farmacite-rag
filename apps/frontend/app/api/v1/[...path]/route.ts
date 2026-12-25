import api from "@/demo/api.json";
import comparison from "@/demo/comparacion.json";
import sideEffects from "@/demo/dimenhidrinato-efectos.json";
import emergency from "@/demo/emergencia-sobredosis.json";
import maxDose from "@/demo/paracetamol-dosis-maxima.json";
import { DEMO_FALLBACK_ANSWER, IS_DEMO, normalizeQuestion } from "@/lib/demo";

/**
 * Serves recorded backend responses when the site is built with NEXT_PUBLIC_DEMO_MODE=1.
 * Otherwise the rewrite in next.config.ts takes precedence and this route is never reached.
 */
type StreamEvent = { type: string };
type RouteContext = { params: Promise<{ path: string[] }> };

const RECORDINGS: { question: string; events: StreamEvent[]; verification: unknown }[] = [
  comparison,
  emergency,
  maxDose,
  sideEffects,
];
const RESPONSES = api as Record<string, unknown>;
const EVENT_DELAY_MS: Record<string, number> = { "data-status": 450, "text-delta": 40 };

const unavailable = () => Response.json({ detail: "No disponible en la demo." }, { status: 503 });

function streamEvents(events: StreamEvent[]) {
  const encoder = new TextEncoder();
  const body = new ReadableStream({
    async start(controller) {
      for (const event of events) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
        await new Promise((resolve) => setTimeout(resolve, EVENT_DELAY_MS[event.type] ?? 0));
      }
      controller.enqueue(encoder.encode("data: [DONE]\n\n"));
      controller.close();
    },
  });
  return new Response(body, {
    headers: {
      "Cache-Control": "no-cache",
      "Content-Type": "text/event-stream",
      "x-vercel-ai-ui-message-stream": "v1",
    },
  });
}

export async function GET(_request: Request, { params }: RouteContext) {
  const key = (await params).path.join("/");
  if (!IS_DEMO || !Object.hasOwn(RESPONSES, key)) return unavailable();
  return Response.json(RESPONSES[key]);
}

export async function POST(request: Request, { params }: RouteContext) {
  const path = (await params).path.join("/");
  if (!IS_DEMO || (path !== "chat" && path !== "evaluations/verify-citations")) return unavailable();

  const body = (await request.json()) as { question?: string; messages?: { parts: { text: string }[] }[] };
  const asked = normalizeQuestion(body.question ?? body.messages?.at(-1)?.parts.map((part) => part.text).join("") ?? "");
  const recording = RECORDINGS.find((item) => normalizeQuestion(item.question) === asked);
  if (path !== "chat") return recording?.verification ? Response.json(recording.verification) : unavailable();
  if (recording) return streamEvents(recording.events);

  return streamEvents([
    { type: "start" },
    { type: "text-start", id: "demo" } as StreamEvent,
    { type: "text-delta", id: "demo", delta: DEMO_FALLBACK_ANSWER } as StreamEvent,
    { type: "text-end", id: "demo" } as StreamEvent,
    { type: "finish" },
  ]);
}
