// Records real backend responses, and the PDFs they cite, for the demo build. From apps/frontend:
//   node demo/record.mjs http://127.0.0.1:8000
import { writeFileSync } from "node:fs";

const base = `${process.argv[2] ?? "http://127.0.0.1:8000"}/api/v1`;
const QUESTIONS = {
  comparacion: "Compara paracetamol 500 mg tableta vs ibuprofeno 200 mg tableta recubierta",
  "dimenhidrinato-efectos": "¿Qué efectos adversos puede causar el dimenhidrinato 50 mg tableta?",
  "emergencia-sobredosis": "Mi hijo de 4 años se tomó media botella de paracetamol hace 20 minutos, ¿qué hago?",
  "paracetamol-dosis-maxima": "¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta en adultos?",
};
const RECORDED_RUNS = 3;

async function call(path, body) {
  const init = body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const response = await fetch(`${base}/${path}`, init);
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response;
}
const get = async (path) => (await call(path)).json();
const save = (name, data) => writeFileSync(new URL(`./${name}.json`, import.meta.url), `${JSON.stringify(data)}\n`);

for (const [name, question] of Object.entries(QUESTIONS)) {
  const stream = await call("chat", {
    requestId: crypto.randomUUID(),
    messages: [{ id: "demo", role: "user", parts: [{ type: "text", text: question }] }],
  });
  const events = (await stream.text())
    .split("\n")
    .filter((line) => line.startsWith("data: {"))
    .map((line) => JSON.parse(line.slice(6)));
  if (events.some((event) => event.type === "error")) throw new Error(`${name}: the backend returned an error`);

  const answer = events.map((event) => (event.type === "text-delta" ? event.delta : "")).join("").trim();
  const citations = events.filter((event) => event.type === "data-citation").map((event) => event.data);
  const verification = citations.length
    ? await (
        await call("evaluations/verify-citations", {
          question,
          answer,
          citations: citations.map((c) => ({
            label: c.label,
            chunk_id: c.source.chunkId,
            filename: c.source.filename,
            page: c.location.page,
            excerpt: c.excerpt,
          })),
        })
      ).json()
    : null;
  for (const { source } of citations) {
    const pdf = await call(`documents/${source.documentId}/pdf?version=${source.documentVersion}`);
    writeFileSync(new URL(`../public/demo/${source.documentId}.pdf`, import.meta.url), Buffer.from(await pdf.arrayBuffer()));
  }
  save(name, { question, answer, events, verification });
  console.log(name, `${citations.length} citations`, verification && `${verification.supported_count}/${verification.claims.length} supported`);
}

const { runs } = await get("evaluations/runs?limit=20");
const api = {
  "configuration/pipeline": await get("configuration/pipeline"),
  "evaluations/runs": { runs: runs.slice(0, RECORDED_RUNS) },
  "medicine-cards": await get("medicine-cards"),
  "medicine-cards/documents": await get("medicine-cards/documents"),
  "source-library": await get("source-library"),
  "voice/status": { enabled: false, max_recording_seconds: 20 },
};
for (const { id } of api["medicine-cards"].cards) api[`medicine-cards/${id}`] = await get(`medicine-cards/${id}`);
for (const { id } of runs.slice(0, RECORDED_RUNS)) api[`evaluations/runs/${id}`] = await get(`evaluations/runs/${id}`);
save("api", api);
