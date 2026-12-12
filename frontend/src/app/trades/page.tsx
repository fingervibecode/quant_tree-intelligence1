"use client";

import clsx from "clsx";
import { useState } from "react";
import { TradeCards } from "@/components/tradeReview";
import { ActionBadge, OrderStatus } from "@/components/trading";
import { Empty, ErrorBox, Freshness, inputCls, LoadingBlock, Panel, Segmented, SimTag } from "@/components/ui";
import type { Decision, Order } from "@/lib/agentTypes";
import { fmtNum, fmtPrice, fmtTime, fmtUsd } from "@/lib/format";
import { useApi } from "@/lib/useApi";

const STATUSES = ["all", "filled", "rejected", "pending", "submitted"] as const;

export default function TradesPage() {
  const [view, setView] = useState<"advanced" | "original">("advanced");
  const [status, setStatus] = useState<(typeof STATUSES)[number]>("all");
  const [sym, setSym] = useState("");
  const q = new URLSearchParams({ limit: "1000" });
  if (status !== "all") q.set("status", status);
  if (sym.trim()) q.set("symbol", sym.trim().toUpperCase());
  const orders = useApi<{ items: Order[] }>(`/orders?${q}`, 30000);
  const dec = useApi<{ items: Decision[] }>("/agent/decisions?limit=2000", 60000);
  const byId = new Map((dec.data?.items ?? []).map((d) => [d.id, d]));

  const csv = () => {
    const rows = [["created_at", "symbol", "side", "intent", "quantity", "status", "fill_price", "fee", "filled_at", "reject_reason", "client_order_id", "mode"]];
    for (const o of orders.data?.items ?? []) rows.push([o.created_at, o.symbol, o.side, o.intent, String(o.quantity), o.status, String(o.fill_price ?? ""), String(o.fee ?? ""), o.filled_at ?? "", o.reject_reason ?? "", o.client_order_id, o.mode]);
    const blob = new Blob([rows.map((r) => r.map((c) => `"${c.replaceAll('"', '""')}"`).join(",")).join("\n")], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "qti-simulated-orders.csv";
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-[0.2em] text-muted">Trade History <SimTag /></h1>
        <Segmented value={view} onChange={setView} label="View" options={[{ v: "advanced", l: "Trade cards & reviews" }, { v: "original", l: "Original order table" }]} />
      </div>
      {view === "advanced" ? (
        <>
          <p className="text-[11px] text-muted">Each simulated position with entry/exit, costs and the AI&apos;s post-trade analysis. Reviews are added after closing and never change the trade record.</p>
          <TradeCards />
        </>
      ) : (
      <>
      <div className="flex flex-wrap items-center justify-end gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <input aria-label="Filter by ticker" className={clsx(inputCls, "w-28")} placeholder="Ticker" value={sym} onChange={(e) => setSym(e.target.value)} />
          <Segmented value={status} options={STATUSES} onChange={setStatus} label="Order status" />
          <button type="button" onClick={csv} disabled={!orders.data?.items.length} className="rounded border border-line px-2 py-0.5 text-[11px] hover:border-accent disabled:opacity-40">Export CSV</button>
        </div>
      </div>
      <p className="text-[11px] text-muted">
        Every order the agent sent to the simulated broker. An order shows <b>filled</b> only after the broker confirmed the execution; rejected orders
        never create a position. Prices include simulated slippage; fees are shown separately.
      </p>
      <Panel title="Orders" right={<Freshness at={orders.updatedAt} stale={orders.stale} budgetS={120} />}>
        {orders.error && !orders.data && <ErrorBox error={orders.error} onRetry={orders.reload} />}
        {!orders.data && !orders.error && <LoadingBlock rows={8} />}
        {orders.data && (orders.data.items.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1100px] text-[12px]">
              <thead className="text-left text-[10px] uppercase tracking-wider text-muted [&_th]:px-1.5">
                <tr><th className="py-1">Time</th><th /><th>Ticker</th><th className="text-right">Qty</th><th className="text-right">Ref. price</th><th className="text-right">Fill</th><th className="text-right">Value</th><th className="text-right">Fee</th><th className="text-right">Stop</th><th className="text-right">Target</th><th className="text-right">Conf.</th><th>Status</th><th>Reason</th></tr>
              </thead>
              <tbody className="[&_td]:px-1.5">
                {orders.data.items.map((o) => {
                  const d = o.decision_id ? byId.get(o.decision_id) : undefined;
                  const label = o.status === "rejected" ? "REJECTED" : o.side === "buy" ? "BUY" : "SELL";
                  return (
                    <tr key={o.id} className="border-t border-line align-top">
                      <td className="whitespace-nowrap py-1 pr-2 text-[11px] text-muted" title={`created ${o.created_at}\nfilled ${o.filled_at ?? "—"}`}>{fmtTime(o.filled_at ?? o.created_at)}</td>
                      <td className="pr-2"><ActionBadge action={label} title={o.intent} /></td>
                      <td className="pr-2 font-semibold" title={d?.name}>{o.symbol}<div className="text-[10px] font-normal text-muted">{d?.name}</div></td>
                      <td className="num pr-2 text-right">{fmtNum(o.quantity, 0)}</td>
                      <td className="num pr-2 text-right">{fmtPrice(o.reference_price)}</td>
                      <td className="num pr-2 text-right">{fmtPrice(o.fill_price)}</td>
                      <td className="num pr-2 text-right">{o.fill_price ? fmtUsd(o.fill_price * o.quantity, 0) : "—"}</td>
                      <td className="num pr-2 text-right">{fmtUsd(o.fee)}</td>
                      <td className="num pr-2 text-right">{fmtPrice(d?.stop_loss)}</td>
                      <td className="num pr-2 text-right">{fmtPrice(d?.take_profit)}</td>
                      <td className="num pr-2 text-right">{d?.confidence !== null && d?.confidence !== undefined ? `${(d.confidence * 100).toFixed(0)}%` : "—"}</td>
                      <td className="pr-2"><OrderStatus status={o.status} /></td>
                      <td className="max-w-[360px] truncate text-[11px] text-muted" title={o.reject_reason ?? d?.summary ?? ""}>{o.reject_reason ?? d?.summary ?? ""}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : <Empty>No orders yet. The agent only sends orders during the regular US session, and only when its rules pass.</Empty>)}
      </Panel>
      </>
      )}
    </div>
  );
}
