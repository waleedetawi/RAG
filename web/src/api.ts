import type { Animal, AnimalDetails, CustomAnimal, ServerEvent, Show, Status, StoredRecord, Turn } from "./types";

export const DEMO = import.meta.env.MODE === "demo";

export interface Recordings {
  questions: Recording[];
  /** Replies to the plain database requests that the recorded pages make. */
  data: Record<string, unknown>;
}

export interface Recording {
  question: string;
  events: ServerEvent[];
}

let recordings: Promise<Recordings> | undefined;

export function loadRecordings(): Promise<Recordings> {
  recordings ??= fetch("./recordings.json").then((reply) => {
    if (!reply.ok) throw new Error("The recorded answers could not be loaded. Reload the page.");
    return reply.json() as Promise<Recordings>;
  });
  return recordings;
}

/** Splits a server-sent event stream into events, whatever size the network chunks are. */
export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<ServerEvent> {
  const reader = body.pipeThrough(new TextDecoderStream() as ReadableWritablePair<string, Uint8Array>).getReader();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      if (part.startsWith("data: ")) yield JSON.parse(part.slice(6)) as ServerEvent;
    }
  }
}

async function* post(path: string, body: unknown, signal: AbortSignal): AsyncGenerator<ServerEvent> {
  const reply = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (reply.status === 429) throw new Error("That is a lot of questions. Wait a minute, then ask again.");
  if (reply.status === 409) throw new Error("That choice has expired. Ask the question again.");
  if (!reply.ok || !reply.body) throw new Error("The server did not accept the question. Try again.");
  yield* readEvents(reply.body);
}

async function* replay(question: string, signal: AbortSignal): AsyncGenerator<ServerEvent> {
  const found = (await loadRecordings()).questions.find((item) => item.question === question);
  if (!found) throw new Error("This demo only replays recorded questions. Pick one from the list.");
  for (const event of found.events) {
    const pause = event.type === "step" ? Math.min(event.ms, 700) : 150;
    await new Promise((resolve) => setTimeout(resolve, pause));
    if (signal.aborted) return;
    yield event;
  }
}

export function ask(question: string, history: Turn[], hide: string[], signal: AbortSignal): AsyncGenerator<ServerEvent> {
  return DEMO ? replay(question, signal) : post("/api/ask", { question, history, hide }, signal);
}

export function choose(runId: string, animalId: string, signal: AbortSignal): AsyncGenerator<ServerEvent> {
  return post("/api/choose", { run_id: runId, animal_id: animalId }, signal);
}

const LOST = "The database is not answering. Check that FaunaGraph is running, then try again.";

/** Plain database requests. No AI model is involved. */
async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  if (DEMO) {
    const { data } = await loadRecordings();
    if (!(path in data)) throw new Error("This page is not part of the recorded demo. Run FaunaGraph to see everything.");
    return data[path] as T;
  }
  const reply = await fetch(path, { signal }).catch((problem: unknown) => {
    throw signal?.aborted ? problem : new Error(LOST);
  });
  if (reply.status === 404) throw new Error("This is not in the database.");
  if (!reply.ok) throw new Error(LOST);
  return (await reply.json()) as T;
}

export interface Filters {
  show: Show;
  status?: string | null;
  place?: string | null;
  extinct?: boolean | null;
  text?: string;
}

export function membersPath(id: string, filters: Filters, offset: number): string {
  const query = new URLSearchParams({ show: filters.show });
  if (filters.status) query.set("status", filters.status);
  if (filters.place) query.set("place", filters.place);
  if (filters.extinct != null) query.set("extinct", String(filters.extinct));
  if (filters.text) query.set("text", filters.text);
  if (offset) query.set("offset", String(offset));
  return `/api/animals/${id}/members?${query}`;
}

export const getAnimal = (id: string, signal?: AbortSignal) => get<AnimalDetails>(`/api/animals/${id}`, signal);
export const getMembers = (id: string, filters: Filters, offset: number, signal?: AbortSignal) =>
  get<{ total: number; rows: Animal[] }>(membersPath(id, filters, offset), signal);
export const getRecord = (id: string) => get<StoredRecord>(`/api/records/${id}`);
export const getStatus = (signal?: AbortSignal) => get<Status>("/api/status", signal);
export const getCustom = (signal?: AbortSignal) => get<CustomAnimal[]>("/api/custom", signal);

async function change<T>(method: "POST" | "DELETE", path: string, body?: unknown): Promise<T> {
  const reply = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  }).catch(() => {
    throw new Error(LOST);
  });
  if (!reply.ok) {
    const problem = (await reply.json().catch(() => ({}))) as { detail?: unknown };
    throw new Error(typeof problem.detail === "string" ? problem.detail : "That did not work. Check the form and try again.");
  }
  return (await reply.json()) as T;
}

export const addAnimal = (animal: { name: string; group: string; description: string }) =>
  change<{ id: string; name: string; group: string; record: string }>("POST", "/api/custom", animal);
export const removeAnimal = (id: string) => change<{ removed: boolean }>("DELETE", `/api/custom/${id}`);
