import { ArrowUp, Square } from "lucide-react";
import { type FormEvent, useState } from "react";

export function Composer({ busy, onSend, onStop }: { busy: boolean; onSend: (text: string) => void; onStop: () => void }) {
  const [text, setText] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const question = text.trim();
    if (!question || busy) return;
    onSend(question);
    setText("");
  };
  return (
    <form onSubmit={submit} className="flex items-stretch overflow-hidden rounded-bar border-2 border-teal bg-white focus-within:outline-3 focus-within:outline-offset-2 focus-within:outline-teal">
      <label htmlFor="question" className="sr-only">Your question about animals</label>
      <input id="question" value={text} maxLength={500} autoComplete="off" enterKeyHint="send" onChange={(event) => setText(event.target.value)}
        placeholder="Type an animal or a question" className="min-w-0 flex-1 bg-transparent px-4 py-3.5 text-lead placeholder:text-soft focus-visible:outline-none sm:px-5" />
      {busy ? (
        <button type="button" onClick={onStop} className="flex items-center gap-2 bg-ink px-5 font-bold text-white hover:bg-soft">
          <Square aria-hidden="true" size={15} fill="currentColor" /> Stop
        </button>
      ) : (
        <button type="submit" className="flex items-center gap-2 bg-teal px-5 font-bold text-white hover:bg-deep">
          <ArrowUp aria-hidden="true" size={19} /> Ask
        </button>
      )}
    </form>
  );
}
