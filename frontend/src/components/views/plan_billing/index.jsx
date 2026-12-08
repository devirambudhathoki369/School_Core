import { useEffect, useId, useState } from "react";
import { Button, Dialog, DialogBody, DialogFooter, DialogHeader, IconButton } from "@material-tailwind/react";
import { CheckIcon, CreditCardIcon, MinusIcon, XMarkIcon } from "@heroicons/react/24/outline";

import { useAppContext } from "@/contexts/AppContext";
import { Section } from "@/components/sections";
import { SelectInput, TextInput } from "@/components/inputs";
import FormSaveButton from "@/components/buttons/FormSaveButton";
import Badge from "@/components/Badge";
import Loader from "@/components/Loader";
import { confirmAction } from "@/components/ConfirmDialog";
import useBackdropDismiss from "@/hooks/backdropDismiss";
import { Meter } from "@/components/views/reports/dashboards/school/Today";
import {
    daysText, getMyPlan, licenceLabel, licenceTone, requestPlan, rupees, withdrawPlanRequest,
} from "@/services/functions/licensing";

/**
 * PLAN & BILLING — the school admin's view of its SchoolCore subscription:
 * the plan it is on and until when, how full it is against the plan, what is
 * included, the other plans with their prices, what it has been billed and has
 * paid, and asking for a plan (a renewal or a change). The provider makes the
 * subscription; nothing here charges anyone.
 *
 * It stays open while the licence is lapsed: that is when it is most needed.
 */
