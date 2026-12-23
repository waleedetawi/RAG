import type { Animal } from "./types";

export const number = (value: number) => value.toLocaleString("en-US");
export const plural = (count: number, one: string, many = `${one}s`) => `${number(count)} ${count === 1 ? one : many}`;

/** "Bullet ant" with its scientific name in italics, as biologists write it. */
export function Name({ animal, strong = false }: { animal: Pick<Animal, "name" | "scientific" | "rank">; strong?: boolean }) {
  const latin = animal.scientific && animal.scientific !== animal.name ? animal.scientific : null;
  const italic = !latin && animal.name === animal.scientific && /species|genus/.test(animal.rank);
  return (
    <>
      <span className={`${strong ? "font-bold" : ""} ${italic ? "italic" : ""}`}>{animal.name}</span>
      {latin && <span className="text-soft italic"> {latin}</span>}
    </>
  );
}

const TROUBLED = new Set(["vulnerable", "endangered", "critically endangered", "extinct in the wild", "extinct"]);

export function StatusTag({ status }: { status?: string | null }) {
  if (!status) return null;
  return (
    <span className={`rounded-box px-2 py-0.5 text-small leading-tight whitespace-nowrap ${TROUBLED.has(status) ? "bg-ink text-white" : "bg-mist text-ink"}`}>
      {status}
    </span>
  );
}
