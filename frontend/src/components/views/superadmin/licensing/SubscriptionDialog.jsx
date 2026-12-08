import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Button, Dialog, DialogBody, DialogFooter, DialogHeader, IconButton } from "@material-tailwind/react";
import { DocumentTextIcon, ExclamationTriangleIcon, XMarkIcon } from "@heroicons/react/24/outline";

import { useAppContext } from "@/contexts/AppContext";
import { SelectInput, TextInput } from "@/components/inputs";
import Checkbox from "@/components/inputs/Checkbox";
import FormSaveButton from "@/components/buttons/FormSaveButton";
import useBackdropDismiss from "@/hooks/backdropDismiss";
import { quoteSubscription, rupees, saveSubscription } from "@/services/functions/licensing";

/**
 * Add or change one subscription of one school.
 *
 *   PAID        a plan for a term (1, 3, 6 or 12 BS months) at its list price,
 *               which can be changed, less a discount;
 *   FREE TRIAL  a plan for a number of days, at nothing; a school has one;
 *   CUSTOM      no plan: the facilities ticked, for the days typed, at the
 *               price typed.
 *
 * The dates and the price are the SERVER's answer (POST /licensing/quote),
 * asked again as the form changes: the BS calendar and the pricing rules live
 * in one place, and what is shown is what will be saved.
 */

const KINDS = [
    { value: "paid", name: "Paid plan" },
    { value: "trial", name: "Free trial" },
    { value: "custom", name: "Custom" },
];

function fromSubscription(sub) {
    if (!sub) return null;
    return {
        id: sub.id,
        kind: sub.trial ? "trial" : sub.plan ? "paid" : "custom",
        plan: sub.plan?.id ? String(sub.plan.id) : "",
        months: sub.months ? String(sub.months) : "",
        trial_days: sub.trial ? String(sub.days) : "",
        starts_on: sub.starts_on,
        ends_on: sub.ends_on,
        // an edit keeps what was agreed unless it is changed
        endTyped: true,
        plan_amount: sub.plan_amount,
        priceTyped: true,
        discount: sub.discount === "0.00" ? "" : sub.discount,
        addons: Object.fromEntries(sub.addons.map((a) => [a.module, a.amount])),
        note: sub.note || "",
    };
}

