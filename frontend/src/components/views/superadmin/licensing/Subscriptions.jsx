import { useEffect, useMemo, useState } from "react";
import { Button } from "@material-tailwind/react";
import {
    BanknotesIcon, BuildingOffice2Icon, ClockIcon, ExclamationTriangleIcon, InboxArrowDownIcon, MagnifyingGlassIcon, GiftIcon,
} from "@heroicons/react/24/outline";

import { useAppContext } from "@/contexts/AppContext";
import { Section } from "@/components/sections";
import Badge from "@/components/Badge";
import Loader from "@/components/Loader";
import EmptyState from "@/components/EmptyState";
import { confirmAction } from "@/components/ConfirmDialog";
import { Meter, Tile } from "@/components/views/reports/dashboards/school/Today";
import {
    daysText, declinePlanRequest, getCatalog, getLicensingSchools, licenceLabel, licenceTone, rupees,
} from "@/services/functions/licensing";
import SchoolLicenceDialog from "./SchoolLicenceDialog";

/**
 * SUBSCRIPTIONS — every school's licence in one list: its plan, where it
 * stands, how full it is against the plan, and what it still owes. The waiting
 * requests sit on top. A row opens the school, where subscriptions, free
 * trials and payments are made (SchoolLicenceDialog).
 */

const FILTERS = [
    { key: "all", label: "All", test: () => true },
    { key: "attention", label: "Needs attention", test: (r) => ["near", "grace", "expired", "unknown"].includes(r.licence.state) || !!r.request },
    { key: "trial", label: "On a free trial", test: (r) => r.licence.trial && !r.licence.blocked },
    { key: "owing", label: "Owing", test: (r) => Number(r.balance) > 0 },
    { key: "unmanaged", label: "No subscription", test: (r) => !r.managed },
];

