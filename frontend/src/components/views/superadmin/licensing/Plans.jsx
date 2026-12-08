import { useEffect, useId, useMemo, useState } from "react";
import { Button, Dialog, DialogBody, DialogFooter, DialogHeader, IconButton } from "@material-tailwind/react";
import { CheckIcon, MinusIcon, PencilSquareIcon, PlusIcon, RectangleStackIcon, TrashIcon, XMarkIcon } from "@heroicons/react/24/outline";

import { useAppContext } from "@/contexts/AppContext";
import { Section, ButtonsSecion } from "@/components/sections";
import { TextInput } from "@/components/inputs";
import Checkbox from "@/components/inputs/Checkbox";
import FormSaveButton from "@/components/buttons/FormSaveButton";
import Badge from "@/components/Badge";
import Loader from "@/components/Loader";
import EmptyState from "@/components/EmptyState";
import { confirmAction } from "@/components/ConfirmDialog";
import useBackdropDismiss from "@/hooks/backdropDismiss";
import { getCatalog, removePlan, rupees, saveAddonPrices, savePlan } from "@/services/functions/licensing";

/**
 * PLANS & PRICING — what the provider sells.
 *
 * A plan is a set of facilities, a price for each term (1, 3, 6 or 12 BS
 * months), how many students and staff it is for, and the free trial it offers.
 * A facility can also be sold on its own, as an add-on, at a yearly price.
 *
 * What a school HAS follows from this: change a plan's facilities here and
 * every school on it gets the change at once (licensing/services/entitlements).
 * Prices do not reach back: a subscription keeps the price it was agreed at.
 */

const EMPTY_PLAN = {
    name: "", code: "", description: "", max_students: "", max_staff: "", trial_days: "30",
    sort_order: "", is_public: true, is_active: true, prices: {}, modules: [],
};

export default function Plans() {
    const { notification: { updateNotification } } = useAppContext();
    const [catalog, setCatalog] = useState(null);
    const [editing, setEditing] = useState(null);

    async function load() {
        const [status, message, data] = await getCatalog();
        if (status !== 200) {
            updateNotification(status, message);
            setCatalog({ plans: [], modules: [], terms: [], core_features: [] });
            return;
        }
        setCatalog(data);
    }
    useEffect(() => { load(); }, []);

    async function onRemove(plan) {
        const used = plan.schools > 0;
        const ok = await confirmAction({
            tone: used ? "warning" : "danger",
            title: used ? `Retire ${plan.name}?` : `Delete ${plan.name}?`,
            body: used
                ? `${plan.schools} school${plan.schools === 1 ? " is" : "s are"} on it. They keep it until their subscription ends; it can no longer be chosen or asked for.`
                : "No school has ever had it, so it is deleted.",
            confirmText: used ? "Retire" : "Delete",
        });
        if (!ok) return;
        const [status, message] = await removePlan(plan.id);
        updateNotification(status, message);
        if (status === 200) load();
    }

    if (!catalog) return <Loader />;
    const { plans, modules, terms } = catalog;

    return (
        <>
            <Section title="Plans" grid={false}
                description="What each plan includes, what it costs for each term, and how large a school it is for. A change to what a plan includes reaches every school on it at once; a change of price applies to subscriptions made from now on."
                actions={[
                    <Button key="add" color="teal" size="sm" className="flex items-center gap-1" onClick={() => setEditing({ ...EMPTY_PLAN })}>
                        <PlusIcon className="h-4 w-4" strokeWidth={2.2} aria-hidden="true" /> Add plan
                    </Button>,
                ]}>
                {plans.length === 0
                    ? <EmptyState icon={RectangleStackIcon} title="No plans yet"
                        hint="Add the plans you sell: the facilities in each, its price for each term and its limits." />
                    : <div className="grid grid-cols-1 gap-3 md:grid-cols-2 2xl:grid-cols-4">
                        {plans.map((plan) => (
                            <PlanCard key={plan.id} plan={plan} modules={modules} terms={terms}
                                onEdit={() => setEditing({ ...plan, prices: { ...plan.prices } })} onRemove={() => onRemove(plan)} />
                        ))}
                    </div>}
            </Section>

            <AddonPrices modules={modules} onSaved={setCatalog} />

            <Section title="In every plan" grid={false}
                description="What every school gets whatever its plan. Shown to schools beside the plans, so they compare the whole of what they get.">
                <ul className="grid grid-cols-1 gap-x-6 gap-y-1.5 sm:grid-cols-2 lg:grid-cols-3">
                    {catalog.core_features.map((feature) => (
                        <li key={feature} className="flex items-start gap-2 text-[0.875rem] leading-5 text-[var(--ink-700)]">
                            <CheckIcon className="mt-0.5 h-4 w-4 shrink-0 text-[var(--st-ok-ink)]" aria-hidden="true" />
                            {feature}
                        </li>
                    ))}
                </ul>
            </Section>

            {editing &&
                <PlanDialog plan={editing} modules={modules} terms={terms} onClose={() => setEditing(null)}
                    onSaved={() => { setEditing(null); load(); }} />}
        </>
    );
}

