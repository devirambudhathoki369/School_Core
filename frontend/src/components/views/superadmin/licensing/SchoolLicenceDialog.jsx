import { useEffect, useId, useState } from "react";
import { Button, Dialog, DialogBody, DialogFooter, DialogHeader, IconButton } from "@material-tailwind/react";
import { BanknotesIcon, BuildingOffice2Icon, XMarkIcon } from "@heroicons/react/24/outline";

import { useAppContext } from "@/contexts/AppContext";
import { SelectInput, TextInput } from "@/components/inputs";
import FormSaveButton from "@/components/buttons/FormSaveButton";
import Badge from "@/components/Badge";
import Loader from "@/components/Loader";
import { confirmAction } from "@/components/ConfirmDialog";
import useBackdropDismiss from "@/hooks/backdropDismiss";
import { Meter } from "@/components/views/reports/dashboards/school/Today";
import {
    cancelSubscription, daysText, declinePlanRequest, getLicensingSchool, licenceLabel, licenceTone,
    recordPayment, rupees, voidPayment,
} from "@/services/functions/licensing";
import SubscriptionDialog from "./SubscriptionDialog";

const WHEN = {
    current: { label: "In effect", tone: "success" },
    upcoming: { label: "Upcoming", tone: "info" },
    past: { label: "Ended", tone: "neutral" },
    cancelled: { label: "Cancelled", tone: "danger" },
};

/**
 * One school's licence: where it stands, how full it is, every subscription
 * it has had with what was paid, and what to do next -- renew, change plan,
 * give a free trial, record a payment, answer its request.
 */