export default function Subscriptions() {
    const { notification: { updateNotification } } = useAppContext();
    const [rows, setRows] = useState(null);
    const [catalog, setCatalog] = useState(null);
    const [filter, setFilter] = useState("all");
    const [search, setSearch] = useState("");
    const [open, setOpen] = useState(null); // school id

    async function load() {
        const [[s1, m1, schools], [s2, m2, cat]] = await Promise.all([getLicensingSchools(), getCatalog()]);
        if (s1 !== 200) updateNotification(s1, m1);
        if (s2 !== 200) updateNotification(s2, m2);
        setRows(s1 === 200 ? schools : []);
        setCatalog(s2 === 200 ? cat : { plans: [], modules: [], terms: [], payment_methods: [], trial_max_days: 365 });
    }
    useEffect(() => { load(); }, []);

    const counts = useMemo(() => {
        const list = rows || [];
        return {
            onPlan: list.filter((r) => r.managed && !r.licence.trial && !r.licence.blocked).length,
            trials: list.filter((r) => r.licence.trial && !r.licence.blocked).length,
            near: list.filter((r) => r.licence.state === "near").length,
            lapsed: list.filter((r) => ["grace", "expired"].includes(r.licence.state)).length,
            owed: list.reduce((sum, r) => sum + Math.max(0, Number(r.balance) || 0), 0),
            owing: list.filter((r) => Number(r.balance) > 0).length,
        };
    }, [rows]);

    const shown = useMemo(() => {
        const test = FILTERS.find((f) => f.key === filter)?.test || (() => true);
        const q = search.trim().toLowerCase();
        return (rows || []).filter((r) => test(r) && (!q || `${r.school.name} ${r.school.address || ""} ${r.licence.plan?.name || ""}`.toLowerCase().includes(q)));
    }, [rows, filter, search]);

    async function onDecline(req) {
        const answer = await confirmAction({
            tone: "warning",
            title: `Decline ${req.school_name}'s request for ${req.plan.name}?`,
            body: "The school sees your answer on its Plan & billing page.",
            confirmText: "Decline", cancelText: "Back", askReason: "Your answer to the school",
        });
        if (!answer) return;
        const [status, message] = await declinePlanRequest(req.id, answer);
        updateNotification(status, message);
        if (status === 200) load();
    }

    if (!rows || !catalog) return <Loader />;
    const waiting = rows.filter((r) => r.request);

    return (
        <>
            <section aria-label="Summary" className="grid grid-cols-2 gap-3 lg:grid-cols-5">
                <Tile label="On a subscription" Icon={BuildingOffice2Icon}><Figure n={counts.onPlan} of={rows.length} /></Tile>
                <Tile label="On a free trial" Icon={GiftIcon}><Figure n={counts.trials} /></Tile>
                <Tile label="Due within 30 days" Icon={ClockIcon}><Figure n={counts.near} /></Tile>
                <Tile label="Lapsed" Icon={ExclamationTriangleIcon}><Figure n={counts.lapsed} /></Tile>
                <Tile label="Still to be paid" Icon={BanknotesIcon}>
                    <span className="text-[1.375rem] font-semibold tabular-nums text-[var(--ink-900)]">{rupees(counts.owed)}</span>
                    <span className="text-[0.8125rem] text-[var(--ink-600)]">by {counts.owing} school{counts.owing === 1 ? "" : "s"}</span>
                </Tile>
            </section>

            {waiting.length > 0 &&
                <Section title="Waiting requests" grid={false}
                    description="Schools asking for a plan from their Plan & billing page. Making one opens the subscription form with what they asked for.">
                    <ul className="flex flex-col divide-y divide-[var(--line-soft)]">
                        {waiting.map(({ school, request: req }) => (
                            <li key={req.id} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
                                <div className="flex min-w-0 items-start gap-3">
                                    <InboxArrowDownIcon className="mt-0.5 h-5 w-5 shrink-0 text-[var(--ink-500)]" aria-hidden="true" />
                                    <div className="min-w-0">
                                        <p className="text-[0.9375rem] font-semibold text-[var(--ink-900)]">{school.name}</p>
                                        <p className="text-[0.8125rem] leading-5 text-[var(--ink-600)]">
                                            {req.plan.name}, {req.term} · asked on {req.asked_on}
                                            {req.message ? ` · “${req.message}”` : ""}
                                        </p>
                                    </div>
                                </div>
                                <div className="flex gap-2">
                                    <Button size="sm" variant="text" onClick={() => onDecline({ ...req, school_name: school.name })}>Decline</Button>
                                    <Button size="sm" color="teal" onClick={() => setOpen(school.id)}>Open</Button>
                                </div>
                            </li>
                        ))}
                    </ul>
                </Section>}

            <Section title="Schools" grid={false}
                description="Where each school's licence stands. A school whose licence has lapsed past its grace days is closed to its users until it is renewed; its data is kept.">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
                    <div role="tablist" aria-label="Show" className="flex flex-wrap gap-1.5">
                        {FILTERS.map((f) => {
                            const n = rows.filter(f.test).length;
                            return (
                                <button key={f.key} type="button" role="tab" aria-selected={filter === f.key} onClick={() => setFilter(f.key)}
                                    className={`rounded-full border px-3 py-1 text-[0.8125rem] font-semibold transition ${filter === f.key
                                        ? "border-[var(--t-brand,#2F55D4)] bg-[var(--t-brand-tint,#EEF2FF)] text-[var(--t-brand-ink,#1A3699)]"
                                        : "border-[var(--line-soft)] bg-white text-[var(--ink-600)] hover:bg-[var(--line-soft)]"}`}>
                                    {f.label} <span className="tabular-nums font-normal">{n}</span>
                                </button>
                            );
                        })}
                    </div>
                    <label className="app-table-search flex items-center gap-2 rounded-lg border border-[var(--line-soft)] bg-white px-2.5 py-1.5">
                        <MagnifyingGlassIcon className="h-4 w-4" aria-hidden="true" />
                        <span className="sr-only">Search schools</span>
                        <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="School, place or plan"
                            className="w-48 bg-transparent text-[0.875rem] focus:outline-none" />
                    </label>
                </div>
                {shown.length === 0
                    ? <EmptyState icon={BuildingOffice2Icon} title="No school here" hint="Try another filter or search." />
                    : <div className="overflow-x-auto">
                        <table className="w-full min-w-[56rem] border-collapse text-[0.875rem]">
                            <caption className="sr-only">Schools and their licences</caption>
                            <thead>
                                <tr className="border-b border-[var(--line-soft)] text-left text-[0.75rem] uppercase tracking-wide text-[var(--ink-500)]">
                                    <th scope="col" className="py-2 pr-3 font-semibold">School</th>
                                    <th scope="col" className="py-2 pr-3 font-semibold">Plan</th>
                                    <th scope="col" className="py-2 pr-3 font-semibold">Licence</th>
                                    <th scope="col" className="py-2 pr-3 font-semibold">Paid up to</th>
                                    <th scope="col" className="py-2 pr-3 font-semibold">Students</th>
                                    <th scope="col" className="py-2 pr-3 text-right font-semibold">Still to pay</th>
                                    <th scope="col" className="py-2"><span className="sr-only">Open</span></th>
                                </tr>
                            </thead>
                            <tbody>
                                {shown.map((r) => (
                                    <tr key={r.school.id} className="cursor-pointer border-b border-[var(--line-soft)] hover:bg-[var(--canvas,#F5F7FC)]"
                                        onClick={() => setOpen(r.school.id)}>
                                        <td className="py-2.5 pr-3">
                                            <p className="font-semibold text-[var(--ink-900)]">{r.school.name}</p>
                                            <p className="text-[0.75rem] text-[var(--ink-500)]">
                                                {[r.school.address, r.school.test_account ? "Test account" : null, r.school.is_active ? null : "Switched off"].filter(Boolean).join(" · ")}
                                            </p>
                                        </td>
                                        <td className="py-2.5 pr-3">
                                            {r.licence.plan?.name || (r.licence.custom ? "Custom" : <span className="text-[var(--ink-500)]">None</span>)}
                                            {r.request && <span className="ml-2"><Badge tone="warning" dot={false}>Asked</Badge></span>}
                                        </td>
                                        <td className="py-2.5 pr-3"><Badge tone={licenceTone(r.licence)}>{licenceLabel(r.licence)}</Badge></td>
                                        <td className="py-2.5 pr-3 tabular-nums">
                                            {r.licence.ends_on || "–"}
                                            <span className="block text-[0.75rem] text-[var(--ink-500)]">{daysText(r.licence)}</span>
                                        </td>
                                        <td className="py-2.5 pr-3">
                                            <StudentsCell used={r.usage.students} limit={r.limits.students} />
                                        </td>
                                        <td className={`py-2.5 pr-3 text-right tabular-nums ${Number(r.balance) > 0 ? "font-semibold text-[var(--st-bad-ink)]" : "text-[var(--ink-600)]"}`}>
                                            {Number(r.balance) > 0 ? rupees(r.balance) : "–"}
                                        </td>
                                        <td className="py-2.5 text-right">
                                            <Button size="sm" variant="text" onClick={(e) => { e.stopPropagation(); setOpen(r.school.id); }}
                                                aria-label={`Open ${r.school.name}`}>Open</Button>
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>}
            </Section>

            {open &&
                <SchoolLicenceDialog schoolId={open} catalog={catalog} onClose={() => setOpen(null)} onChanged={load} />}
        </>
    );
}

function Figure({ n, of }) {
    return (
        <span className="flex items-baseline gap-1.5">
            <span className="text-[1.375rem] font-semibold tabular-nums text-[var(--ink-900)]">{n.toLocaleString("en-IN")}</span>
            {of !== undefined && <span className="text-[0.8125rem] text-[var(--ink-600)]">of {of}</span>}
        </span>
    );
}

function StudentsCell({ used, limit }) {
    if (!limit) return <span className="tabular-nums">{used.toLocaleString("en-IN")}</span>;
    const over = used > limit;
    return (
        <span className="flex w-36 flex-col gap-1">
            <span className={`tabular-nums text-[0.8125rem] ${over ? "font-semibold text-[var(--st-bad-ink)]" : ""}`}>
                {used.toLocaleString("en-IN")} of {limit.toLocaleString("en-IN")}
            </span>
            <Meter share={(used / limit) * 100} tone={over ? "var(--st-bad-ink)" : undefined} />
        </span>
    );
}