function PlanCard({ plan, modules, terms, onEdit, onRemove }) {
    const yearly = plan.prices["12"];
    const others = terms.filter((t) => t.months !== 12 && plan.prices[String(t.months)]);
    return (
        <article className={`app-panel flex flex-col gap-4 rounded-xl border border-[var(--line-soft)] bg-white p-5 ${plan.is_active ? "" : "opacity-75"}`}>
            <header className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                    <h3 className="text-[1.0625rem] font-semibold leading-6 text-[var(--ink-900)]">{plan.name}</h3>
                    <p className="font-mono text-[0.75rem] text-[var(--ink-500)]">{plan.code}</p>
                </div>
                <div className="flex shrink-0 flex-wrap justify-end gap-1">
                    {!plan.is_active && <Badge tone="neutral" dot={false}>Retired</Badge>}
                    {plan.is_active && !plan.is_public && <Badge tone="info" dot={false}>Not shown to schools</Badge>}
                </div>
            </header>
            <div>
                {yearly
                    ? <p className="flex items-baseline gap-1.5">
                        <span className="text-[1.5rem] font-semibold leading-8 tabular-nums text-[var(--ink-900)]">{rupees(yearly)}</span>
                        <span className="text-[0.8125rem] text-[var(--ink-600)]">a year</span>
                    </p>
                    : <p className="text-[0.875rem] text-[var(--ink-600)]">Not sold by the year</p>}
                {others.length > 0 &&
                    <p className="mt-0.5 text-[0.8125rem] leading-5 text-[var(--ink-600)]">
                        {others.map((t) => `${rupees(plan.prices[String(t.months)])} for ${t.label}`).join(" · ")}
                    </p>}
            </div>
            {plan.description && <p className="text-[0.875rem] leading-5 text-[var(--ink-700)]">{plan.description}</p>}
            <dl className="grid grid-cols-3 gap-2 border-y border-[var(--line-soft)] py-3 text-[0.8125rem]">
                <div><dt className="text-[var(--ink-500)]">Students</dt><dd className="font-semibold tabular-nums text-[var(--ink-900)]">{plan.max_students ? plan.max_students.toLocaleString("en-IN") : "No limit"}</dd></div>
                <div><dt className="text-[var(--ink-500)]">Staff</dt><dd className="font-semibold tabular-nums text-[var(--ink-900)]">{plan.max_staff ? plan.max_staff.toLocaleString("en-IN") : "No limit"}</dd></div>
                <div><dt className="text-[var(--ink-500)]">Free trial</dt><dd className="font-semibold tabular-nums text-[var(--ink-900)]">{plan.trial_days ? `${plan.trial_days} days` : "None"}</dd></div>
            </dl>
            <ul className="flex flex-col gap-1.5">
                {modules.map((m) => {
                    const has = plan.modules.includes(m.code);
                    return (
                        <li key={m.code} className={`flex items-center gap-2 text-[0.875rem] leading-5 ${has ? "text-[var(--ink-900)]" : "text-[var(--ink-500)]"}`}>
                            {has
                                ? <CheckIcon className="h-4 w-4 shrink-0 text-[var(--st-ok-ink)]" aria-label="Included" />
                                : <MinusIcon className="h-4 w-4 shrink-0" aria-label="Not included" />}
                            {m.name}
                        </li>
                    );
                })}
            </ul>
            <footer className="mt-auto flex items-center justify-between gap-2 pt-1">
                <span className="text-[0.8125rem] text-[var(--ink-600)]">
                    {plan.schools ? `${plan.schools} school${plan.schools === 1 ? "" : "s"} on it` : "No school on it"}
                </span>
                <span className="flex gap-1">
                    <Button variant="outlined" size="sm" className="flex items-center gap-1 px-3" onClick={onEdit}>
                        <PencilSquareIcon className="h-4 w-4" aria-hidden="true" /> Edit
                    </Button>
                    {plan.is_active &&
                        <IconButton variant="text" size="sm" aria-label={plan.schools ? `Retire ${plan.name}` : `Delete ${plan.name}`} onClick={onRemove}>
                            <TrashIcon className="h-4 w-4" />
                        </IconButton>}
                </span>
            </footer>
        </article>
    );
}

