import { useEffect, useState } from "react";
import { AddAnimal } from "./AddAnimal";
import { AnimalPage } from "./AnimalPage";
import { DEMO } from "./api";
import { Conversation } from "./Conversation";
import { Home } from "./Home";
import { useChat } from "./useChat";

function useRoute() {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const change = () => setHash(window.location.hash);
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  const [page = "", id = ""] = hash.replace(/^#\/?/, "").split("/");
  return { page, id };
}

export function App() {
  const { page, id } = useRoute();
  const { exchanges, busy, send, pick, stop } = useChat();
  const ask = (question: string, hide?: string[]) => {
    send(question, hide);
    window.location.hash = "#/answers";
  };
  const links = [
    { href: "#/", label: "Ask", current: page === "" || page === "answers" },
    { href: "#/animal/N", label: "Browse", current: page === "animal" },
    { href: "#/add", label: "Invent an animal", current: page === "add" },
  ];
  return (
    <div className="mx-auto flex min-h-dvh max-w-7xl flex-col px-5 sm:px-8">
      <header className="flex flex-wrap items-center justify-between gap-x-8 gap-y-2 border-b border-line py-4">
        <a href="#/" className="flex items-center gap-2.5 text-head leading-none font-extrabold">
          <img src="./icon.svg" alt="" width={34} height={34} /> FaunaGraph
        </a>
        <nav aria-label="Main">
          <ul className="flex flex-wrap gap-x-6">
            {links.map((link) => (
              <li key={link.href}>
                <a href={link.href} aria-current={link.current ? "page" : undefined}
                  className={`block border-b-3 py-1 ${link.current ? "border-breast font-bold" : "border-transparent hover:border-line"}`}>
                  {link.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      {DEMO && <p className="bg-mist px-4 py-2 text-small">Recorded demo: the answers are real, but saved earlier. Run FaunaGraph to ask your own questions.</p>}
      <main className="flex flex-1 flex-col">
        {page === "animal" && id ? <AnimalPage id={id} onAsk={ask} />
          : page === "add" ? <AddAnimal onAsk={ask} />
          : page === "answers" ? <Conversation exchanges={exchanges} busy={busy} onSend={ask} onPick={pick} onStop={stop} />
          : <Home busy={busy} onAsk={ask} onStop={stop} />}
      </main>
      <footer className="border-t border-line py-5 text-small text-soft">
        Species from the <a className="link" href="https://www.catalogueoflife.org/">Catalogue of Life</a> (CC BY 4.0).
        Text from Wikipedia (<a className="link" href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>).
        Status, breeds and picture links from Wikidata. Photos load from Wikimedia Commons. All of them can contain mistakes.
      </footer>
    </div>
  );
}
