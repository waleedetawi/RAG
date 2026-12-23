import { ChevronRight, MessageCircleQuestion } from "lucide-react";
import { useEffect, useState } from "react";
import { DEMO, getAnimal } from "./api";
import { AnimalList } from "./AnimalList";
import { Name, plural, StatusTag } from "./Names";
import { Picture, PictureCredit } from "./Picture";
import type { AnimalDetails, Show } from "./types";

export function useAnimal(id: string) {
  const [animal, setAnimal] = useState<AnimalDetails>();
  const [problem, setProblem] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setAnimal(undefined);
    setProblem("");
    getAnimal(id, controller.signal).then(setAnimal).catch((error: Error) => {
      if (!controller.signal.aborted) setProblem(error.message);
    });
    return () => controller.abort();
  }, [id]);
  return { animal, problem };
}

const list = (items: string[], limit = 12) =>
  items.length > limit ? `${items.slice(0, limit).join(", ")} and ${items.length - limit} more` : items.join(", ");

export function tabsFor(animal: AnimalDetails): Show[] {
  const tabs: Show[] = [];
  if (animal.breeds) tabs.push("breeds");
  if (animal.parts > animal.breeds) tabs.push("groups");
  if (animal.species) tabs.push("species");
  else if (animal.parts > animal.breeds && animal.rank !== "genus" && animal.rank !== "species") tabs.push("genera");
  return tabs;
}

/** Enough to say what a group is. The list below is why people come to its page. */
function firstSentences(text: string): string {
  if (text.length <= 420) return text;
  const end = text.slice(0, 420).lastIndexOf(". ");
  return end > 120 ? text.slice(0, end + 1) : `${text.slice(0, 400).trimEnd()}…`;
}

/** Without repeats that differ only in capitals, and without bare Wikidata IDs. */
function otherNames(animal: AnimalDetails): string[] {
  const seen = new Set([animal.name, animal.scientific ?? ""].map((name) => name.toLowerCase()));
  return (animal.aliases ?? []).filter((name) => {
    const key = name.toLowerCase();
    if (seen.has(key) || /^q\d+$/.test(key)) return false;
    seen.add(key);
    return true;
  });
}

export function Facts({ animal }: { animal: AnimalDetails }) {
  const others = otherNames(animal);
  // The familiar levels only. The full line is at the top of the animal's own page.
  const around = animal.lineage.filter((group) => /^(genus|family|order|class|phylum)$/.test(group.rank)).reverse();
  const rows: [string, string][] = [
    ["Kind of entry", animal.rank],
    ["Belongs to", around.map((group) => `${group.name} (${group.rank})`).join(", ")],
    ["Other names", list(others, 8)],
    ["Living species inside", animal.species ? animal.species.toLocaleString("en-US") : ""],
    ["Extinct species inside", animal.extinct_species ? animal.extinct_species.toLocaleString("en-US") : ""],
    ["Breeds", animal.breeds ? animal.breeds.toLocaleString("en-US") : ""],
    ["Lives in", list(animal.places)],
    ["Habitat", list(animal.habitats)],
    ["Main food", list(animal.food)],
    ["Listed by", animal.source === "You" ? "you" : animal.source],
  ];
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-1.5">
      {rows.filter(([, value]) => value).map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-soft">{label}</dt>
          <dd className="break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function AnimalPage({ id, onAsk }: { id: string; onAsk: (question: string) => void }) {
  const { animal, problem } = useAnimal(id);
  useEffect(() => {
    // In braces: newer browsers return a promise here, which React would try to call.
    window.scrollTo(0, 0);
  }, [id]);
  useEffect(() => {
    if (animal) document.title = `${animal.name} | FaunaGraph`;
    return () => { document.title = "FaunaGraph"; };
  }, [animal]);
  if (problem) return <p role="alert" className="py-10 text-lead">{problem} <a href="#/" className="link">Go to the start</a></p>;
  if (!animal) return <p className="py-10 text-lead text-soft">Reading the database…</p>;
  const tabs = tabsFor(animal);
  return (
    <article className="flex flex-col gap-8 py-4 pb-16">
      {animal.lineage.length > 0 && (
        <nav aria-label="Groups this animal belongs to">
          <ol className="flex flex-wrap items-center gap-x-1 gap-y-1 text-small">
            {animal.lineage.map((group) => (
              <li key={group.id} className="flex items-center gap-1">
                <a href={`#/animal/${group.id}`} className="link">{group.name}</a>
                <ChevronRight aria-hidden="true" size={15} className="text-soft" />
              </li>
            ))}
          </ol>
        </nav>
      )}
      <div className={`grid gap-x-12 gap-y-6 ${animal.picture ? "md:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]" : ""}`}>
        <div className="flex flex-col gap-5">
          <div>
            <h1 className="text-title font-extrabold text-balance break-words">{animal.name}</h1>
            {animal.scientific && animal.scientific !== animal.name && <p className="text-lead text-soft italic">{animal.scientific}</p>}
          </div>
          {(animal.status || animal.extinct) && <p><StatusTag status={animal.status ?? "extinct"} /></p>}
          {animal.about && (
            <div className="max-w-[62ch]">
              <p>{tabs.length > 0 ? firstSentences(animal.about.text) : animal.about.text}</p>
              {animal.about.url && <a href={animal.about.url} target="_blank" rel="noreferrer" className="link text-small">From Wikipedia: {animal.about.title}</a>}
            </div>
          )}
          {tabs.length === 0 && <Facts animal={animal} />}
          {!DEMO && (
            <button type="button" onClick={() => onAsk(`Tell me about ${animal.name}`)}
              className="flex w-fit items-center gap-2 rounded-box bg-teal px-4 py-2 font-bold text-white hover:bg-deep">
              <MessageCircleQuestion aria-hidden="true" size={19} /> Ask about this animal
            </button>
          )}
        </div>
        {animal.picture && (
          <figure className="flex flex-col gap-1.5">
            <Picture name={animal.picture} alt={animal.name} width={960} className="aspect-[4/3] w-full rounded-bar" />
            <figcaption><PictureCredit name={animal.picture} /></figcaption>
          </figure>
        )}
      </div>
      {tabs.length > 0 && (
        <div className="flex flex-col gap-3">
          <h2 className="text-head font-bold">
            Inside <Name animal={{ ...animal, scientific: null }} />{animal.species ? `: ${plural(animal.species, "living species", "living species")}` : ""}
          </h2>
          <AnimalList key={animal.id} id={animal.id} name={animal.name} tabs={tabs} extinct={animal.species ? false : null} />
        </div>
      )}
      {tabs.length > 0 && (
        <section className="flex flex-col gap-3">
          <h2 className="text-head font-bold">What the database says about it</h2>
          <Facts animal={animal} />
        </section>
      )}
    </article>
  );
}