function PlanDialog({ plan: initial, modules, terms, onClose, onSaved }) {
    const { notification: { updateNotification } } = useAppContext();
    const [plan, setPlan] = useState(() => ({
        ...initial,
        max_students: initial.max_students ?? "",
        max_staff: initial.max_staff ?? "",
        trial_days: String(initial.trial_days ?? ""),
        sort_order: initial.sort_order ?? "",
    }));
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState("");
    const titleId = useId();
    const { panelRef, outsidePress } = useBackdropDismiss();
    const isEdit = !!plan.id;

    const set = ({ name, value }) => setPlan((p) => ({ ...p, [name]: value }));
    const setPrice = (months) => ({ value }) => setPlan((p) => ({ ...p, prices: { ...p.prices, [months]: value } }));
    const toggle = (code) => setPlan((p) => ({
        ...p, modules: p.modules.includes(code) ? p.modules.filter((c) => c !== code) : [...p.modules, code],
    }));

    async function onSubmit(e) {
        e.preventDefault();
        if (saving) return;
        setSaving(true);
        setError("");
        const prices = Object.fromEntries(Object.entries(plan.prices).filter(([, v]) => String(v ?? "").trim() !== ""));
        const [status, message] = await savePlan({ ...plan, prices });
        setSaving(false);
        if (status !== 200) { setError(message); return; }
        updateNotification(status, message);
        onSaved();
    }

    return (
        <Dialog ref={panelRef} open handler={onClose} size="lg" dismiss={{ outsidePress }} aria-labelledby={titleId}
            className="app-dialog app-dialog-wide">
            <form onSubmit={onSubmit} className="flex min-h-0 flex-1 flex-col">
                <DialogHeader className="app-dialog-head">
                    <span className="app-dialog-chip" aria-hidden="true"><RectangleStackIcon className="h-5 w-5" /></span>
                    <span className="min-w-0 flex-1 flex flex-col">
                        <span id={titleId} className="app-dialog-title truncate">{isEdit ? `Edit ${initial.name}` : "Add plan"}</span>
                        <span className="app-dialog-sub truncate">
                            {isEdit && initial.schools ? `${initial.schools} school${initial.schools === 1 ? "" : "s"} on it get what it includes as soon as you save` : "Prices are in rupees; leave a term empty not to sell it"}
                        </span>
                    </span>
                    <IconButton variant="text" size="sm" aria-label="Close" className="shrink-0 rounded-full" onClick={onClose}>
                        <XMarkIcon className="h-5 w-5" />
                    </IconButton>
                </DialogHeader>
                <DialogBody className="app-dialog-body flex flex-col gap-y-5">
                    <div className="mygrid !items-start !gap-x-5 !gap-y-4">
                        <TextInput grid={8} value={plan.name} input={{ name: "name", label: "Name", required: true }} onChange={set} />
                        <TextInput value={plan.code} input={{ name: "code", label: "Code", required: true, placeholder: "standard" }} onChange={set} />
                        <TextInput grid={12} value={plan.description} input={{ name: "description", label: "Description" }} onChange={set} />
                        <TextInput value={plan.max_students} input={{ name: "max_students", label: "Student limit", type: "number", placeholder: "No limit" }} onChange={set}
                            info="Running students. Empty: no limit." />
                        <TextInput value={plan.max_staff} input={{ name: "max_staff", label: "Staff limit", type: "number", placeholder: "No limit" }} onChange={set}
                            info="Employed staff. Empty: no limit." />
                        <TextInput value={plan.trial_days} input={{ name: "trial_days", label: "Free trial (days)", type: "number", placeholder: "0" }} onChange={set}
                            info="Offered by default. 0: none (you can still give one)." />
                    </div>

                    <div role="group" aria-label="Prices">
                        <p className="app-dialog-group">Price for each term</p>
                        <div className="mygrid !items-start !gap-x-5 !gap-y-4">
                            {terms.map((t) => (
                                <TextInput key={t.months} grid={3} value={plan.prices[String(t.months)] ?? ""}
                                    input={{ name: `price_${t.months}`, label: t.label, placeholder: "Not sold" }}
                                    onChange={setPrice(String(t.months))} />
                            ))}
                        </div>
                    </div>

                    <div role="group" aria-label="Facilities">
                        <p className="app-dialog-group">Facilities it includes</p>
                        <div className="mygrid !items-start !gap-x-5 !gap-y-2">
                            {modules.map((m) => (
                                <div key={m.code} className="app-dialog-flag sm:col-span-6">
                                    <Checkbox name={m.code} checked={plan.modules.includes(m.code)} text={m.name} onClick={() => toggle(m.code)} />
                                </div>
                            ))}
                        </div>
                    </div>

                    <div role="group" aria-label="Options">
                        <p className="app-dialog-group">Options</p>
                        <div className="mygrid !items-start !gap-x-5 !gap-y-2">
                            <div className="app-dialog-flag sm:col-span-6">
                                <Checkbox name="is_public" checked={plan.is_public} text="Shown to schools"
                                    description="Listed on every school's Plan & billing page, to compare and ask for."
                                    onClick={() => set({ name: "is_public", value: !plan.is_public })} />
                            </div>
                            <div className="app-dialog-flag sm:col-span-6">
                                <Checkbox name="is_active" checked={plan.is_active} text="Can be chosen"
                                    description="Off: retired. Schools on it keep it until their subscription ends."
                                    onClick={() => set({ name: "is_active", value: !plan.is_active })} />
                            </div>
                        </div>
                    </div>
                </DialogBody>
                <DialogFooter className="app-dialog-foot">
                    {error && <p role="alert" className="app-dialog-error"><span>{error}</span></p>}
                    <div className="app-actions app-dialog-actions">
                        <Button variant="text" type="button" onClick={onClose}>Cancel</Button>
                        <FormSaveButton saving={saving} isUpdate={isEdit} />
                    </div>
                </DialogFooter>
            </form>
        </Dialog>
    );
}

