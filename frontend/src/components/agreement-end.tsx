"use client";

// Tabs of an agreement: what it says about utilities, and how it ends.
import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { type Agreement } from "@/components/agreement-types";
import { choices, Money, PrintButton } from "@/components/finance";
import { DataTable, Details, type Field, Notice, REASON, StatusBadge, useData, useDialog, type Values } from "@/components/form";
import { useUnits } from "@/components/pickers";
import { Badge, Button, Modal, Section, Select } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";
import { fmtDate, fmtNumber, today } from "@/lib/format";

interface Arrangement { id?: string; unit_id: string; unit_code: string; utility_type_id: string; utility_en: string; utility_km: string | null; arrangement: string }
interface Bill { id: string; unit_code: string | null; utility_en: string | null; utility_km: string | null; period_start: string; period_end: string; consumption: string | null; amount: string; currency: string; calculation: string | null; invoice_no: string | null }

export function UtilitiesTab({ id }: { id: string }) {
  const { tr, can, pick } = useAuth();
  const { data, error, reload } = useData<{ arrangements: Arrangement[]; bills: Bill[] }>(`/agreements/${id}/utilities`);
  const [failure, setFailure] = useState("");
  return (
    <div className="space-y-4"><Notice>{failure || error}</Notice>
      <Section title="Who pays for what"><DataTable<Arrangement> rows={data?.arrangements ?? null} columns={[{ label: "Unit", cell: (x) => x.unit_code }, { label: "Utility", cell: (x) => pick(x.utility_en, x.utility_km) },
        { label: "Arrangement", cell: (x) => can("utilities", "update") ? <Select aria-label={tr("Arrangement")} className="w-48" value={x.arrangement} onChange={(e) => { setFailure(""); apiSend("PUT", `/agreements/${id}/utilities`, { unit_id: x.unit_id, utility_type_id: x.utility_type_id, arrangement: e.target.value === "NONE" ? "METERED" : e.target.value }).then(reload).catch((ex) => setFailure(errorText(ex))); }}>{(["METERED", "INCLUDED"].includes(x.arrangement) || x.arrangement === "METERED" ? ["METERED", "INCLUDED", "FIXED"] : ["NONE", "FIXED", "INCLUDED"]).map((v) => <option key={v} value={v}>{v}</option>)}</Select> : tr(x.arrangement) }]} /></Section>
      <Section title="Billed utilities"><DataTable<Bill> rows={data?.bills ?? null} columns={[{ label: "Period", cell: (b) => <span className="text-xs">{fmtDate(b.period_start)} – {fmtDate(b.period_end)}</span> }, { label: "Utility", cell: (b) => <div>{pick(b.utility_en ?? "—", b.utility_km)}<div className="text-xs text-muted-foreground">{b.unit_code}</div></div> }, { label: "Usage", align: "right", cell: (b) => fmtNumber(b.consumption) }, { label: "Calculation", cell: (b) => <span className="text-xs text-muted-foreground">{b.calculation}</span> }, { label: "Amount", align: "right", cell: (b) => <Money v={b.amount} c={b.currency} /> }, { label: "Invoice", cell: (b) => b.invoice_no ?? tr("Draft") }]} /></Section>
    </div>
  );
}

interface Offer { id: string; offer_no: number; start_date: string; end_date: string | null; rents: { unit_id: string; unit_code: string; amount: string; before: string }[]; deposit_required: string; terms: string | null; valid_until: string | null; status: string; new_agreement_id: string | null }
interface Effect { final_rent_to: string; proposed_credit_note: string; proposed_termination_fee: string; deposit_held: string; outstanding: string; unused_rent_not_credited: string; currency: string; notice?: { compliant: boolean; days_given: number; days_required: number } }
interface LeaseEnd { offers: Offer[]; notices: { id: string; party: string; received_on: string; intended_end: string; days_required: number; days_given: number; compliant: boolean; by: string | null }[]; terminations: { id: string; end_date: string; reason: string; status: string; impact: Effect }[]; terms: { id: string; agreement_no: string | null; term_no: number; status: string; start_date: string; end_date: string | null }[]; moved_out: { unit_code: string; moved_out_on: string }[] }
interface Settlement { currency: string; unbilled: { description: string; amount: string }[]; unbilled_total: string; problems: { code: string; message: string }[]; invoices: { id: string; invoice_no: string; outstanding: string; due_date: string }[]; drafts: { id: string; total: string; notes: string | null; invoice_type: string }[]; outstanding: string; drafts_total: string; pending_credits: string; deposit_id: string | null; deposit_held: string; advance_balance: string; to_refund: string; to_pay: string; inside: string[]; open_steps: { code: string; message_en: string; message_km: string }[]; closed_on: string | null }

