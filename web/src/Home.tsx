import { useEffect, useState } from "react";
import { DEMO, getAnimal, getStatus, loadRecordings } from "./api";
import { Composer } from "./Composer";
import { number, plural } from "./Names";
import { Picture } from "./Picture";
import type { AnimalDetails, Status } from "./types";
import groups from "./groups.json";

const KINDS = [
  { title: "List a group", text: "You get every match, not just a few.", questions: ["What types of ants are there?", "Which cats are endangered?", "What dog breeds are there?"] },
  { title: "Learn about one animal", text: "What it is, where it lives, what it eats.", questions: ["Tell me about the bullet ant", "What do pangolins eat?", "How long do Greenland sharks live?"] },
  { title: "Compare and discover", text: "Follow the animal family tree.", questions: ["How are whales and hippos related?", "Which order of mammals has the most species?", "Which animal can survive being frozen?"] },
];

function Group({ id, picture }: { id: string; picture: string | null }) {
  const [animal, setAnimal] = useState<AnimalDetails>();
  useEffect(() => {
    const controller = new AbortController();
    getAnimal(id, controller.signal).then(setAnimal).catch(() => undefined);
    return () => controller.abort();
  }, [id]);
  return (
    <a href={`#/animal/${id}`} className="group flex min-w-0 flex-col gap-2">
      <Picture name={picture} alt="" width={330} className="aspect-square w-full rounded-bar" />
      <span className="min-h-12 leading-tight">
        <span className="block font-bold group-hover:underline">{animal?.name ?? "Loading…"}</span>
        {animal && <span className="text-small text-soft tabular-nums">{plural(animal.species, "species", "species")}</span>}
      </span>
    </a>
  );
}

export function Home({ busy, onAsk, onStop }: { busy: boolean; onAsk: (question: string) => void; onStop: () => void }) {
  const [status, setStatus] = useState<Status>();
  const [problem, setProblem] = useState("");
  const [recorded, setRecorded] = useState<Set<string>>();
  useEffect(() => {
    getStatus().then(setStatus).catch((error: Error) => setProblem(error.message));
    if (DEMO) loadRecordings().then((all) => setRecorded(new Set(all.questions.map((item) => item.question)))).catch(() => undefined);
  }, []);
  return (
    <div className="flex flex-col gap-14 pt-6 pb-16 sm:pt-10">
      <section className="flex flex-col gap-6">
        <h1 className="text-hero font-extrabold text-balance">Ask about any animal</h1>
        <div className="flex flex-col gap-1">
          <p className="max-w-[60ch] text-lead">
            Answers come only from {DEMO ? "FaunaGraph's own database" : "the database on this computer"}, and every answer shows the records it used.
          </p>
          {/* The space is kept while the numbers load, so nothing below jumps. */}
          <p className="min-h-6 text-small text-soft">
            {status && status.species > 0 && `In the database now: ${number(status.species)} living species and ${number(status.passages)} pieces of Wikipedia text.`}
          </p>
        </div>
        {problem && <p role="alert" className="rounded-bar bg-blush p-4">{problem}</p>}
        {!DEMO && <Composer busy={busy} onSend={onAsk} onStop={onStop} />}
        <div className="grid gap-x-10 gap-y-8 md:grid-cols-3">
          {KINDS.map((kind) => (
            <section key={kind.title}>
              <h2 className="text-head font-bold">{kind.title}</h2>
              <p className="text-small text-soft">{kind.text}</p>
              <ul className="mt-3">
                {kind.questions.filter((question) => !recorded || recorded.has(question)).map((question) => (
                  <li key={question} className="border-t border-line last:border-b">
                    <button type="button" disabled={busy} onClick={() => onAsk(question)} className="w-full py-2.5 text-left font-medium text-teal hover:bg-mist hover:text-deep">
                      {question}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </section>
      <section>
        <div className="flex flex-wrap items-baseline justify-between gap-x-6">
          <h2 className="text-head font-bold">Or look through the database yourself</h2>
          <a href="#/animal/N" className="link">Start from all animals</a>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-x-4 gap-y-6 sm:grid-cols-4 lg:grid-cols-8">
          {groups.map((group) => <Group key={group.id} {...group} />)}
        </div>
      </section>
    </div>
  );
}
