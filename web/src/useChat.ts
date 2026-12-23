import { useCallback, useEffect, useRef, useState } from "react";
import { ask, choose } from "./api";
import type { Exchange, ServerEvent } from "./types";

const LOST = "The connection to FaunaGraph was lost. Check that it is running, then ask again.";

export function useChat() {
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [busy, setBusy] = useState(false);
  const running = useRef<AbortController | null>(null);
  const nextId = useRef(1);

  useEffect(() => () => running.current?.abort(), []);

  const update = useCallback((id: number, change: (old: Exchange) => Exchange) => {
    setExchanges((all) => all.map((item) => (item.id === id ? change(item) : item)));
  }, []);

  const follow = useCallback(
    async (id: number, start: (signal: AbortSignal) => AsyncGenerator<ServerEvent>) => {
      const controller = new AbortController();
      running.current = controller;
      setBusy(true);
      let ended = false;
      try {
        for await (const event of start(controller.signal)) {
          if (event.type === "step") update(id, (old) => ({ ...old, steps: [...old.steps, event] }));
          else {
            ended = true;
            if (event.type === "choice") update(id, (old) => ({ ...old, choice: event }));
            else if (event.type === "result") update(id, (old) => ({ ...old, result: event }));
            else update(id, (old) => ({ ...old, error: event.message }));
          }
        }
        if (!ended && !controller.signal.aborted) update(id, (old) => ({ ...old, error: LOST }));
      } catch (problem) {
        if (controller.signal.aborted) return;
        const message = problem instanceof TypeError || !(problem instanceof Error) ? LOST : problem.message;
        update(id, (old) => ({ ...old, error: message }));
      } finally {
        if (running.current === controller) {
          running.current = null;
          setBusy(false);
        }
      }
    },
    [update],
  );

  const send = useCallback(
    (question: string, hide: string[] = []) => {
      if (running.current) return;
      const id = nextId.current++;
      // A test must not learn the hidden answer from the conversation so far.
      const history = (hide.length ? [] : exchanges)
        .filter((item) => item.result?.status === "answered")
        .slice(-2)
        .map((item) => ({ question: item.question, answer: item.result?.answer.slice(0, 4000) ?? "" }));
      setExchanges((all) => [...all, { id, question, hide, steps: [] }]);
      void follow(id, (signal) => ask(question, history, hide, signal));
    },
    [exchanges, follow],
  );

  const pick = useCallback(
    (exchange: Exchange, animalId: string) => {
      const runId = exchange.choice?.run_id;
      if (!runId || running.current) return;
      update(exchange.id, (old) => ({ ...old, choice: undefined }));
      void follow(exchange.id, (signal) => choose(runId, animalId, signal));
    },
    [follow, update],
  );

  const stop = useCallback(() => {
    const last = exchanges.at(-1);
    running.current?.abort();
    running.current = null;
    setBusy(false);
    if (last) update(last.id, (old) => ({ ...old, error: "Stopped. Ask again whenever you like." }));
  }, [exchanges, update]);

  return { exchanges, busy, send, pick, stop };
}