function EffectList({ x }: { x: Effect }) {
  const { tr } = useAuth();
  return <div className="space-y-3"><Details items={[["Rent until", fmtDate(x.final_rent_to)], ["Credit for unused rent", <Money key="c" v={x.proposed_credit_note} c={x.currency} />], ["Termination fee", <Money key="f" v={x.proposed_termination_fee} c={x.currency} />], ["Deposit held", <Money key="d" v={x.deposit_held} c={x.currency} />], ["Open invoices", <Money key="o" v={x.outstanding} c={x.currency} />]]} />
    {Number(x.unused_rent_not_credited) > 0 && <Notice tone="warning">{tr("Paid rent after the end that is not credited")}: {fmtNumber(x.unused_rent_not_credited, 2)} {x.currency}</Notice>}
    {x.notice && !x.notice.compliant && <Notice tone="warning">{tr("The notice is too short: {given} of {need} days.", { given: x.notice.days_given, need: x.notice.days_required })}</Notice>}</div>;
}

export function LeaseEndTab({ a, onChange }: { a: Agreement; onChange: () => void }) {
  const { tr, can, pick } = useAuth();
  const router = useRouter();
  const base = `/agreements/${a.id}`;
  const d = useData<LeaseEnd>(`${base}/lease-end`);
  const over = ["TERMINATED", "EXPIRED", "RENEWED"].includes(a.status);
  const stopping = d.data?.terminations.find((t) => ["PENDING", "APPROVED"].includes(t.status));
  const s = useData<Settlement>(can("deposits") && (over || stopping?.status === "APPROVED") ? `${base}/settlement` : null);
  const units = useUnits(a.status === "ACTIVE" && can("agreements", "update") && can("units"));
  const [dialog, open] = useDialog();
  const [failure, setFailure] = useState("");
  const [msg, setMsg] = useState("");
  const [effect, setEffect] = useState<{ body: Values; impact: Effect } | null>(null);
  const change = can("agreements", "update"), live = a.status === "ACTIVE";
  const done = (text = "") => { setFailure(""); setMsg(text); d.reload(); s.reload(); onChange(); };
  const run = (path: string, text = "", body?: unknown) => { setFailure(""); apiSend<Values>("POST", path, body).then((r) => { if (path.endsWith("/renew")) router.push(`/agreements/${r.id}`); else done(text); }).catch((e) => setFailure(errorText(e))); };
  const offerOpen = d.data?.offers.find((o) => ["OFFERED", "ACCEPTED"].includes(o.status));
  const renewed = d.data?.offers.find((o) => o.status === "CONVERTED");
  const inside = a.unit_rows.filter((u) => u.moved_in_on && !d.data?.moved_out.some((m) => m.unit_code === u.code));
  const rents = a.current.pricing.charges.filter((c) => c.charge_code === "RENT" && c.unit_id);
  const now = (unit: string) => [...rents].reverse().find((c) => c.unit_id === unit)?.amount ?? "";

  const makeOffer = () => open({
    title: "New renewal offer", submitLabel: "Save the offer", note: "The present agreement stays unchanged. After the tenant accepts, a new term is prepared and goes through approval and signature.", initial: { deposit_required: a.current.deposit_required, ...Object.fromEntries(a.unit_rows.map((u) => [`rent_${u.unit_id}`, now(u.unit_id)])) },
    fields: [...a.unit_rows.map((u): Field => ({ key: `rent_${u.unit_id}`, label: `${tr("Rent")} ${u.code}`, type: "number", required: true })), { key: "end_date", label: "New end date", type: "date", hint: "Leave empty for month to month" }, { key: "deposit_required", label: "Deposit", type: "number", required: true }, { key: "valid_until", label: "Offer valid until", type: "date" }, { key: "terms", label: "Other terms", type: "textarea" }],
    onSubmit: async (v) => { await apiSend("POST", `${base}/renewal-offers`, { end_date: v.end_date, deposit_required: v.deposit_required, valid_until: v.valid_until, terms: v.terms, rents: a.unit_rows.map((u) => ({ unit_id: u.unit_id, amount: v[`rent_${u.unit_id}`] })) }); done(); },
  });
  const answer = (o: Offer, response: string) => open({ title: tr(response === "ACCEPTED" ? "The tenant accepts" : response === "DECLINED" ? "The tenant declines" : "Withdraw the offer"), submitLabel: "Save", initial: { responded_on: today() }, fields: [{ key: "responded_on", label: "Date", type: "date", required: true }, { key: "note", label: "Notes", type: "textarea" }], onSubmit: async (v) => { await apiSend("POST", `/renewal-offers/${o.id}/respond`, { ...v, response }); done(); } });
  const notice: Field[] = [{ key: "party", label: "Who gave notice?", type: "select", required: true, options: choices("TENANT", "LANDLORD", "MUTUAL") }, { key: "received_on", label: "Notice received on", type: "date", required: true }, { key: "end", label: "Last day of the tenancy", type: "date", required: true }];
  const stop = () => open({
    title: "Terminate the agreement", submitLabel: "Show the effect", maxWidth: "max-w-2xl", note: "Notice periods and fees may need a legal check. The General Manager decides.", initial: { party: "TENANT", received_on: today() },
    fields: [...notice, { key: "credit_unused_rent", label: "Credit rent that was paid for days after the end", type: "checkbox" }, ...(a.current.terms.early_termination ? [{ key: "fee", label: "Charge the termination fee of the agreement", type: "checkbox" as const }, { key: "amount", label: "Fee", type: "number" as const, required: true, when: (v: Values) => v.fee }, { key: "basis", label: "Clause of the agreement", required: true, when: (v: Values) => v.fee }] : []), ...REASON],
    onSubmit: async (v) => { const body = { initiated_by: v.party, notice_received_on: v.received_on, requested_end_date: v.end, reason: v.reason, credit_unused_rent: v.credit_unused_rent, termination_fee: v.fee ? { apply: true, amount: v.amount, basis: v.basis } : {} }; setEffect({ body, ...(await apiSend<{ impact: Effect }>("POST", `${base}/terminate?dry_run=true`, body)) }); },
  });
  const x = s.data;
  return (
    <div className="space-y-4">
      {dialog}
      {effect && <Modal open onClose={() => setEffect(null)} title={tr("Effect of the termination")}><div className="space-y-4"><EffectList x={effect.impact} /><Notice>{failure}</Notice><div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setEffect(null)}>{tr("Back")}</Button><Button onClick={() => { setFailure(""); apiSend("POST", `${base}/terminate`, effect.body).then(() => { setEffect(null); done(tr("The request was sent for approval.")); }).catch((e) => setFailure(errorText(e))); }}>{tr("Send for approval")}</Button></div></div></Modal>}
      <Notice>{failure || d.error || s.error}</Notice><Notice tone="success">{msg}</Notice>
      {live && <div className="flex flex-wrap gap-2">
        {change && a.end_date && !offerOpen && !renewed && !stopping && <Button onClick={makeOffer}>{tr("Offer a renewal")}</Button>}
        {change && !stopping && <Button variant="outline" onClick={() => open({ title: "Record a notice", initial: { party: "TENANT", received_on: today() }, fields: [...notice, { key: "notes", label: "Notes", type: "textarea" }], onSubmit: async ({ end, ...v }) => { await apiSend("POST", `${base}/notices`, { ...v, intended_end: end }); done(); } })}>{tr("Record a notice")}</Button>}
        {change && !stopping && !renewed && <Button variant="outline" onClick={stop}>{tr("Terminate")}</Button>}
        {change && !stopping && a.unit_rows.length > 0 && <Button variant="outline" onClick={() => open({ title: "Move to another unit", note: "A new agreement is prepared as a draft. Terminate this one for the same day and move the deposit.", initial: { from_unit_id: a.unit_rows[0].unit_id, move_on: today() }, fields: [{ key: "from_unit_id", label: "From unit", type: "select", required: true, options: a.unit_rows.map((u) => ({ value: u.unit_id, label: u.code })) }, { key: "to_unit_id", label: "To unit", type: "select", required: true, options: units.rows.filter((u) => u.property_id === a.property_id && u.status === "AVAILABLE").map((u) => ({ value: u.id, label: u.code })) }, { key: "move_on", label: "Date", type: "date", required: true }, { key: "rent", label: "New rent", type: "number", required: true }, ...REASON], onSubmit: async (v) => { const n = await apiSend<{ id: string }>("POST", `${base}/transfer-unit`, v); router.push(`/agreements/${n.id}`); } })}>{tr("Move to another unit")}</Button>}
        {can("agreements", "approve") && a.term_flag === "END_REACHED" && !renewed && <Button variant="outline" onClick={() => open({ title: "End the agreement", danger: true, submitLabel: "End the agreement", note: "The end date has passed and the tenant has moved out.", fields: [], onSubmit: async () => { await apiSend("POST", `${base}/expire`); done(); } })}>{tr("End the agreement")}</Button>}
      </div>}
      {!!d.data?.offers.length && <Section title="Renewal offers"><DataTable<Offer> rows={d.data.offers} columns={[
        { label: "Period", cell: (o) => <span className="text-xs">{fmtDate(o.start_date)} → {o.end_date ? fmtDate(o.end_date) : tr("no fixed end")}</span> }, { label: "Rent", cell: (o) => o.rents.map((r) => <div key={r.unit_id} className="text-sm tabular-nums">{r.unit_code}: {fmtNumber(r.before, 2)} → <b>{fmtNumber(r.amount, 2)}</b> {a.currency}</div>) }, { label: "Deposit", align: "right", cell: (o) => <Money v={o.deposit_required} c={a.currency} /> }, { label: "Status", cell: (o) => <StatusBadge status={o.status} /> },
        { label: "Actions", align: "right", cell: (o) => <div className="flex flex-wrap justify-end gap-1">{change && o.status === "OFFERED" && <><Button size="sm" onClick={() => answer(o, "ACCEPTED")}>{tr("Accepted")}</Button><Button size="sm" variant="outline" onClick={() => answer(o, "DECLINED")}>{tr("Declined")}</Button></>}{o.status === "ACCEPTED" && can("agreements", "create") && <Button size="sm" onClick={() => run(`${base}/renew`)}>{tr("Prepare the new term")}</Button>}{change && ["OFFERED", "ACCEPTED"].includes(o.status) && <Button size="sm" variant="outline" onClick={() => answer(o, "WITHDRAWN")}>{tr("Withdraw")}</Button>}{o.new_agreement_id && <Link className="text-primary hover:underline" href={`/agreements/${o.new_agreement_id}`}>{tr("New term")}</Link>}</div> },
      ]} /></Section>}
      {d.data?.terminations.map((t) => <Section key={t.id} title={`${tr("Termination")} ${fmtDate(t.end_date)}`} actions={<StatusBadge status={t.status} />}><p className="mb-3 text-sm">{t.reason}</p><EffectList x={t.impact} /></Section>)}
      {!!d.data?.notices.length && <Section title="Notices"><DataTable rows={d.data.notices} columns={[{ label: "Notice received on", cell: (n) => fmtDate(n.received_on) }, { label: "Who gave notice?", cell: (n) => tr(n.party) }, { label: "Last day of the tenancy", cell: (n) => fmtDate(n.intended_end) }, { label: "Notice period (days)", cell: (n) => <span>{n.days_given} / {n.days_required} <Badge tone={n.compliant ? "emerald" : "amber"}>{n.compliant ? "Long enough" : "Too short"}</Badge></span> }, { label: "User", cell: (n) => n.by ?? "—" }]} /></Section>}
      {(over || stopping?.status === "APPROVED") && <Section title="Move-out" actions={inside.length > 0 && can("inspections", "create") && <Button size="sm" onClick={() => open({ title: "Plan the move-out", initial: { unit_id: inside[0].unit_id, scheduled_on: today() }, fields: [{ key: "unit_id", label: "Unit", type: "select", required: true, options: inside.map((u) => ({ value: u.unit_id, label: u.code })) }, { key: "scheduled_on", label: "Date", type: "date", required: true }, { key: "scheduled_time", label: "Time", placeholder: "09:00" }], onSubmit: async (v) => { const r = await apiSend<{ id: string }>("POST", "/inspections", { ...v, agreement_id: a.id, inspection_type: "MOVE_OUT" }); router.push(`/inspections/${r.id}`); } })}>{tr("Plan the move-out")}</Button>}>
        <p className="text-sm khmer-safe">{inside.length ? `${tr("The tenant still has")}: ${inside.map((u) => u.code).join(", ")}` : tr("All units are handed back.")}</p></Section>}
      {x && <Section title="Final settlement" actions={<div className="flex flex-wrap gap-2">
        {Number(x.unbilled_total) > 0 && can("invoices", "process") && <Button size="sm" onClick={() => open({ title: "Issue the final bill", submitLabel: "Issue", note: <ul>{x.unbilled.map((l, i) => <li key={i}>{l.description}: <Money v={l.amount} c={x.currency} /></li>)}</ul>, fields: [], onSubmit: async () => { await apiSend("POST", `${base}/final-bill`); done(); } })}>{tr("Issue the final bill")}</Button>}
        <PrintButton label="Print settlement" path={`${base}/settlement/pdf`} name={`settlement-${a.agreement_no}`} open={open} />{over && can("deposits", "update") && !x.closed_on && <Button size="sm" variant="outline" onClick={() => run(`${base}/settlement`, tr("The settlement is stored with the documents."))}>{tr("Store the settlement")}</Button>}</div>}>
        {x.problems.map((p, i) => <Notice key={i} tone="warning">{p.message}</Notice>)}
        <Details items={[["Open invoices", <Money key="o" v={x.outstanding} c={x.currency} />], ["Not billed yet", <Money key="u" v={x.unbilled_total} c={x.currency} />], ["Draft invoices", <Money key="d" v={x.drafts_total} c={x.currency} />], ["Credit notes waiting", <Money key="c" v={x.pending_credits} c={x.currency} />], ["Deposit held", x.deposit_id ? <Link key="h" className="text-primary hover:underline" href={`/deposits/${x.deposit_id}`}><Money v={x.deposit_held} c={x.currency} /></Link> : <Money key="h" v="0" />], ["Advance rent", <Money key="a" v={x.advance_balance} c={x.currency} />],
          [Number(x.to_pay) > 0 ? "The tenant pays" : "The tenant gets back", <Money key="t" v={Number(x.to_pay) > 0 ? x.to_pay : x.to_refund} c={x.currency} className="text-base font-semibold" />]]} />
        {over && <div className="mt-4 border-t border-border pt-4">{x.closed_on ? <p className="text-sm khmer-safe">{tr("Closed on")} {fmtDate(x.closed_on)}</p> : x.open_steps.length ? <Notice tone="warning"><b>{tr("Before the file can be closed")}</b><ul className="mt-1 list-disc pl-5">{x.open_steps.map((o) => <li key={o.code}>{pick(o.message_en, o.message_km)}</li>)}</ul></Notice> : can("agreements", "process") && <Button onClick={() => open({ title: "Close the file", submitLabel: "Close the file", fields: [{ key: "remarks", label: "Remarks", type: "textarea" }], onSubmit: async (v) => { await apiSend("POST", `${base}/close`, v); done(); } })}>{tr("Close the file")}</Button>}</div>}
      </Section>}
      {(d.data?.terms.length ?? 0) > 1 && <Section title="All terms of this tenancy"><DataTable rows={d.data!.terms} columns={[{ label: "Term", cell: (t) => t.term_no }, { label: "Agreement", cell: (t) => (t.id === a.id ? t.agreement_no : <Link className="text-primary hover:underline" href={`/agreements/${t.id}`}>{t.agreement_no ?? tr("Draft agreement")}</Link>) }, { label: "Period", cell: (t) => <span className="text-xs">{fmtDate(t.start_date)} → {t.end_date ? fmtDate(t.end_date) : tr("no fixed end")}</span> }, { label: "Status", cell: (t) => <StatusBadge status={t.status} /> }]} /></Section>}
    </div>
  );
}
