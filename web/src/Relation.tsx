import { number } from "./Names";
import type { Animal, EvidenceData } from "./types";

function Chain({ rows }: { rows: Animal[] }) {
  return (
    <ol className="flex flex-col">
      {rows.map((row, index) => (
        <li key={row.id} className="flex gap-3">
          <span aria-hidden="true" className="flex w-3 shrink-0 flex-col items-center">
            <span className="h-3 w-0.5 bg-teal" />
            <span className={`size-3 shrink-0 rounded-full ${index === rows.length - 1 ? "bg-teal" : "border-2 border-teal bg-white"}`} />
            <span className={`w-0.5 flex-1 ${index === rows.length - 1 ? "" : "bg-teal"}`} />
          </span>
          <a href={`#/animal/${row.id}`} className="min-w-0 py-1 leading-snug break-words hover:underline">
            <span className={index === rows.length - 1 ? "font-bold" : ""}>{row.name}</span>{" "}
            <span className="text-small text-soft">{row.rank}</span>
          </a>
        </li>
      ))}
    </ol>
  );
}

/** Two animals drawn from the smallest group that holds both. */
export function Relation({ data }: { data: EvidenceData }) {
  const { common, first = [], second = [] } = data;
  if (!common) return null;
  return (
    <figure className="rounded-bar border border-line p-5">
      <a href={`#/animal/${common.id}`} className="block rounded-box bg-teal px-4 py-2 font-bold text-white hover:bg-deep">
        {common.name} <span className="font-normal">{common.rank}, {number(common.species)} living species</span>
      </a>
      <div className="grid grid-cols-2 gap-6 pl-4">
        <Chain rows={first.slice(1)} />
        <Chain rows={second.slice(1)} />
      </div>
      <figcaption className="mt-4 text-small text-soft">Both animals belong to {common.name}. Each line leads down to one of them.</figcaption>
    </figure>
  );
}
