import { Search } from "lucide-react";
import { useEffect, useState } from "react";
import { DEMO, type Filters, getMembers } from "./api";
import { Name, number, plural, StatusTag } from "./Names";
import { Picture } from "./Picture";
import type { Animal, Show } from "./types";

const LABEL: Record<Show, string> = { groups: "Groups", species: "Species", breeds: "Breeds", genera: "Genera" };

interface Props {
  id: string;
  name: string;
  tabs: Show[];
  status?: string | null;
  place?: string | null;
  extinct?: boolean | null;
}

/** The complete list, read page by page straight from the database. */
export function AnimalList({ id, name, tabs, status, place, extinct = false }: Props) {
  const [show, setShow] = useState<Show>(tabs[0] ?? "species");
  const [typed, setTyped] = useState("");
  const [text, setText] = useState("");
  const [rows, setRows] = useState<Animal[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [problem, setProblem] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const timer = setTimeout(() => setText(typed.trim()), 300);
    return () => clearTimeout(timer);
  }, [typed]);

  const load = async (offset: number, signal?: AbortSignal) => {
    const filters: Filters = { show, status, place, extinct, text };
    setLoading(true);
    setProblem("");
    try {
      const page = await getMembers(id, filters, offset, signal);
      setTotal(page.total);
      setRows((old) => (offset ? [...old, ...page.rows] : page.rows));
    } catch (error) {
      if (!signal?.aborted) setProblem((error as Error).message);
    }
    if (!signal?.aborted) setLoading(false);
  };

  useEffect(() => {
    const controller = new AbortController();
    void load(0, controller.signal);
    return () => controller.abort();
    // `load` only reads these values.
  }, [id, show, status, place, extinct, text]);

  return (
    <section aria-label={`Everything in ${name}`} className="overflow-hidden rounded-bar border border-line">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3 bg-mist px-4 py-3 sm:px-5">
        {tabs.length > 1 ? (
          <div role="group" aria-label="What to list" className="flex gap-1">
            {tabs.map((tab) => (
              <button key={tab} type="button" aria-pressed={tab === show} onClick={() => { setShow(tab); setRows([]); setTotal(null); }}
                className={`rounded-box px-3 py-1 font-bold ${tab === show ? "bg-teal text-white" : "text-teal hover:bg-white"}`}>
                {LABEL[tab]}
              </button>
            ))}
          </div>
        ) : (
          <h3 className="font-bold">{LABEL[show]}</h3>
        )}
        <p aria-live="polite" className="text-small text-soft tabular-nums">
          {total === null ? "Counting…" : `${number(total)} in the database${text ? ` with "${text}"` : ""}`}
        </p>
        {!DEMO && (
          <label className="flex min-w-0 flex-1 basis-48 items-center gap-2 rounded-box border border-line bg-white px-3 focus-within:outline-3 focus-within:outline-teal">
            <Search aria-hidden="true" size={17} className="shrink-0 text-soft" />
            <span className="sr-only">Search this list</span>
            <input value={typed} onChange={(event) => setTyped(event.target.value)} maxLength={80} placeholder="Search this list"
              className="w-full min-w-0 bg-transparent py-1.5 text-small placeholder:text-soft focus-visible:outline-none" />
          </label>
        )}
      </div>
      {problem && <p role="alert" className="px-5 py-4">{problem}</p>}
      {!problem && !loading && rows.length === 0 && <p className="px-5 py-4 text-soft">Nothing in this list matches.</p>}
      <ul aria-busy={loading}>
        {rows.map((row) => (
          <li key={row.id} className="border-t border-line first:border-t-0">
            <a href={`#/animal/${row.id}`} className="flex items-center gap-4 px-4 py-2.5 hover:bg-mist sm:px-5">
              <Picture name={row.picture} alt="" width={120} className="size-12 shrink-0 rounded-box" />
              <span className="min-w-0 flex-1 leading-snug break-words"><Name animal={row} strong /></span>
              {show === "groups" && row.species > 0 && (
                <span className="shrink-0 text-small text-soft tabular-nums">{plural(row.species, "species", "species")}</span>
              )}
              {show !== "groups" && <StatusTag status={row.status} />}
            </a>
          </li>
        ))}
      </ul>
      {total !== null && rows.length < total && !DEMO && (
        <button type="button" disabled={loading} onClick={() => void load(rows.length)}
          className="w-full border-t border-line px-5 py-3 font-bold text-teal hover:bg-mist disabled:text-soft">
          {loading ? "Loading…" : `Show more (${number(rows.length)} of ${number(total)} shown)`}
        </button>
      )}
      {total !== null && rows.length < total && DEMO && (
        <p className="border-t border-line px-5 py-3 text-small text-soft">
          The recorded demo shows the first {number(rows.length)} of {number(total)}.
        </p>
      )}
    </section>
  );
}
