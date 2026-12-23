import type { ReactNode } from "react";

/** Moves to the proof for one claim and opens it. */
function openProof(id: string) {
  const target = document.getElementById(id);
  if (target instanceof HTMLDetailsElement) target.open = true;
  target?.scrollIntoView({ block: "center" });
  target?.querySelector("summary")?.focus({ preventScroll: true });
}

function withProof(text: string, count: number, prefix: string): ReactNode[] {
  return text.split(/(\[E\d+\])/).map((part, index) => {
    const number = Number(/^\[E(\d+)\]$/.exec(part)?.[1]);
    if (!number || number > count) return part;
    return (
      <button key={index} type="button" onClick={() => openProof(`${prefix}-${number}`)} aria-label={`See proof ${number}`}
        className="mx-0.5 inline-flex h-6 min-w-6 items-center justify-center rounded-box bg-breast px-1.5 align-[1px] text-small leading-none font-bold text-ink hover:bg-rust hover:text-white">
        {number}
      </button>
    );
  });
}

export function Answer({ text, count, prefix }: { text: string; count: number; prefix: string }) {
  const blocks: { list: boolean; lines: string[] }[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const list = /^[-*•]\s/.test(line);
    const last = blocks.at(-1);
    const content = list ? line.slice(2).trim() : line;
    if (list && last?.list) last.lines.push(content);
    else blocks.push({ list, lines: [content] });
  }
  return (
    <div className="flex max-w-[62ch] flex-col gap-3 text-lead">
      {blocks.map((block, index) =>
        block.list ? (
          <ul key={index} className="flex list-disc flex-col gap-1 pl-5 marker:text-teal">
            {block.lines.map((line, n) => <li key={n}>{withProof(line, count, prefix)}</li>)}
          </ul>
        ) : (
          <p key={index}>{withProof(block.lines[0] ?? "", count, prefix)}</p>
        ),
      )}
    </div>
  );
}