export default function SchoolLicenceDialog({ schoolId, catalog, onClose, onChanged }) {
    const { notification: { updateNotification } } = useAppContext();
    const titleId = useId();
    const { panelRef, outsidePress } = useBackdropDismiss();
    const [detail, setDetail] = useState(null);
    const [form, setForm] = useState(null);     // SubscriptionDialog's `initial`
    const [paying, setPaying] = useState(null); // the subscription a payment goes to

    async function load() {
        const [status, message, data] = await getLicensingSchool(schoolId);
        if (status !== 200) { updateNotification(status, message); onClose(); return; }
        setDetail(data);
    }
    useEffect(() => { load(); }, [schoolId]);

    function changed() {
        setForm(null);
        setPaying(null);
        load();
        onChanged?.();
    }

    async function act(call, ok) {
        const [status, message] = await call();
        updateNotification(status, message);
        if (status === 200) changed();
        return ok;
    }

    async function onCancel(sub) {
        const reason = await confirmAction({
            title: `Cancel ${sub.plan_name}, ${sub.starts_on} to ${sub.ends_on}?`,
            body: "It is kept on the school's record with your reason. The school then has what its other subscriptions give.",
            confirmText: "Cancel it", cancelText: "Keep it", askReason: "Why is it cancelled?",
        });
        if (reason) act(() => cancelSubscription(sub.id, reason));
    }
    async function onVoid(payment) {
        const reason = await confirmAction({
            title: `Void the payment of ${rupees(payment.amount, { paisa: true })}?`,
            body: "It stays on the record, struck through, with your reason, and no longer counts as paid.",
            confirmText: "Void it", cancelText: "Keep it", askReason: "Why is it voided?",
        });
        if (reason) act(() => voidPayment(payment.id, reason));
    }
    async function onDecline(req) {
        const answer = await confirmAction({
            tone: "warning",
            title: `Decline the request for ${req.plan.name}?`,
            body: "The school sees your answer on its Plan & billing page.",
            confirmText: "Decline", cancelText: "Back", askReason: "Your answer to the school",
        });
        if (answer) act(() => declinePlanRequest(req.id, answer));
    }

    const licence = detail?.licence;
    const hadTrial = detail?.subscriptions?.some((s) => s.trial && s.active);
    const openRequest = detail?.requests?.find((r) => r.status === 1);
    const renewFrom = licence?.renew_from;
    const currentPlan = licence?.plan?.id;

    return (
        <Dialog ref={panelRef} open handler={onClose} size="xl" dismiss={{ outsidePress }} aria-labelledby={titleId}
            className="app-dialog app-dialog-wide">
            <DialogHeader className="app-dialog-head">
                <span className="app-dialog-chip" aria-hidden="true"><BuildingOffice2Icon className="h-5 w-5" /></span>
                <span className="min-w-0 flex-1 flex flex-col">
                    <span id={titleId} className="app-dialog-title truncate">{detail?.school?.name || "School"}</span>
                    <span className="app-dialog-sub truncate">Licence, subscriptions and payments</span>
                </span>
                <IconButton variant="text" size="sm" aria-label="Close" className="shrink-0 rounded-full" onClick={onClose}>
                    <XMarkIcon className="h-5 w-5" />
                </IconButton>
            </DialogHeader>
            <DialogBody className="app-dialog-body flex flex-col gap-y-5">
                {!detail ? <Loader /> : <>
                    <section className="grid grid-cols-1 gap-3 md:grid-cols-3">
                        <div className="rounded-xl border border-[var(--line-soft)] p-4">
                            <p className="text-[0.8125rem] text-[var(--ink-500)]">Licence</p>
                            <p className="mt-1 flex flex-wrap items-center gap-2">
                                <span className="text-[1.0625rem] font-semibold text-[var(--ink-900)]">
                                    {licence.plan?.name || (licence.custom ? "Custom" : "No subscription")}
                                </span>
                                <Badge tone={licenceTone(licence)}>{licenceLabel(licence)}</Badge>
                            </p>
                            <p className="mt-1 text-[0.8125rem] leading-5 text-[var(--ink-600)]">
                                {licence.ends_on ? `Paid up to ${licence.ends_on} · ${daysText(licence)}` : "No renew date on record"}
                                {licence.state === "grace" && licence.locks_on ? `. Closes after ${licence.locks_on}.` : ""}
                            </p>
                        </div>
                        <Usage label="Students" used={detail.usage.students} limit={detail.limits.students} />
                        <Usage label="Staff" used={detail.usage.staff} limit={detail.limits.staff} />
                    </section>

                    <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--line-soft)] px-4 py-3">
                        <dl className="flex flex-wrap gap-x-8 gap-y-1 text-[0.875rem]">
                            <div><dt className="text-[0.75rem] text-[var(--ink-500)]">Billed</dt><dd className="font-semibold tabular-nums">{rupees(detail.billed, { paisa: true })}</dd></div>
                            <div><dt className="text-[0.75rem] text-[var(--ink-500)]">Paid</dt><dd className="font-semibold tabular-nums">{rupees(detail.paid, { paisa: true })}</dd></div>
                            <div><dt className="text-[0.75rem] text-[var(--ink-500)]">Still to pay</dt>
                                <dd className={`font-semibold tabular-nums ${Number(detail.balance) > 0 ? "text-[var(--st-bad-ink)]" : ""}`}>{rupees(detail.balance, { paisa: true })}</dd></div>
                        </dl>
                        <div className="flex flex-wrap gap-2">
                            {!hadTrial &&
                                <Button variant="outlined" size="sm" onClick={() => setForm({ kind: "trial", plan: currentPlan, starts_on: renewFrom })}>
                                    Give a free trial
                                </Button>}
                            <Button color="teal" size="sm" onClick={() => setForm({ kind: "paid", plan: currentPlan, months: 12, starts_on: renewFrom })}>
                                {detail.subscriptions.some((s) => s.active) ? "Renew or change plan" : "Add subscription"}
                            </Button>
                        </div>
                    </section>

                    {openRequest &&
                        <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-[var(--st-warn-bg)] px-4 py-3">
                            <div className="min-w-0 text-[0.875rem] leading-5 text-[var(--st-warn-ink)]">
                                <p className="font-semibold">The school asked for {openRequest.plan.name}, {openRequest.term}, on {openRequest.asked_on}.</p>
                                {openRequest.message && <p className="mt-0.5">“{openRequest.message}”</p>}
                            </div>
                            <div className="flex gap-2">
                                <Button variant="text" size="sm" onClick={() => onDecline(openRequest)}>Decline</Button>
                                <Button color="teal" size="sm" onClick={() => setForm({
                                    kind: "paid", plan: openRequest.plan.id, months: openRequest.months, starts_on: renewFrom, request: openRequest.id,
                                })}>Make it</Button>
                            </div>
                        </section>}

                    <section aria-label="Subscriptions" className="flex flex-col gap-3">
                        <h3 className="text-[0.9375rem] font-semibold text-[var(--ink-900)]">Subscriptions</h3>
                        {detail.subscriptions.length === 0 &&
                            <p className="text-[0.875rem] text-[var(--ink-600)]">None yet. The school is judged by its renew date until it has one.</p>}
                        {detail.subscriptions.map((sub) => (
                            <SubscriptionCard key={sub.id} sub={sub} catalog={catalog}
                                onEdit={() => setForm({ subscription: sub })}
                                onPay={() => setPaying(sub)} onCancel={() => onCancel(sub)} onVoid={onVoid} />
                        ))}
                    </section>

                    {detail.requests.some((r) => r.status !== 1) &&
                        <section aria-label="Earlier requests" className="flex flex-col gap-1">
                            <h3 className="text-[0.9375rem] font-semibold text-[var(--ink-900)]">Earlier requests</h3>
                            {detail.requests.filter((r) => r.status !== 1).map((r) => (
                                <p key={r.id} className="text-[0.8125rem] leading-5 text-[var(--ink-600)]">
                                    {r.asked_on}: {r.plan.name}, {r.term} · {r.status_label}{r.answer ? ` (“${r.answer}”)` : ""}
                                </p>
                            ))}
                        </section>}
                </>}
            </DialogBody>
            <DialogFooter className="app-dialog-foot">
                <div className="app-actions app-dialog-actions">
                    <Button variant="text" type="button" onClick={onClose}>Close</Button>
                </div>
            </DialogFooter>

            {form && detail &&
                <SubscriptionDialog school={detail.school} catalog={catalog} initial={form} granted={detail.modules}
                    onClose={() => setForm(null)} onSaved={changed} />}
            {paying &&
                <PaymentDialog sub={paying} catalog={catalog} onClose={() => setPaying(null)} onSaved={changed} />}
        </Dialog>
    );
}

