import { Database, EyeOff } from "lucide-react";
import { useState } from "react";
import { DEMO, getRecord } from "./api";
import { plural } from "./Names";
import type { Evidence, Exchange, StoredRecord } from "./types";

const STEP: Record<string, string> = {
  planner: "Chose what to look up", resolve: "Found the animal", tool: "Searched the database", rank: "Kept the best records",
  widen: "Searched more widely", writer: "Wrote the answer", check: "Checked every claim",
};
const TOOL: Record<string, string> = {
  search_text: "saved Wikipedia text", animal_facts: "stored facts", list_group: "the animal family tree", compare_animals: "the animal family tree",
};
const KIND: Record<Evidence["kind"], string> = {
  passage: "Saved Wikipedia text", facts: "Stored facts", list: "Animal family tree", relation: "Animal family tree",
};

const readable = (detail: string) => Object.entries(TOOL).reduce((text, [name, label]) => text.replaceAll(name, label), detail);

function Saved({ id }: { id: string }) {
  const [record, setRecord] = useState<StoredRecord>();
  const [problem, setProblem] = useState("");
  const [loading, setLoading] = useState(false);
  const open = async () => {
    setLoading(true);
    setProblem("");
    try {
      setRecord(await getRecord(id));
    } catch (error) {
      setProblem((error as Error).message);
    }
    setLoading(false);
  };
  if (!record) {
    return (
      <div className="flex flex-col gap-2">
        <button type="button" onClick={() => void open()} disabled={loading} className="link w-fit text-small font-bold">
          {loading ? "Reading the database…" : "Read this record from the database"}
        </button>
        {problem && <p role="alert" className="text-small">{problem}</p>}
      </div>
    );
  }
  const rows: [string, string][] = [
    ["Record", record.passage_id], ["Database ID", record.record_id], ["Collection", record.collection],
    ["Section", record.section], ["Wikipedia version", record.revision ? String(record.revision) : "none, added by you"],
    ["Meaning vector", `${record.dimensions} numbers: ${record.vector_start.join(", ")}…`],
  ];
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 rounded-box bg-white p-3 text-small">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-soft">{label}</dt>
          <dd className="break-words tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Item({ item, number, id }: { item: Evidence; number: number; id: string }) {
  const source = item.sources[0];
  return (
    <details id={id} className="group border-t border-breast/50 first:border-t-0">
      <summary className="flex items-start gap-3 py-3 marker:content-none">
        <span className="inline-flex h-6 min-w-6 shrink-0 items-center justify-center rounded-box bg-breast px-1.5 text-small leading-none font-bold">{number}</span>
        <span className="min-w-0 flex-1 leading-snug">
          <span className="block font-bold break-words group-open:text-rust">{item.title}</span>
          <span className="block text-small text-soft">{source && !source.url ? "Written by you" : KIND[item.kind]}</span>
        </span>
      </summary>
      <div className="flex flex-col gap-3 pb-4 pl-9">
        <p className="text-small whitespace-pre-line break-words">{item.text.length > 1200 ? `${item.text.slice(0, 1200)}…` : item.text}</p>
        {item.record && <Saved id={item.record} />}
        {source?.url && <a href={source.url} target="_blank" rel="noreferrer" className="link w-fit text-small">Compare with the original: {source.title}</a>}
        {source && !source.url && <p className="text-small text-soft">{source.title}</p>}
      </div>
    </details>
  );
}

interface Props {
  exchange: Exchange;
  busy: boolean;
  onHide: (hide: string[]) => void;
}

export function Proof({ exchange, busy, onHide }: Props) {
  const { result, steps, id } = exchange;
  if (!result) return null;
  const evidence = result.status === "answered" ? result.evidence : [];
  const cited = evidence.filter((_, index) => result.answer.includes(`[E${index + 1}]`));
  const hide = [...new Set([...exchange.hide, ...cited.flatMap((item) => item.ids)])].slice(0, 20);
  return (
    <aside aria-label="Proof from the database" className="h-fit rounded-bar bg-blush p-5">
      <h3 className="flex items-center gap-2 text-head font-bold"><Database aria-hidden="true" size={22} className="text-rust" /> Proof from the database</h3>
      {evidence.length > 0 ? (
        <p className="mt-1 text-small">
          The AI was given only {evidence.length === 1 ? "this record" : `these ${evidence.length} records`} and wrote the answer from {evidence.length === 1 ? "it" : "them"}. It had no web search.
        </p>
      ) : (
        <p className="mt-1 text-small">No stored record supported an answer, so the app did not make one up. It had no web search.</p>
      )}
      <div className="mt-3">
        {evidence.map((item, index) => <Item key={index} item={item} number={index + 1} id={`proof-${id}-${index + 1}`} />)}
      </div>
      {cited.length > 0 && !DEMO && (
        <div className="mt-2 flex flex-col gap-2 border-t border-breast/50 pt-4">
          <button type="button" disabled={busy} onClick={() => onHide(hide)}
            className="flex w-fit items-center gap-2 rounded-box bg-rust px-4 py-2 font-bold text-white hover:bg-ink disabled:bg-soft">
            <EyeOff aria-hidden="true" size={18} /> Hide these records and ask again
          </button>
          <p className="text-small text-soft">If the answer really comes from the database, the app should no longer know it. Nothing is deleted.</p>
        </div>
      )}
      {(steps.length > 0 || result.cached) && (
        <details className="mt-4 border-t border-breast/50 pt-3">
          <summary className="w-fit text-small font-bold text-rust">What happened, step by step</summary>
          <ol className="mt-2 flex flex-col gap-1.5 text-small">
            {steps.map((step, index) => (
              <li key={index} className="grid grid-cols-[1fr_auto] gap-x-3">
                <span className="min-w-0 break-words"><span className="font-bold">{STEP[step.node] ?? step.node}.</span> {readable(step.detail)}</span>
                <span className="text-soft tabular-nums">{step.ms >= 1000 ? `${(step.ms / 1000).toFixed(1)} s` : `${step.ms} ms`}</span>
              </li>
            ))}
          </ol>
          <p className="mt-2 text-small text-soft">
            {result.cached
              ? "This is a saved copy of an earlier answer to the same question, so it cost nothing."
              : `${result.seconds.toFixed(1)} seconds, ${plural(result.llm_calls, "AI call")}, $${result.cost_usd.toFixed(5)}.`}
          </p>
        </details>
      )}
    </aside>
  );
}