export default function SubscriptionDialog({ school, catalog, initial, granted = [], onClose, onSaved }) {
    const { notification: { updateNotification } } = useAppContext();
    const titleId = useId();
    const { panelRef, outsidePress } = useBackdropDismiss();
    const editing = initial?.subscription;
    const [form, setForm] = useState(() => fromSubscription(editing) || {
        kind: initial?.kind || "paid",
        plan: initial?.plan ? String(initial.plan) : "",
        months: initial?.months ? String(initial.months) : "12",
        trial_days: "",
        starts_on: initial?.starts_on || "",
        ends_on: "",
        endTyped: false,
        plan_amount: "",
        priceTyped: false,
        discount: "",
        addons: {},
        note: "",
    });
    const [quote, setQuote] = useState(null);
    const [quoteError, setQuoteError] = useState("");
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState("");
    const asked = useRef(0);

    const plans = useMemo(() => catalog.plans.filter((p) => p.is_active || String(p.id) === form.plan), [catalog, form.plan]);
    const plan = plans.find((p) => String(p.id) === form.plan) || null;
    const set = (patch) => setForm((f) => ({ ...f, ...patch }));

    // a plan's own trial length, when the trial's is not typed
    useEffect(() => {
        if (form.kind === "trial" && plan && !form.trial_days) set({ trial_days: String(plan.trial_days || 14) });
    }, [form.kind, plan?.id]);

    function terms() {
        const paid = form.kind === "paid";
        const trial = form.kind === "trial";
        const body = {
            id: form.id,
            school: school.id,
            plan: form.kind === "custom" ? null : (form.plan ? Number(form.plan) : null),
            trial,
            starts_on: form.starts_on || undefined,
            note: form.note,
            addons: Object.entries(form.addons).map(([module, amount]) => (
                String(amount ?? "").trim() === "" ? { module } : { module, amount }
            )),
            request: initial?.request || undefined,
        };
        if (paid) body.months = form.months ? Number(form.months) : undefined;
        if (trial) body.trial_days = form.trial_days ? Number(form.trial_days) : undefined;
        if ((form.kind === "custom" || form.endTyped) && form.ends_on) body.ends_on = form.ends_on;
        if (!trial && (form.kind === "custom" || form.priceTyped) && String(form.plan_amount).trim() !== "") body.plan_amount = form.plan_amount;
        if (!trial && String(form.discount).trim() !== "") body.discount = form.discount;
        return body;
    }

    // ask the server what these terms come to
    useEffect(() => {
        const ready = form.kind === "custom" ? !!form.ends_on : !!form.plan;
        if (!ready) { setQuote(null); setQuoteError(""); return; }
        const ticket = ++asked.current;
        const timer = setTimeout(async () => {
            const [status, message, data] = await quoteSubscription(terms());
            if (ticket !== asked.current) return;
            if (status === 200) {
                setQuote(data);
                setQuoteError("");
                // fill what was not typed, so the fields say what will be saved
                setForm((f) => ({
                    ...f,
                    ...(f.endTyped || f.kind === "custom" ? {} : { ends_on: data.ends_on }),
                    ...(f.priceTyped || f.kind === "trial" ? {} : { plan_amount: data.plan_amount }),
                }));
            } else {
                setQuote(null);
                setQuoteError(message);
            }
        }, 250);
        return () => clearTimeout(timer);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [form.kind, form.plan, form.months, form.trial_days, form.starts_on, form.endTyped && form.ends_on,
        form.kind === "custom" && form.ends_on, form.priceTyped && form.plan_amount, form.discount, JSON.stringify(form.addons)]);

    function toggleAddon(code) {
        setForm((f) => {
            const addons = { ...f.addons };
            if (code in addons) delete addons[code]; else addons[code] = "";
            return { ...f, addons };
        });
    }

    async function onSubmit(e) {
        e.preventDefault();
        if (saving) return;
        setSaving(true);
        setError("");
        const [status, message] = await saveSubscription(terms());
        setSaving(false);
        if (status !== 200) { setError(message); return; }
        updateNotification(status, message);
        onSaved();
    }

    const inPlan = new Set(plan && form.kind !== "custom" ? plan.modules : []);
    const extras = catalog.modules.filter((m) => !inPlan.has(m.code));
    const termOptions = catalog.terms
        .filter((t) => !plan || plan.prices[String(t.months)])
        .map((t) => ({ value: String(t.months), name: plan ? `${t.label} · ${rupees(plan.prices[String(t.months)])}` : t.label }));
    // what the school would lose, if these terms were the ones in effect today
    const losing = quote ? granted.filter((code) => !quote.modules.includes(code)) : [];
    const name = (code) => catalog.modules.find((m) => m.code === code)?.name || code;

    return (
        <Dialog ref={panelRef} open handler={onClose} size="lg" dismiss={{ outsidePress }} aria-labelledby={titleId}
            className="app-dialog app-dialog-wide">
            <form onSubmit={onSubmit} className="flex min-h-0 flex-1 flex-col">
                <DialogHeader className="app-dialog-head">
                    <span className="app-dialog-chip" aria-hidden="true"><DocumentTextIcon className="h-5 w-5" /></span>
                    <span className="min-w-0 flex-1 flex flex-col">
                        <span id={titleId} className="app-dialog-title truncate">
                            {editing ? "Change subscription" : initial?.request ? "Answer the school's request" : form.kind === "trial" ? "Give a free trial" : "Add subscription"}
                        </span>
                        <span className="app-dialog-sub truncate">{school.name}</span>
                    </span>
                    <IconButton variant="text" size="sm" aria-label="Close" className="shrink-0 rounded-full" onClick={onClose}>
                        <XMarkIcon className="h-5 w-5" />
                    </IconButton>
                </DialogHeader>
                <DialogBody className="app-dialog-body flex flex-col gap-y-5">
                    <div role="radiogroup" aria-label="Kind" className="app-segmented flex w-full max-w-md overflow-hidden rounded-lg border border-[var(--line-soft)]">
                        {KINDS.map((k) => (
                            <button key={k.value} type="button" role="radio" aria-checked={form.kind === k.value}
                                onClick={() => set({ kind: k.value, ...(k.value === "trial" ? { trial_days: "" } : {}) })}
                                className={`flex-1 px-3 py-2 text-[0.875rem] font-semibold transition ${form.kind === k.value
                                    ? "bg-[var(--t-brand-tint,#EEF2FF)] text-[var(--t-brand-ink,#1A3699)]"
                                    : "bg-white text-[var(--ink-600)] hover:bg-[var(--line-soft)]"}`}>
                                {k.name}
                            </button>
                        ))}
                    </div>

                    <div className="mygrid !items-start !gap-x-5 !gap-y-4">
                        {form.kind !== "custom" &&
                            <SelectInput grid={6} value={form.plan} input={{ name: "plan", label: "Plan", required: true,
                                options: plans.map((p) => ({ value: String(p.id), name: p.is_active ? p.name : `${p.name} (retired)` })) }}
                                onChange={({ value }) => set({ plan: value, priceTyped: false, addons: {} })} />}
                        {form.kind === "paid" &&
                            <SelectInput grid={6} value={form.months} input={{ name: "months", label: "Term", required: true, options: termOptions }}
                                onChange={({ value }) => set({ months: value, endTyped: false, priceTyped: false })} />}
                        {form.kind === "trial" &&
                            <TextInput grid={6} value={form.trial_days} input={{ name: "trial_days", label: "Trial length (days)", type: "number", required: true }}
                                onChange={({ value }) => set({ trial_days: value, endTyped: false })}
                                info={`Free, with everything in the plan. Up to ${catalog.trial_max_days} days.`} />}
                        <TextInput grid={form.kind === "custom" ? 6 : 6} value={form.starts_on} input={{ name: "starts_on", label: "Starts on (BS)", required: true }}
                            onChange={({ value }) => set({ starts_on: value })} />
                        <TextInput grid={6} value={form.ends_on} input={{ name: "ends_on", label: "Ends on (BS)", required: form.kind === "custom" }}
                            onChange={({ value }) => set({ ends_on: value, endTyped: true })}
                            info={form.kind === "custom" ? "The last day covered." : form.endTyped ? "Typed: the term's own end is not used." : "From the term. Type another to change it."} />
                        {form.kind !== "trial" && <>
                            <TextInput grid={6} value={form.plan_amount} input={{ name: "plan_amount", label: form.kind === "custom" ? "Price (Rs.)" : "Plan price (Rs.)" }}
                                onChange={({ value }) => set({ plan_amount: value, priceTyped: true })}
                                info={form.kind === "custom" ? "" : form.priceTyped ? "Typed: the list price is not used." : "The plan's list price for the term."} />
                            <TextInput grid={6} value={form.discount} input={{ name: "discount", label: "Discount (Rs.)", placeholder: "0" }}
                                onChange={({ value }) => set({ discount: value })} />
                        </>}
                    </div>

                    <div role="group" aria-label="Add-ons">
                        <p className="app-dialog-group">{form.kind === "custom" ? "Facilities" : "Add-ons beside the plan"}</p>
                        {plan && form.kind !== "custom" &&
                            <p className="mb-2 text-[0.8125rem] leading-5 text-[var(--ink-600)]">
                                {plan.name} includes {plan.modules.length ? plan.modules.map(name).join(", ") : "no facilities beyond those every school has"}.
                            </p>}
                        <div className="flex flex-col divide-y divide-[var(--line-soft)] rounded-lg border border-[var(--line-soft)]">
                            {extras.map((m) => {
                                const on = m.code in form.addons;
                                return (
                                    <div key={m.code} className="flex flex-wrap items-center gap-3 px-3 py-1.5">
                                        <div className="min-w-[12rem] flex-1">
                                            <Checkbox inline name={`addon_${m.code}`} checked={on} text={m.name} onClick={() => toggleAddon(m.code)} />
                                        </div>
                                        {on && form.kind !== "trial" &&
                                            <label className="flex items-center gap-2 text-[0.8125rem] text-[var(--ink-600)]">
                                                Rs.
                                                <input value={form.addons[m.code]} inputMode="decimal" aria-label={`${m.name} price`}
                                                    placeholder={quote?.addons.find((a) => a.module === m.code)?.amount || (m.yearly_amount ? "Pro rata" : "0")}
                                                    onChange={(e) => setForm((f) => ({ ...f, addons: { ...f.addons, [m.code]: e.target.value } }))}
                                                    className="w-32 rounded-[7px] border border-blue-gray-200 bg-white px-2 py-1 text-right tabular-nums focus:outline-none focus:ring-2 focus:ring-teal-400/40" />
                                            </label>}
                                        {!on && m.yearly_amount && form.kind !== "trial" &&
                                            <span className="text-[0.75rem] tabular-nums text-[var(--ink-500)]">{rupees(m.yearly_amount)} a year</span>}
                                    </div>
                                );
                            })}
                        </div>
                    </div>

                    <TextInput grid={12} value={form.note} input={{ name: "note", label: "Note", placeholder: "Seen by you and the school" }}
                        onChange={({ value }) => set({ note: value })} />

                    <QuoteSummary quote={quote} error={quoteError} trial={form.kind === "trial"} />

                    {losing.length > 0 &&
                        <p role="status" className="flex items-start gap-2 rounded-lg bg-[var(--st-warn-bg)] px-3 py-2 text-[0.8125rem] leading-5 text-[var(--st-warn-ink)]">
                            <ExclamationTriangleIcon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                            <span>
                                When this is the subscription in effect, the school no longer has {losing.map(name).join(", ")}.
                                Nothing in {losing.length === 1 ? "it" : "them"} is deleted; it comes back with a plan that includes it.
                            </span>
                        </p>}
                </DialogBody>
                <DialogFooter className="app-dialog-foot">
                    {error && <p role="alert" className="app-dialog-error"><span>{error}</span></p>}
                    <div className="app-actions app-dialog-actions">
                        <Button variant="text" type="button" onClick={onClose}>Cancel</Button>
                        <FormSaveButton saving={saving} isUpdate={!!editing} disabled={!quote} />
                    </div>
                </DialogFooter>
            </form>
        </Dialog>
    );
}

function QuoteSummary({ quote, error, trial }) {
    if (error) {
        return <p role="alert" className="rounded-lg bg-[var(--st-bad-bg)] px-3 py-2 text-[0.8125rem] text-[var(--st-bad-ink)]">{error}</p>;
    }
    if (!quote) return null;
    return (
        <div className="rounded-lg border border-[var(--line-soft)] bg-[var(--canvas,#F5F7FC)] px-4 py-3" aria-live="polite">
            <p className="text-[0.875rem] font-semibold text-[var(--ink-900)]">
                {quote.plan_name}{trial ? " · free trial" : ""}: {quote.starts_on} to {quote.ends_on}
                <span className="font-normal text-[var(--ink-600)]"> ({quote.days} days)</span>
            </p>
            {!trial &&
                <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 text-[0.8125rem] sm:grid-cols-4">
                    <div><dt className="text-[var(--ink-500)]">Plan</dt><dd className="tabular-nums">{rupees(quote.plan_amount, { paisa: true })}</dd></div>
                    <div><dt className="text-[var(--ink-500)]">Add-ons</dt><dd className="tabular-nums">{rupees(quote.addons_amount, { paisa: true })}</dd></div>
                    <div><dt className="text-[var(--ink-500)]">Discount</dt><dd className="tabular-nums">{rupees(quote.discount, { paisa: true })}</dd></div>
                    <div><dt className="text-[var(--ink-500)]">To pay</dt><dd className="font-semibold tabular-nums text-[var(--ink-900)]">{rupees(quote.total, { paisa: true })}</dd></div>
                </dl>}
        </div>
    );
}
