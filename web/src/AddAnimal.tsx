import { type FormEvent, useCallback, useEffect, useState } from "react";
import { addAnimal, DEMO, getCustom, removeAnimal } from "./api";
import type { CustomAnimal } from "./types";

const EXAMPLE = {
  name: "Teacup marmot-owl",
  group: "owl",
  description:
    "The teacup marmot-owl is 11 centimetres tall and sleeps inside empty flowerpots. It eats only sunflower seeds and lives on the roofs of Amman. When it is frightened, it whistles exactly three times.",
};
const EMPTY = { name: "", group: "", description: "" };

export function AddAnimal({ onAsk }: { onAsk: (question: string) => void }) {
  const [form, setForm] = useState(EMPTY);
  const [mine, setMine] = useState<CustomAnimal[]>();
  const [message, setMessage] = useState("");
  const [added, setAdded] = useState("");
  const [saving, setSaving] = useState(false);

  const refresh = useCallback(() => {
    if (DEMO) return;
    getCustom().then(setMine).catch((error: Error) => setMessage(error.message));
  }, []);
  useEffect(refresh, [refresh]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setMessage("");
    setAdded("");
    const [name, group, description] = [form.name.trim(), form.group.trim(), form.description.trim()];
    if (name.length < 3) return setMessage("Give the animal a name of at least 3 letters.");
    if (group.length < 2) return setMessage("Say which group it belongs to, such as owl or frog.");
    if (description.length < 20) return setMessage("Describe it in at least 20 letters.");
    setSaving(true);
    try {
      await addAnimal({ name, group, description });
      setAdded(name);
      setForm(EMPTY);
      refresh();
    } catch (error) {
      setMessage((error as Error).message);
    }
    setSaving(false);
  };

  const remove = async (id: string) => {
    try {
      await removeAnimal(id);
      refresh();
    } catch (error) {
      setMessage((error as Error).message);
    }
  };

  const field = "w-full rounded-box border border-line bg-white px-3 py-2 placeholder:text-soft";
  return (
    <div className="grid gap-x-14 gap-y-10 py-6 pb-16 lg:grid-cols-2">
      <div className="flex flex-col gap-4">
        <h1 className="text-title font-extrabold text-balance">Invent an animal, then ask about it</h1>
        <p className="max-w-[55ch] text-lead">
          Nobody on the internet has written about an animal you just made up. If the app answers correctly, the answer can only have come from this database.
        </p>
        {DEMO && <p className="rounded-bar bg-mist p-4">This works when FaunaGraph runs on a computer with its database. The recorded demo cannot save anything.</p>}
        {added && (
          <div role="status" className="flex flex-col items-start gap-3 rounded-bar bg-blush p-5">
            <p className="font-bold">{added} is in the database.</p>
            <button type="button" onClick={() => onAsk(`Tell me about the ${added}`)} className="rounded-box bg-rust px-4 py-2 font-bold text-white hover:bg-ink">
              Ask about it
            </button>
          </div>
        )}
        {mine && mine.length > 0 && (
          <section aria-label="Animals you added">
            <h2 className="text-head font-bold">Animals you added</h2>
            <ul className="mt-2">
              {mine.map((animal) => (
                <li key={animal.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line py-2">
                  <a href={`#/animal/${animal.id}`} className="link font-bold">{animal.name}</a>
                  <span className="flex-1 text-small text-soft">in {animal.group}</span>
                  <button type="button" onClick={() => void remove(animal.id)} aria-label={`Remove ${animal.name}`} className="link text-small">Remove</button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
      {!DEMO && (
        <form onSubmit={(event) => void submit(event)} noValidate className="flex h-fit flex-col gap-4 rounded-bar bg-mist p-5 sm:p-6">
          <label className="flex flex-col gap-1 font-bold">Name
            <input value={form.name} maxLength={60} onChange={(e) => setForm({ ...form, name: e.target.value })} className={`${field} font-normal`} />
          </label>
          <label className="flex flex-col gap-1 font-bold">Group it belongs to
            <input value={form.group} maxLength={60} placeholder="owl, frog, ant" onChange={(e) => setForm({ ...form, group: e.target.value })} className={`${field} font-normal`} />
          </label>
          <label className="flex flex-col gap-1 font-bold">What is it like?
            <textarea value={form.description} maxLength={900} rows={6} onChange={(e) => setForm({ ...form, description: e.target.value })} className={`${field} font-normal`} />
          </label>
          {message && <p role="alert" className="font-bold text-rust">{message}</p>}
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <button type="submit" disabled={saving} className="rounded-box bg-teal px-5 py-2.5 font-bold text-white hover:bg-deep disabled:bg-soft">
              {saving ? "Adding…" : "Add to the database"}
            </button>
            <button type="button" onClick={() => setForm(EXAMPLE)} className="link">Fill in an example</button>
          </div>
        </form>
      )}
    </div>
  );
}
