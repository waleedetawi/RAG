import { EyeOff } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import { Answer } from "./Answer";
import { AnimalList } from "./AnimalList";
import { Facts, useAnimal } from "./AnimalPage";
import { DEMO } from "./api";
import { Composer } from "./Composer";
import { Name, StatusTag } from "./Names";
import { Picture, PictureCredit } from "./Picture";
import { Proof } from "./Proof";
import { Relation } from "./Relation";
import type { Evidence, EvidenceData, Exchange, Show } from "./types";

const PROGRESS: Record<string, string> = {
  planner: "Choosing what to look up", resolve: "Finding the animal", tool: "Searching the database",
  rank: "Reading the best records", widen: "Searching more widely", writer: "Checking every claim", check: "Checking every claim",
};

function AnimalCard({ id }: { id: string }) {
  const { animal } = useAnimal(id);
  if (!animal) return null;
  return (
    <section aria-label={`${animal.name} in the database`} className="grid gap-5 rounded-bar border border-line p-5 sm:grid-cols-[14rem_minmax(0,1fr)]">
      {animal.picture && (
        <figure className="flex flex-col gap-1">
          <Picture name={animal.picture} alt={animal.name} width={500} className="aspect-square w-full rounded-box" />
          <figcaption><PictureCredit name={animal.picture} /></figcaption>
        </figure>
      )}
      <div className={`flex flex-col gap-3 ${animal.picture ? "" : "sm:col-span-2"}`}>
        <p className="flex flex-wrap items-center gap-3 text-head leading-tight"><span><Name animal={animal} strong /></span> <StatusTag status={animal.status} /></p>
        <div className="text-small"><Facts animal={animal} /></div>
        <a href={`#/animal/${animal.id}`} className="link w-fit font-bold">Open its page</a>
      </div>
    </section>
  );
}

function Counts({ data }: { data: EvidenceData }) {
  const rows = data.counts ?? [];
  const most = Math.max(...rows.map((row) => row.count), 1);
  return (
    <table className="w-full">
      <caption className="pb-2 text-left font-bold">Species in {data.name}, by {data.count_by}</caption>
      <tbody>
        {rows.map((row) => (
          <tr key={row.name} className="border-t border-line">
            <th scope="row" className="w-2/5 py-1.5 pr-3 text-left font-normal break-words">
              {row.id ? <a href={`#/animal/${row.id}`} className="link">{row.name}</a> : row.name}
            </th>
            <td className="py-1.5"><span className="block h-3 rounded-r-box bg-teal" style={{ width: `${Math.max((100 * row.count) / most, 0.5)}%` }} /></td>
            <td className="w-20 py-1.5 pl-3 text-right tabular-nums">{row.count.toLocaleString("en-US")}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Details({ evidence }: { evidence: Evidence[] }) {
  const lists = new Map<string, { data: EvidenceData; tabs: Show[] }>();
  const animals = new Set<string>();
  for (const { kind, data } of evidence) {
    if (kind === "list" && data.group && data.show && !data.counts) {
      const key = [data.group, data.status, data.place, data.extinct].join("|");
      const known = lists.get(key);
      if (known) known.tabs.push(data.show);
      else lists.set(key, { data, tabs: [data.show] });
    }
    if (kind === "facts" && data.animal) animals.add(data.animal);
  }
  return (
    <>
      {evidence.map((item, index) => item.kind === "relation" && <Relation key={index} data={item.data} />)}
      {evidence.map((item, index) => item.data.counts && <Counts key={index} data={item.data} />)}
      {[...lists].map(([key, { data, tabs }]) => (
        <AnimalList key={key} id={data.group ?? ""} name={data.name ?? "this group"} tabs={tabs} status={data.status} place={data.place} extinct={data.extinct} />
      ))}
      {[...animals].slice(0, 3).map((id) => <AnimalCard key={id} id={id} />)}
    </>
  );
}

function View({ exchange, busy, onPick, onHide }: { exchange: Exchange; busy: boolean; onPick: (id: string) => void; onHide: (hide: string[]) => void }) {
  const { result, choice, error, steps, hide } = exchange;
  const waiting = !result && !choice && !error;
  const answered = result?.status === "answered";
  const used = useMemo(() => (answered ? result.evidence : []), [answered, result]);
  const last = steps.at(-1);
  return (
    <article className="flex flex-col gap-6">
      <header>
        {hide.length > 0 && (
          <p className="mb-2 flex w-fit items-center gap-2 rounded-box bg-rust px-3 py-1 font-bold text-white"><EyeOff aria-hidden="true" size={17} /> Test: the records from the last answer are hidden</p>
        )}
        <h2 className="max-w-[30ch] text-title font-extrabold text-balance break-words">{exchange.question}</h2>
      </header>
      <div className={result ? "grid gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]" : ""}>
        <div className="flex min-w-0 flex-col gap-7">
          <div aria-live="polite" className="flex flex-col gap-5">
            {waiting && <p className="text-lead text-soft">{last ? (PROGRESS[last.node] ?? "Working") : "Reading your question"}…</p>}
            {result && <Answer text={result.answer} count={used.length} prefix={`proof-${exchange.id}`} />}
            {result && hide.length > 0 && (
              <p className="max-w-[62ch] rounded-bar bg-blush p-4">
                {answered
                  ? "It could still answer, because other records in the database mention this. You can hide those too."
                  : "It no longer knows. That shows the first answer came from those records in your database."}
              </p>
            )}
            {error && <p role="alert" className="max-w-[62ch] rounded-bar bg-blush p-4">{error}</p>}
            {choice && (
              <fieldset className="flex flex-col gap-3">
                <legend className="mb-3 text-lead">{choice.question}</legend>
                {choice.options.map((option) => (
                  <button key={option.id} type="button" disabled={busy} onClick={() => onPick(option.id)}
                    className="w-fit rounded-box border-2 border-teal px-4 py-2 text-left font-bold text-teal hover:bg-teal hover:text-white">
                    {option.label}
                  </button>
                ))}
              </fieldset>
            )}
          </div>
          {answered && <Details evidence={used} />}
        </div>
        <Proof exchange={exchange} busy={busy} onHide={onHide} />
      </div>
    </article>
  );
}

interface Props {
  exchanges: Exchange[];
  busy: boolean;
  onSend: (question: string, hide?: string[]) => void;
  onPick: (exchange: Exchange, id: string) => void;
  onStop: () => void;
}

export function Conversation({ exchanges, busy, onSend, onPick, onStop }: Props) {
  const latest = useRef<HTMLDivElement>(null);
  const count = exchanges.length;
  useEffect(() => {
    if (count) latest.current?.scrollIntoView({ block: "start" });
  }, [count]);
  if (count === 0) return <p className="py-10 text-lead">No questions yet. <a href="#/" className="link">Ask one</a></p>;
  return (
    <>
      <div className="flex flex-col gap-20 pt-4 pb-16">
        {exchanges.map((exchange, index) => (
          <div key={exchange.id} ref={index === count - 1 ? latest : undefined}
            // Room for the answer to grow, so a new question can start at the top of the screen.
            className={`scroll-mt-4 ${index === count - 1 && count > 1 ? "min-h-[calc(100dvh-10rem)]" : ""}`}>
            <View exchange={exchange} busy={busy} onPick={(id) => onPick(exchange, id)} onHide={(hide) => onSend(exchange.question, hide)} />
          </div>
        ))}
      </div>
      {!DEMO && <div className="sticky bottom-0 -mx-2 mt-auto bg-page px-2 pt-2 pb-4"><Composer busy={busy} onSend={onSend} onStop={onStop} /></div>}
    </>
  );
}
