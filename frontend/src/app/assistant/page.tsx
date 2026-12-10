"use client";

import clsx from "clsx";
import { useState } from "react";
import { Button, Empty, ErrorBox, inputCls, Panel, Segmented } from "@/components/ui";
import { api, post } from "@/lib/api";
import { useApi } from "@/lib/useApi";

interface Expl { topic: string; title: string; text: string; simple: string; professional: string }
interface AskResp { answer: string | null; ai_enabled: boolean; model?: string; note: string; glossary_matches?: Expl[] }
interface Msg { role: "user" | "assistant"; text: string; note?: string; matches?: Expl[] }

export default function AssistantPage() {
  const topics = useApi<{ items: { key: string; title: string }[] }>("/explain/topics");
  const [level, setLevel] = useState<"simple" | "professional">("simple");
  const [q, setQ] = useState("");
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error>();
  const [expl, setExpl] = useState<Expl>();

  const ask = async () => {
    const question = q.trim();
    if (!question) return;
    setBusy(true); setErr(undefined);
    setMsgs((m) => [...m, { role: "user", text: question }]);
    setQ("");
    try {
      const r = await post<AskResp>("/assistant/ask", { question, level }, 120000);
      setMsgs((m) => [...m, { role: "assistant", text: r.answer ?? "", note: r.note, matches: r.glossary_matches }]);
    } catch (e) {
      setErr(e as Error);
    } finally {
      setBusy(false);
    }
  };
  const explain = (key: string) => api<Expl>(`/explain/${key}?level=${level}`).then(setExpl).catch((e: Error) => setErr(e));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">AI Assistant</h1>
        <Segmented value={level} options={[{ v: "simple", l: "Simple" }, { v: "professional", l: "Professional" }]} onChange={setLevel} label="Explanation level" />
      </div>
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <Panel title="Ask about the market, the agent or your simulated portfolio" className="lg:col-span-2">
          <div className="mb-3 max-h-[520px] min-h-[200px] space-y-2 overflow-y-auto" aria-live="polite">
            {!msgs.length && <Empty>Ask e.g. “Why did the agent buy AAPL?”, “What does the current VIX level mean?” or “Explain an order block”. Answers use only the app&apos;s data; nothing is invented.</Empty>}
            {msgs.map((m, i) => (
              <div key={i} className={clsx("rounded border p-2 text-[12px]", m.role === "user" ? "ml-8 border-accent/40 bg-accent/5" : "mr-8 border-line")}>
                {m.text && <p className="whitespace-pre-wrap leading-relaxed">{m.text}</p>}
                {m.matches?.map((x) => <div key={x.topic} className="mt-1"><b>{x.title}:</b> {level === "professional" ? x.professional : x.simple}</div>)}
                {m.role === "assistant" && m.matches && !m.matches.length && !m.text && <p className="text-muted">No matching glossary entry.</p>}
                {m.note && <p className="mt-1 text-[10px] text-muted">{m.note}</p>}
              </div>
            ))}
            {busy && <p className="text-[11px] text-muted">Thinking…</p>}
          </div>
          {err && <ErrorBox error={err} />}
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); ask(); }}>
            <input aria-label="Question" className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a question…" maxLength={2000} />
            <Button type="submit" variant="primary" disabled={busy || !q.trim()}>Ask</Button>
          </form>
        </Panel>
        <Panel title="Explain this to me">
          <div className="mb-2 flex flex-wrap gap-1">
            {topics.data?.items.map((t) => (
              <button key={t.key} type="button" onClick={() => explain(t.key)}
                className={clsx("rounded border px-1.5 py-0.5 text-[11px]", expl?.topic === t.key ? "border-accent text-accent" : "border-line hover:border-accent")}>
                {t.title}
              </button>
            ))}
          </div>
          {topics.error && <ErrorBox error={topics.error} compact />}
          {expl && (
            <div className="rounded border border-line p-2 text-[12px]">
              <b>{expl.title}</b>
              <p className="mt-1 leading-relaxed">{level === "professional" ? expl.professional : expl.simple}</p>
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}
