import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { membersPath, readEvents } from "./api";
import type { AnimalDetails, Evidence, ResultEvent, ServerEvent } from "./types";

const ANT: AnimalDetails = {
  id: "CLRKP", name: "Ant", scientific: "Formicidae", rank: "family", species: 14438, source: "Catalogue of Life",
  places: [], habitats: [], food: [], breeds: 0, parts: 39, lineage: [{ id: "H6", name: "Insect", rank: "class", species: 9 }],
};
const listed: Evidence = {
  kind: "list", title: "Ant: groups", text: "19 groups inside Ant.", sources: [{ title: "Ant (Catalogue of Life)", url: "https://x.test/a" }],
  ids: ["CLRKP"], record: null, score: 1, data: { group: "CLRKP", name: "Ant", show: "groups", total: 19, extinct: false },
};
const passage: Evidence = {
  kind: "passage", title: "Bullet ant: Sting", text: "It hurts.", sources: [{ title: "Bullet ant (Wikipedia)", url: "https://x.test/b" }],
  ids: ["4D9KY"], record: "Q73901-2", score: 1, data: {},
};
const result = (changes: Partial<ResultEvent> = {}): ResultEvent => ({
  type: "result", status: "answered", answer: "There are 19 groups. [E1]\n- The sting hurts. [E2]", evidence: [listed, passage],
  llm_calls: 2, cost_usd: 0.0002, seconds: 3, cached: false, ...changes,
});

const asked: Record<string, unknown>[] = [];
let answers: ServerEvent[][] = [];
const replies: Record<string, unknown> = {};

const stream = (events: ServerEvent[]) => events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join("");

beforeEach(() => {
  asked.length = 0;
  answers = [];
  window.location.hash = "";
  // Newer browsers return a promise here. An effect that passed it on made the page go blank.
  window.scrollTo = vi.fn(() => Promise.resolve()) as unknown as typeof window.scrollTo;
  Element.prototype.scrollIntoView = vi.fn();
  Object.keys(replies).forEach((key) => delete replies[key]);
  Object.assign(replies, {
    "/api/status": { ready: { graph: true, passages: true }, passages: 900, species: 1491321, extinct_species: 5 },
    "/api/animals/CLRKP": ANT,
    "/api/animals/CLRKP/members?show=groups&extinct=false": { total: 60, rows: [{ id: "B7", name: "Myrmicinae", rank: "subfamily", species: 7268 }] },
    "/api/animals/CLRKP/members?show=groups&extinct=false&offset=1": { total: 60, rows: [{ id: "B8", name: "Formicinae", rank: "subfamily", species: 3322 }] },
    "/api/records/Q73901-2": {
      record_id: "uuid-1", collection: "animals", dimensions: 384, vector_start: [0.1], passage_id: "Q73901-2", animal_id: "4D9KY",
      title: "Bullet ant", section: "Sting", text: "It hurts.", url: "https://x.test/b", revision: 42,
    },
    "/api/custom": [],
  });
  vi.stubGlobal("fetch", vi.fn(async (path: string, init?: RequestInit) => {
    if (init?.method === "POST" && path === "/api/ask") {
      asked.push(JSON.parse(String(init.body)) as Record<string, unknown>);
      return new Response(stream(answers.shift() ?? []));
    }
    if (init?.method === "POST") {
      asked.push(JSON.parse(String(init.body)) as Record<string, unknown>);
      return Response.json({ id: "custom-1", name: "Zorble", group: "Ant", record: "custom-1-0" });
    }
    return path in replies ? Response.json(replies[path]) : new Response("{}", { status: 404 });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const askFor = async (question: string) => {
  const user = userEvent.setup();
  render(<App />);
  await user.type(screen.getByLabelText("Your question about animals"), `${question}{Enter}`);
  return user;
};

test("the start page says what the database holds and what to ask", async () => {
  render(<App />);
  expect(await screen.findByText(/1,491,321 living species/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "What types of ants are there?" })).toBeTruthy();
});

test("an answer comes with its list and its proof", async () => {
  answers = [[{ type: "step", node: "tool", detail: "list_group: 1 results", ms: 5 }, result()]];
  const user = await askFor("types of ants");
  const list = await screen.findByRole("region", { name: "Everything in Ant" });
  expect(await within(list).findByText("Myrmicinae")).toBeTruthy();
  await user.click(within(list).getByRole("button", { name: /Show more/ }));
  expect(await within(list).findByText("Formicinae")).toBeTruthy();

  const proof = screen.getByRole("complementary", { name: "Proof from the database" });
  expect(within(proof).getByText(/given only these 2 records/)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "See proof 2" }));
  await user.click(within(proof).getByRole("button", { name: "Read this record from the database" }));
  expect(await within(proof).findByText("uuid-1")).toBeTruthy();
  expect(within(proof).getByText("42")).toBeTruthy();
});

test("hiding the records asks again without them and without the conversation", async () => {
  answers = [[result()], [result({ status: "not_found", answer: "There is no animal called ant.", evidence: [] })]];
  const user = await askFor("types of ants");
  await user.click(await screen.findByRole("button", { name: "Hide these records and ask again" }));
  expect(await screen.findByText(/It no longer knows/)).toBeTruthy();
  expect(asked[1]).toEqual({ question: "types of ants", history: [], hide: ["CLRKP", "4D9KY"] });
});

test("an invented animal is checked, added and offered as a question", async () => {
  const user = userEvent.setup();
  window.location.hash = "#/add";
  render(<App />);
  await user.click(screen.getByRole("button", { name: "Add to the database" }));
  expect(screen.getByRole("alert").textContent).toMatch(/at least 3 letters/);
  await user.click(screen.getByRole("button", { name: "Fill in an example" }));
  await user.click(screen.getByRole("button", { name: "Add to the database" }));
  expect(await screen.findByText(/is in the database/)).toBeTruthy();
  expect(asked[0]).toMatchObject({ group: "owl" });
});

test("a lost connection is explained", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("Failed to fetch"))));
  await askFor("types of ants");
  expect(await screen.findByText(/connection to FaunaGraph was lost/)).toBeTruthy();
});