function AddonPrices({ modules, onSaved }) {
    const { notification: { updateNotification } } = useAppContext();
    const initial = useMemo(() => modules.map((m) => ({
        module: m.code, name: m.name, yearly_amount: m.yearly_amount ?? "", is_offered: m.is_offered,
    })), [modules]);
    const [rows, setRows] = useState(initial);
    const [saving, setSaving] = useState(false);
    useEffect(() => setRows(initial), [initial]);

    const change = (code, patch) => setRows((list) => list.map((r) => r.module === code ? { ...r, ...patch } : r));

    async function onSave(e) {
        e.preventDefault();
        if (saving) return;
        setSaving(true);
        const [status, message, data] = await saveAddonPrices(rows.map(({ module, yearly_amount, is_offered }) => ({
            module, yearly_amount: String(yearly_amount).trim() === "" ? null : yearly_amount, is_offered,
        })));
        setSaving(false);
        updateNotification(status, message);
        if (status === 200 && data) onSaved(data);
    }

    return (
        <Section title="Add-ons" grid={false}
            description="A facility sold on its own, beside a plan that leaves it out. The yearly price is shared out by months for a shorter term; it can be changed on each subscription.">
            <form onSubmit={onSave}>
            <div className="app-table-card overflow-x-auto rounded-xl border border-[var(--line-soft)] bg-white">
                <table className="w-full border-collapse text-[0.875rem]">
                    <thead>
                        <tr className="bg-[var(--surface-2,#F9FAFB)] text-left text-[0.75rem] font-semibold text-[var(--ink-600)]">
                            <th scope="col" className="px-4 py-2.5">Facility</th>
                            <th scope="col" className="px-4 py-2.5 w-48">Yearly price (Rs.)</th>
                            <th scope="col" className="px-4 py-2.5 w-40">Sold on its own</th>
                        </tr>
                    </thead>
                    <tbody>
                        {rows.map((r) => (
                            <tr key={r.module} className="border-t border-[var(--line-soft)]">
                                <th scope="row" className="px-4 py-2 text-left font-medium text-[var(--ink-900)]">{r.name}</th>
                                <td className="px-4 py-2">
                                    <input aria-label={`${r.name} yearly price`} inputMode="decimal" value={r.yearly_amount}
                                        onChange={(e) => change(r.module, { yearly_amount: e.target.value })}
                                        placeholder="Not priced"
                                        className="app-field-shell w-full rounded-[7px] border border-blue-gray-200 bg-white px-2 py-1.5 text-right tabular-nums focus:outline-none focus:ring-2 focus:ring-teal-400/40" />
                                </td>
                                <td className="px-4 py-2">
                                    <Checkbox name={`offered_${r.module}`} checked={r.is_offered} text={r.is_offered ? "Yes" : "No"}
                                        onClick={() => change(r.module, { is_offered: !r.is_offered })} />
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
            <ButtonsSecion className="mt-3">
                <FormSaveButton saving={saving} />
            </ButtonsSecion>
            </form>
        </Section>
    );
}