export default function PlanAndBilling() {
    const { notification: { updateNotification } } = useAppContext();
    const [mine, setMine] = useState(null);
    const [asking, setAsking] = useState(null); // a plan

    async function load() {
        const [status, message, data] = await getMyPlan();
        if (status !== 200) { updateNotification(status, message); setMine(false); return; }
        setMine(data);
    }
    useEffect(() => { load(); }, []);

    async function onWithdraw(req) {
        const ok = await confirmAction({
            title: `Withdraw your request for ${req.plan.name}?`,
            body: "Your provider will no longer see it. You can ask again at any time.",
            confirmText: "Withdraw", cancelText: "Keep it", tone: "warning",
        });
        if (!ok) return;
        const [status, message] = await withdrawPlanRequest(req.id);
        updateNotification(status, message);
        if (status === 200) load();
    }

    if (mine === null) return <Loader />;
    if (mine === false) return <p className="p-6 text-[var(--ink-600)]">Your plan could not be loaded. Try again in a moment.</p>;

    const { licence, current, usage, limits, granted, plans, modules, core_features: core, open_request: openRequest } = mine;
    const has = new Set(granted.map((m) => m.code));
    const name = (code) => modules.find((m) => m.code === code)?.name || granted.find((m) => m.code === code)?.name || code;

    return (
        <>
            <section aria-label="Your plan" className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                <div className="app-dash-tile flex flex-col gap-2 rounded-xl bg-white p-5 lg:col-span-1">
                    <p className="text-[0.8125rem] text-[var(--ink-500)]">Your plan</p>
                    <p className="flex flex-wrap items-center gap-2">
                        <span className="text-[1.375rem] font-semibold text-[var(--ink-900)]">
                            {licence.plan?.name || (licence.custom ? "Custom plan" : "SchoolCore")}
                        </span>
                        <Badge tone={licenceTone(licence)}>{licenceLabel(licence)}</Badge>
                    </p>
                    <p className="text-[0.875rem] leading-6 text-[var(--ink-700)]">
                        {licence.ends_on ? <>{licence.trial ? "Free until" : "Paid up to"} <strong>{licence.ends_on}</strong> · {daysText(licence)}</> : "Ask your provider for your renewal date."}
                    </p>
                    <LicenceNote licence={licence} />
                </div>
                <Usage label="Students" hint="Studying now" used={usage.students} limit={limits.students} />
                <Usage label="Staff" hint="Employed now" used={usage.staff} limit={limits.staff} />
            </section>

            {openRequest &&
                <section role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-[var(--st-info-bg,#EEF2FF)] px-4 py-3 text-[0.875rem] text-[var(--st-info-ink,#1A3699)]">
                    <span>You asked for <strong>{openRequest.plan.name}</strong>, {openRequest.term}, on {openRequest.asked_on}. Your provider will be in touch.</span>
                    <Button size="sm" variant="text" onClick={() => onWithdraw(openRequest)}>Withdraw</Button>
                </section>}
            {!openRequest && mine.requests[0]?.status === 3 &&
                <section role="status" className="rounded-xl bg-[var(--st-warn-bg)] px-4 py-3 text-[0.875rem] leading-6 text-[var(--st-warn-ink)]">
                    Your request for {mine.requests[0].plan.name} was declined on {mine.requests[0].answered_on}: “{mine.requests[0].answer}”
                </section>}

            <Section title="What you have" grid={false}
                description="The facilities your plan gives you, beside what every SchoolCore school has.">
                <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
                    <div>
                        <p className="mb-2 text-[0.8125rem] font-semibold text-[var(--ink-700)]">In every plan</p>
                        <ul className="flex flex-col gap-1.5">
                            {core.map((f) => <Feature key={f} on>{f}</Feature>)}
                        </ul>
                    </div>
                    <div>
                        <p className="mb-2 text-[0.8125rem] font-semibold text-[var(--ink-700)]">Facilities</p>
                        <ul className="flex flex-col gap-1.5">
                            {granted.map((m) => <Feature key={m.code} on>{m.name}</Feature>)}
                            {modules.filter((m) => !has.has(m.code)).map((m) => (
                                <Feature key={m.code} on={false}>
                                    {m.name}
                                    {m.yearly_amount && <span className="ml-1 text-[var(--ink-500)]">· add-on, {rupees(m.yearly_amount)} a year</span>}
                                </Feature>
                            ))}
                        </ul>
                    </div>
                </div>
            </Section>

            <Section title="Plans" grid={false}
                description="Prices are for the term shown. Asking for a plan sends a request to your provider, who sets it up; nothing is charged here.">
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
                    {plans.map((plan) => {
                        const mineNow = licence.plan?.id === plan.id;
                        return (
                            <article key={plan.id} className={`flex flex-col gap-3 rounded-xl border p-4 ${mineNow ? "border-[var(--t-brand,#2F55D4)]" : "border-[var(--line-soft)]"}`}>
                                <header>
                                    <p className="flex items-center gap-2">
                                        <span className="text-[1.0625rem] font-semibold text-[var(--ink-900)]">{plan.name}</span>
                                        {mineNow && <Badge tone="info" dot={false}>Yours</Badge>}
                                    </p>
                                    {plan.description && <p className="mt-0.5 text-[0.8125rem] leading-5 text-[var(--ink-600)]">{plan.description}</p>}
                                </header>
                                <dl className="flex flex-col gap-0.5 text-[0.8125rem]">
                                    {mine.terms.filter((t) => plan.prices[String(t.months)]).map((t) => (
                                        <div key={t.months} className="flex justify-between gap-3">
                                            <dt className="text-[var(--ink-600)]">{t.label}</dt>
                                            <dd className="font-semibold tabular-nums text-[var(--ink-900)]">{rupees(plan.prices[String(t.months)])}</dd>
                                        </div>
                                    ))}
                                </dl>
                                <p className="text-[0.8125rem] text-[var(--ink-700)]">
                                    {plan.max_students ? `Up to ${plan.max_students.toLocaleString("en-IN")} students` : "Any number of students"}
                                    {" · "}
                                    {plan.max_staff ? `${plan.max_staff.toLocaleString("en-IN")} staff` : "any number of staff"}
                                </p>
                                <ul className="flex flex-1 flex-col gap-1">
                                    {plan.modules.length === 0 && <li className="text-[0.8125rem] text-[var(--ink-600)]">Everything in every plan</li>}
                                    {plan.modules.map((code) => <Feature key={code} on small>{name(code)}</Feature>)}
                                </ul>
                                <Button size="sm" color={mineNow ? "teal" : undefined} variant={mineNow ? "filled" : "outlined"}
                                    disabled={!!openRequest} onClick={() => setAsking(plan)}>
                                    {mineNow ? "Ask to renew" : "Ask for this plan"}
                                </Button>
                            </article>
                        );
                    })}
                </div>
            </Section>

            <Section title="Billing" grid={false} description="What each subscription came to and what has been paid against it.">
                <dl className="mb-4 flex flex-wrap gap-x-10 gap-y-2 text-[0.875rem]">
                    <div><dt className="text-[0.75rem] text-[var(--ink-500)]">Billed</dt><dd className="font-semibold tabular-nums">{rupees(mine.billed, { paisa: true })}</dd></div>
                    <div><dt className="text-[0.75rem] text-[var(--ink-500)]">Paid</dt><dd className="font-semibold tabular-nums">{rupees(mine.paid, { paisa: true })}</dd></div>
                    <div><dt className="text-[0.75rem] text-[var(--ink-500)]">Still to pay</dt>
                        <dd className={`font-semibold tabular-nums ${Number(mine.balance) > 0 ? "text-[var(--st-bad-ink)]" : ""}`}>{rupees(mine.balance, { paisa: true })}</dd></div>
                </dl>
                {mine.history.length === 0
                    ? <p className="text-[0.875rem] text-[var(--ink-600)]">Nothing billed through SchoolCore yet.</p>
                    : <div className="overflow-x-auto">
                        <table className="w-full min-w-[40rem] border-collapse text-[0.875rem]">
                            <caption className="sr-only">Subscriptions</caption>
                            <thead>
                                <tr className="border-b border-[var(--line-soft)] text-left text-[0.75rem] uppercase tracking-wide text-[var(--ink-500)]">
                                    <th scope="col" className="py-2 pr-3 font-semibold">Plan</th>
                                    <th scope="col" className="py-2 pr-3 font-semibold">Period</th>
                                    <th scope="col" className="py-2 pr-3 text-right font-semibold">Price</th>
                                    <th scope="col" className="py-2 pr-3 text-right font-semibold">Paid</th>
                                    <th scope="col" className="py-2 text-right font-semibold">Still to pay</th>
                                </tr>
                            </thead>
                            <tbody>
                                {mine.history.map((sub) => (
                                    <tr key={sub.id} className="border-b border-[var(--line-soft)] align-top">
                                        <td className="py-2.5 pr-3">
                                            <span className="font-semibold text-[var(--ink-900)]">{sub.plan_name}</span>
                                            {sub.trial && <span className="ml-2"><Badge tone="info" dot={false}>Free trial</Badge></span>}
                                            {current?.id === sub.id && <span className="ml-2"><Badge tone="success" dot={false}>Now</Badge></span>}
                                            {sub.when === "upcoming" && <span className="ml-2"><Badge tone="neutral" dot={false}>Next</Badge></span>}
                                            {sub.addons.length > 0 &&
                                                <span className="block text-[0.75rem] text-[var(--ink-500)]">With {sub.addons.map((a) => a.name).join(", ")}</span>}
                                        </td>
                                        <td className="py-2.5 pr-3 tabular-nums">{sub.starts_on} to {sub.ends_on}</td>
                                        <td className="py-2.5 pr-3 text-right tabular-nums">{sub.trial ? "Free" : rupees(sub.total, { paisa: true })}</td>
                                        <td className="py-2.5 pr-3 text-right tabular-nums">{sub.trial ? "–" : rupees(sub.paid, { paisa: true })}</td>
                                        <td className={`py-2.5 text-right tabular-nums ${Number(sub.balance) > 0 ? "font-semibold text-[var(--st-bad-ink)]" : "text-[var(--ink-600)]"}`}>
                                            {sub.trial ? "–" : rupees(sub.balance, { paisa: true })}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>}
            </Section>

            {asking &&
                <AskDialog plan={asking} terms={mine.terms} onClose={() => setAsking(null)} onSent={() => { setAsking(null); load(); }} />}
        </>
    );
}

function LicenceNote({ licence }) {
    const tone = "rounded-lg px-3 py-2 text-[0.8125rem] leading-5";
    if (licence.state === "grace") {
        return <p className={`${tone} bg-[var(--st-bad-bg)] text-[var(--st-bad-ink)]`}>
            Your subscription has ended. SchoolCore stays open until {licence.locks_on}; after that it closes until it is renewed. Nothing is deleted.
        </p>;
    }
    if (licence.state === "expired") {
        return <p className={`${tone} bg-[var(--st-bad-bg)] text-[var(--st-bad-ink)]`}>
            {licence.trial ? "Your free trial has ended." : "Your subscription has ended."} SchoolCore is closed to your staff until it is renewed. Your data is kept.
        </p>;
    }
    if (licence.state === "near") {
        return <p className={`${tone} bg-[var(--st-warn-bg)] text-[var(--st-warn-ink)]`}>
            {licence.trial ? "Your free trial ends soon. Ask for a plan to keep going." : "Renew before it ends to keep everything running."}
        </p>;
    }
    if (licence.trial) {
        return <p className={`${tone} bg-[var(--st-info-bg,#EEF2FF)] text-[var(--st-info-ink,#1A3699)]`}>
            You are on a free trial with everything in {licence.plan?.name || "the plan"}.
        </p>;
    }
    return null;
}

function Usage({ label, hint, used, limit }) {
    const share = limit ? (used / limit) * 100 : 0;
    const tone = share > 100 ? "var(--st-bad-ink)" : share >= 90 ? "var(--st-warn-ink)" : undefined;
    return (
        <div className="app-dash-tile flex flex-col gap-2 rounded-xl bg-white p-5">
            <p className="text-[0.8125rem] text-[var(--ink-500)]">{label} <span className="text-[var(--ink-400)]">· {hint}</span></p>
            <p className="flex items-baseline gap-1.5">
                <span className="text-[1.375rem] font-semibold tabular-nums text-[var(--ink-900)]">{used.toLocaleString("en-IN")}</span>
                <span className="text-[0.875rem] text-[var(--ink-600)]">{limit ? `of ${limit.toLocaleString("en-IN")} in your plan` : "no limit in your plan"}</span>
            </p>
            {limit ? <Meter share={share} tone={tone} /> : null}
            {limit && used >= limit &&
                <p className="text-[0.8125rem] leading-5 text-[var(--st-bad-ink)]">
                    Your plan is full: no more {label.toLowerCase()} can be added. A larger plan makes room.
                </p>}
        </div>
    );
}

function Feature({ on, small = false, children }) {
    const Icon = on ? CheckIcon : MinusIcon;
    return (
        <li className={`flex items-start gap-2 ${small ? "text-[0.8125rem]" : "text-[0.875rem]"} leading-5 ${on ? "text-[var(--ink-800,#1F2937)]" : "text-[var(--ink-500)]"}`}>
            <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${on ? "text-[var(--st-ok-ink)]" : ""}`} strokeWidth={2} aria-hidden="true" />
            <span><span className="sr-only">{on ? "Included: " : "Not included: "}</span>{children}</span>
        </li>
    );
}

function AskDialog({ plan, terms, onClose, onSent }) {
    const { notification: { updateNotification } } = useAppContext();
    const titleId = useId();
    const { panelRef, outsidePress } = useBackdropDismiss();
    const offered = terms.filter((t) => plan.prices[String(t.months)]);
    const [ask, setAsk] = useState({ months: String(offered.at(-1)?.months || ""), message: "" });
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState("");

    async function onSubmit(e) {
        e.preventDefault();
        if (saving) return;
        setSaving(true);
        setError("");
        const [status, message] = await requestPlan({ plan: plan.id, months: Number(ask.months), message: ask.message });
        setSaving(false);
        if (status !== 200) { setError(message); return; }
        updateNotification(status, message);
        onSent();
    }

    return (
        <Dialog ref={panelRef} open handler={onClose} size="sm" dismiss={{ outsidePress }} aria-labelledby={titleId}
            className="app-dialog app-dialog-narrow">
            <form onSubmit={onSubmit} className="flex min-h-0 flex-1 flex-col">
                <DialogHeader className="app-dialog-head">
                    <span className="app-dialog-chip" aria-hidden="true"><CreditCardIcon className="h-5 w-5" /></span>
                    <span className="min-w-0 flex-1 flex flex-col">
                        <span id={titleId} className="app-dialog-title truncate">Ask for {plan.name}</span>
                        <span className="app-dialog-sub truncate">Your provider sets it up and tells you how to pay</span>
                    </span>
                    <IconButton variant="text" size="sm" aria-label="Close" className="shrink-0 rounded-full" onClick={onClose}>
                        <XMarkIcon className="h-5 w-5" />
                    </IconButton>
                </DialogHeader>
                <DialogBody className="app-dialog-body">
                    <div className="mygrid !items-start !gap-x-5 !gap-y-4">
                        <SelectInput grid={12} value={ask.months} onChange={({ value }) => setAsk((a) => ({ ...a, months: value }))}
                            input={{ name: "months", label: "For", required: true,
                                options: offered.map((t) => ({ value: String(t.months), name: `${t.label} · ${rupees(plan.prices[String(t.months)])}` })) }} />
                        <TextInput grid={12} value={ask.message} onChange={({ value }) => setAsk((a) => ({ ...a, message: value }))}
                            input={{ name: "message", label: "Message", placeholder: "Anything your provider should know" }} />
                    </div>
                </DialogBody>
                <DialogFooter className="app-dialog-foot">
                    {error && <p role="alert" className="app-dialog-error"><span>{error}</span></p>}
                    <div className="app-actions app-dialog-actions">
                        <Button variant="text" type="button" onClick={onClose}>Cancel</Button>
                        <FormSaveButton saving={saving} custom={[saving, "Send request", "Sending..."]} />
                    </div>
                </DialogFooter>
            </form>
        </Dialog>
    );
}