test("an animal page shows its groups, and an unknown animal says so", async () => {
  window.location.hash = "#/animal/CLRKP";
  const { unmount } = render(<App />);
  expect(await screen.findByRole("heading", { name: "Ant", level: 1 })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Insect" }).getAttribute("href")).toBe("#/animal/H6");
  unmount();
  window.location.hash = "#/animal/NOPE";
  render(<App />);
  expect((await screen.findByRole("alert")).textContent).toMatch(/not in the database/);
});

test("list addresses are stable, because the recorded demo looks them up", () => {
  expect(membersPath("A1", { show: "species", status: "endangered", place: "New Zealand", extinct: false }, 0)).toBe(
    "/api/animals/A1/members?show=species&status=endangered&place=New+Zealand&extinct=false",
  );
});

test("events survive any split between network chunks", async () => {
  const bytes = new TextEncoder().encode(stream([{ type: "error", message: "Père David’s deer" }, result()]));
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < bytes.length; i += 7) controller.enqueue(bytes.slice(i, i + 7));
      controller.close();
    },
  });
  const seen: ServerEvent[] = [];
  for await (const event of readEvents(body)) seen.push(event);
  expect(seen.map((event) => event.type)).toEqual(["error", "result"]);
});

test("moving from one animal to another works", async () => {
  replies["/api/animals/H6"] = { ...ANT, id: "H6", name: "Insect", lineage: [], parts: 0, species: 0 };
  window.location.hash = "#/animal/CLRKP";
  render(<App />);
  await screen.findByRole("heading", { name: "Ant", level: 1 });
  window.location.hash = "#/animal/H6";
  expect(await screen.findByRole("heading", { name: "Insect", level: 1 })).toBeTruthy();
});