function Usage({ label, used, limit }) {
    const over = limit && used > limit;
    return (
        <div className="flex flex-col gap-2 rounded-xl border border-[var(--line-soft)] p-4">
            <p className="text-[0.8125rem] text-[var(--ink-500)]">{label}</p>
            <p className="flex items-baseline gap-1.5">
                <span className="text-[1.25rem] font-semibold tabular-nums text-[var(--ink-900)]">{used.toLocaleString("en-IN")}</span>
                <span className="text-[0.875rem] text-[var(--ink-600)]">{limit ? `of ${limit.toLocaleString("en-IN")}` : "no limit"}</span>
            </p>
            {limit ? <Meter share={(used / limit) * 100} tone={over ? "var(--st-bad-ink)" : undefined} /> : null}
            {over && <p className="text-[0.75rem] text-[var(--st-bad-ink)]">Over the plan: no more can be added.</p>}
        </div>
    );
}

function SubscriptionCard({ sub, catalog, onEdit, onPay, onCancel, onVoid }) {
    const when = WHEN[sub.when];
    const name = (code) => catalog.modules.find((m) => m.code === code)?.name || code;
    const owing = Number(sub.balance) > 0;
    return (
        <article className={`rounded-xl border border-[var(--line-soft)] p-4 ${sub.active ? "" : "opacity-70"}`}>
            <header className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                    <p className="flex flex-wrap items-center gap-2">
                        <span className="text-[0.9375rem] font-semibold text-[var(--ink-900)]">{sub.plan_name}</span>
                        {sub.trial && <Badge tone="info" dot={false}>Free trial</Badge>}
                        <Badge tone={when.tone} dot={false}>{when.label}</Badge>
                    </p>
                    <p className="text-[0.8125rem] leading-5 text-[var(--ink-600)]">
                        {sub.starts_on} to {sub.ends_on} · {sub.term || `${sub.days} days`}
                    </p>
                </div>
                {sub.active &&
                    <div className="flex flex-wrap gap-1">
                        {!sub.trial && owing && <Button size="sm" variant="outlined" className="flex items-center gap-1" onClick={onPay}>
                            <BanknotesIcon className="h-4 w-4" aria-hidden="true" /> Record payment</Button>}
                        <Button size="sm" variant="text" onClick={onEdit}>Change</Button>
                        {Number(sub.paid) === 0 && <Button size="sm" variant="text" className="text-[var(--st-bad-ink)]" onClick={onCancel}>Cancel</Button>}
                    </div>}
            </header>
            <p className="mt-2 text-[0.8125rem] leading-5 text-[var(--ink-700)]">
                {sub.modules.length ? sub.modules.map(name).join(", ") : "No facilities beyond those every school has"}
            </p>
            {!sub.trial &&
                <dl className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-[0.8125rem]">
                    <div><dt className="inline text-[var(--ink-500)]">Price </dt><dd className="inline tabular-nums">{rupees(sub.total, { paisa: true })}</dd></div>
                    {Number(sub.discount) > 0 && <div><dt className="inline text-[var(--ink-500)]">after a discount of </dt><dd className="inline tabular-nums">{rupees(sub.discount, { paisa: true })}</dd></div>}
                    <div><dt className="inline text-[var(--ink-500)]">Paid </dt><dd className="inline tabular-nums">{rupees(sub.paid, { paisa: true })}</dd></div>
                    {sub.active && <div><dt className="inline text-[var(--ink-500)]">Still to pay </dt>
                        <dd className={`inline font-semibold tabular-nums ${owing ? "text-[var(--st-bad-ink)]" : "text-[var(--st-ok-ink)]"}`}>{rupees(sub.balance, { paisa: true })}</dd></div>}
                </dl>}
            {sub.note && <p className="mt-1 text-[0.8125rem] italic text-[var(--ink-600)]">{sub.note}</p>}
            {!sub.active && sub.cancel_reason && <p className="mt-1 text-[0.8125rem] text-[var(--st-bad-ink)]">Cancelled: {sub.cancel_reason}</p>}
            {sub.payments?.length > 0 &&
                <table className="mt-3 w-full border-collapse text-[0.8125rem]">
                    <caption className="sr-only">Payments</caption>
                    <thead>
                        <tr className="text-left text-[0.75rem] text-[var(--ink-500)]">
                            <th scope="col" className="py-1 pr-3 font-medium">Paid on</th>
                            <th scope="col" className="py-1 pr-3 font-medium">How</th>
                            <th scope="col" className="py-1 pr-3 font-medium">Reference</th>
                            <th scope="col" className="py-1 pr-3 text-right font-medium">Amount</th>
                            <th scope="col" className="py-1"><span className="sr-only">Action</span></th>
                        </tr>
                    </thead>
                    <tbody>
                        {sub.payments.map((p) => (
                            <tr key={p.id} className={`border-t border-[var(--line-soft)] ${p.active ? "" : "text-[var(--ink-500)] line-through"}`}
                                title={p.active ? p.note : `Voided: ${p.void_reason}`}>
                                <td className="py-1.5 pr-3 tabular-nums">{p.paid_on}</td>
                                <td className="py-1.5 pr-3">{p.method_label}</td>
                                <td className="py-1.5 pr-3 font-mono text-[0.75rem]">{p.reference || "–"}</td>
                                <td className="py-1.5 pr-3 text-right tabular-nums">{rupees(p.amount, { paisa: true })}</td>
                                <td className="py-1.5 text-right">
                                    {p.active && sub.active &&
                                        <button type="button" className="text-[0.75rem] font-semibold text-[var(--ink-600)] hover:text-[var(--st-bad-ink)]" onClick={() => onVoid(p)}>Void</button>}
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>}
        </article>
    );
}

function PaymentDialog({ sub, catalog, onClose, onSaved }) {
    const { notification: { updateNotification } } = useAppContext();
    const titleId = useId();
    const { panelRef, outsidePress } = useBackdropDismiss();
    const [payment, setPayment] = useState({ amount: sub.balance, method: "bank", paid_on: "", reference: "", note: "" });
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState("");
    const set = ({ name, value }) => setPayment((p) => ({ ...p, [name]: value }));

    async function onSubmit(e) {
        e.preventDefault();
        if (saving) return;
        setSaving(true);
        setError("");
        const [status, message] = await recordPayment(sub.id, { ...payment, paid_on: payment.paid_on || undefined });
        setSaving(false);
        if (status !== 200) { setError(message); return; }
        updateNotification(status, message);
        onSaved();
    }

    return (
        <Dialog ref={panelRef} open handler={onClose} size="sm" dismiss={{ outsidePress }} aria-labelledby={titleId}
            className="app-dialog app-dialog-narrow">
            <form onSubmit={onSubmit} className="flex min-h-0 flex-1 flex-col">
                <DialogHeader className="app-dialog-head">
                    <span className="app-dialog-chip" aria-hidden="true"><BanknotesIcon className="h-5 w-5" /></span>
                    <span className="min-w-0 flex-1 flex flex-col">
                        <span id={titleId} className="app-dialog-title truncate">Record payment</span>
                        <span className="app-dialog-sub truncate">{sub.plan_name}, {sub.starts_on} to {sub.ends_on} · {rupees(sub.balance, { paisa: true })} to pay</span>
                    </span>
                    <IconButton variant="text" size="sm" aria-label="Close" className="shrink-0 rounded-full" onClick={onClose}>
                        <XMarkIcon className="h-5 w-5" />
                    </IconButton>
                </DialogHeader>
                <DialogBody className="app-dialog-body">
                    <div className="mygrid !items-start !gap-x-5 !gap-y-4">
                        <TextInput grid={6} value={payment.amount} input={{ name: "amount", label: "Amount (Rs.)", required: true }} onChange={set} />
                        <SelectInput grid={6} value={payment.method} input={{ name: "method", label: "How it was paid", required: true, options: catalog.payment_methods }} onChange={set} />
                        <TextInput grid={6} value={payment.paid_on} input={{ name: "paid_on", label: "Paid on (BS)", placeholder: "Today" }} onChange={set} />
                        <TextInput grid={6} value={payment.reference} input={{ name: "reference", label: "Reference", placeholder: "Voucher, cheque or transaction no." }} onChange={set} />
                        <TextInput grid={12} value={payment.note} input={{ name: "note", label: "Note" }} onChange={set} />
                    </div>
                </DialogBody>
                <DialogFooter className="app-dialog-foot">
                    {error && <p role="alert" className="app-dialog-error"><span>{error}</span></p>}
                    <div className="app-actions app-dialog-actions">
                        <Button variant="text" type="button" onClick={onClose}>Cancel</Button>
                        <FormSaveButton saving={saving} />
                    </div>
                </DialogFooter>
            </form>
        </Dialog>
    );
}
