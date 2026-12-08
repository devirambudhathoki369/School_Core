import { useEffect, useState } from "react";
import { ArrowRightStartOnRectangleIcon, ExclamationCircleIcon } from "@heroicons/react/24/outline";
import Support from "@/components/views/support";
import logout from "@/services/functions/auth/logout";
import { findSignedInRole, loginPathFor } from "@/methods/portalSignOut";
import { getMyPlan, requestPlan, rupees } from "@/services/functions/licensing";

/**
 * The screen a school lands on when its licence has run out.
 *
 * It used to be a dead end. The session is still valid — only the licence has
 * expired — so `RenewAlert` throws every signed-in page here, and with no way
 * to sign out the browser was stuck: going back to `/admin` re-validated the
 * same token and bounced straight back. Nobody could log in as another school,
 * or even as another user of the same one, without clearing site data. The auth
 * cookie is `httpOnly`, so only the server can drop it — which is exactly what
 * the sign-out button below asks it to do. Finding the role to sign out of is
 * shared with `/server_error`, the other page outside the portal that has to
 * end a session: `methods/portalSignOut.js`.
 */

function LicenseExpiredPage() {
    const [role, setRole] = useState(null);
    const [checking, setChecking] = useState(true);
    const [signingOut, setSigningOut] = useState(false);
    const [error, setError] = useState("");

    useEffect(() => {
        (async () => {
            const hint = new URLSearchParams(window.location.search).get("role");
            try {
                setRole(await findSignedInRole(hint));
            } catch (_) {
                setRole(null);
            }
            setChecking(false);
        })();
    }, []);

    async function signOut() {
        setError("");
        // No session found: there is nothing to end, so just leave the page.
        if (!role) {
            window.location.replace("/");
            return;
        }
        setSigningOut(true);
        const [status, message] = await logout({ role });
        if (status === 200) {
            // A full navigation, not a router push: the cookie is gone and the
            // login screen has to be rendered by a fresh page load.
            window.location.replace(loginPathFor(role));
            return;
        }
        setSigningOut(false);
        setError(message || "Could not sign out. Please try again.");
    }

    return (
        // The wording used to be "OOPS...," at 5xl in red over "Your license has
        // been expired !". An expired licence is an ordinary commercial fact,
        // not a crash — and the person reading this is a school administrator
        // who has done nothing wrong and cannot fix it from here. Every other
        // page in this product states a problem calmly and points at the way
        // out; this one now does too.
        <main className="pub-page flex w-full flex-col items-center justify-center gap-5 px-4 py-10">
            <section className="pub-card w-full max-w-2xl p-7 text-center sm:p-8">
                <p className="pub-eyebrow text-amber-600">Licence expired</p>
                <h1 className="pub-title mt-2 text-slate-900">
                    This school’s licence needs renewing
                </h1>
                <p className="pub-lede mt-3 text-slate-500">
                    The portal stays closed until it is renewed. Your data is safe and
                    nothing has been lost — get in touch using the details below and
                    we’ll get you back in.
                </p>
                {/* The way out. Without it this page is a trap: the session is
                    fine, so every route leads back here. */}
                <div className="mt-7">
                    <button type="button" onClick={signOut} disabled={checking || signingOut}
                        className="pub-btn pub-btn-primary">
                        <ArrowRightStartOnRectangleIcon className="h-5 w-5" />
                        {signingOut ? "Signing out…" : (checking ? "Please wait…" : "Sign out")}
                    </button>
                </div>
                <p className="mt-2 text-note text-slate-400">
                    Sign out to log in with another account.
                </p>
                {error &&
                    <div role="alert" className="pub-note pub-note-error mt-4">
                        <ExclamationCircleIcon aria-hidden="true" />
                        <span>{error}</span>
                    </div>
                }
            </section>
            {role === "admin" && <AskToRenew />}
            <div className="w-full max-w-2xl">
                <Support />
            </div>
        </main>
    )
}

/**
 * The school admin's way back in: what ended, what is owed, and asking the
 * provider to renew (POST /licensing/mine/requests). The licensing calls stay
 * open to a lapsed school's admin (`licence_exempt`); staff have none of them.
 */
function AskToRenew() {
    const [mine, setMine] = useState(null);
    const [choice, setChoice] = useState({ plan: "", months: "" });
    const [sending, setSending] = useState(false);
    const [note, setNote] = useState(null); // {ok, text}

    async function load() {
        const [status, , data] = await getMyPlan();
        if (status !== 200) { setMine(false); return; }
        setMine(data);
        const plan = data.plans.find((p) => p.id === data.licence.plan?.id) || data.plans[0];
        const months = plan ? (plan.prices["12"] ? "12" : Object.keys(plan.prices).sort((a, b) => b - a)[0]) : "";
        setChoice({ plan: plan ? String(plan.id) : "", months: months || "" });
    }
    useEffect(() => { load(); }, []);

    if (!mine) return null;
    const { licence, open_request: open } = mine;
    const plan = mine.plans.find((p) => String(p.id) === choice.plan);

    async function send(e) {
        e.preventDefault();
        if (sending || !plan) return;
        setSending(true);
        const [status, message] = await requestPlan({ plan: plan.id, months: Number(choice.months) });
        setSending(false);
        setNote({ ok: status === 200, text: message });
        if (status === 200) load();
    }

    const field = "mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-left text-slate-800";
    return (
        <section className="pub-card w-full max-w-2xl p-7 sm:p-8" aria-labelledby="renew-title">
            <h2 id="renew-title" className="text-lg font-semibold text-slate-900">
                {licence.trial ? "Your free trial has ended" : `${licence.plan?.name || "Your plan"} ended on ${licence.ends_on || "its renewal date"}`}
            </h2>
            {Number(mine.balance) > 0 &&
                <p className="mt-1 text-slate-600">Still to pay on earlier subscriptions: <strong>{rupees(mine.balance, { paisa: true })}</strong>.</p>}
            {open
                ? <p className="mt-4 rounded-lg bg-slate-50 px-4 py-3 text-slate-700">
                    You asked for <strong>{open.plan.name}</strong>, {open.term}, on {open.asked_on}. Your provider will be in touch.
                </p>
                : mine.plans.length > 0 &&
                <form onSubmit={send} className="mt-4 grid grid-cols-1 gap-3 text-left sm:grid-cols-[1fr_1fr_auto] sm:items-end">
                    <label className="text-sm font-medium text-slate-700">Plan
                        <select className={field} value={choice.plan} onChange={(e) => {
                            const next = mine.plans.find((p) => String(p.id) === e.target.value);
                            setChoice({ plan: e.target.value, months: next?.prices[choice.months] ? choice.months : Object.keys(next?.prices || {})[0] || "" });
                        }}>
                            {mine.plans.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                        </select>
                    </label>
                    <label className="text-sm font-medium text-slate-700">For
                        <select className={field} value={choice.months} onChange={(e) => setChoice((c) => ({ ...c, months: e.target.value }))}>
                            {mine.terms.filter((t) => plan?.prices[String(t.months)]).map((t) => (
                                <option key={t.months} value={t.months}>{t.label} · {rupees(plan.prices[String(t.months)])}</option>
                            ))}
                        </select>
                    </label>
                    <button type="submit" className="pub-btn pub-btn-primary" disabled={sending || !plan || !choice.months}>
                        {sending ? "Sending…" : "Ask to renew"}
                    </button>
                </form>}
            {note &&
                <p role={note.ok ? "status" : "alert"} className={`mt-3 text-sm ${note.ok ? "text-emerald-700" : "text-red-700"}`}>{note.text}</p>}
        </section>
    );
}

export default LicenseExpiredPage;
