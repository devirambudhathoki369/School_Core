import AttentionBox from "@/components/AttentionBox";
import { useAppContext } from "@/contexts/AppContext";
import { useEffect, useState } from "react";
import { bsDateLong } from "@/components/views/reports/dashboards/school/Today";

// When to start saying it, and how long a lapsed licence keeps working.
//
// The grace period is what makes the fix safe to ship: the old check compared
// the BS `renew_date` as if it were an AD date, so no school was ever warned or
// stopped. Correcting it all at once would have closed every school whose date
// had quietly passed, the moment it deployed. Instead a lapsed licence gets
// GRACE_DAYS of a warning that cannot be missed, and the superadmin console
// lists each one so the date can be renewed or corrected in that time.
const NEAR_DAYS = 30;
const GRACE_DAYS = 15;
const NEAR_INTERVAL = (60 * 1000) * 5;   // a dismissed reminder comes back every 5 minutes
const LAPSED_INTERVAL = (60 * 1000) * 2; // and a lapsed one every 2

/**
 * The days left are counted by the server in the BS calendar
 * (`renew_days_left`, main/methods/licence.py). Without that number -- an older
 * server mid-deploy, or a school with no date -- nothing is said and nobody is
 * locked out on a guess.
 */
export function licenceState(days) {
    if (typeof days !== "number" || Number.isNaN(days)) return { state: "unknown" };
    if (days < -GRACE_DAYS) return { state: "expired" };
    if (days < 0) return { state: "grace", lapsedFor: -days, locksIn: GRACE_DAYS + days };
    if (days <= NEAR_DAYS) return { state: "near", daysLeft: days };
    return { state: "current" };
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/**
 * Where the licence stands, from the server's own reading when it sent one
 * (`profile.licence`, licensing/services/licence.py: plans, free trials,
 * renewals back to back), else from the days left as before.
 */
export function profileLicence(profile) {
    const licence = profile?.licence;
    if (!licence?.state) return { ...licenceState(profile?.renew_days_left), trial: false };
    const days = licence.days_left;
    const grace = typeof licence.grace_days === "number" ? licence.grace_days : GRACE_DAYS;
    return {
        state: licence.state,
        trial: !!licence.trial,
        daysLeft: days,
        lapsedFor: typeof days === "number" ? -days : null,
        locksIn: typeof days === "number" ? grace + days : null,
        endsOn: licence.ends_on,
        planName: licence.plan?.name,
    };
}

function RenewAlert() {
    const { user: { user } } = useAppContext();
    const status = profileLicence(user?.profile);
    const [shown, setShown] = useState(null);
    const isAdmin = user?.role === "admin";

    useEffect(() => {
        if (status.state === "expired") {
            // Carry the role across. The licence screen offers a way out —
            // signing out — and `/auth/logout` needs to know which portal
            // this session belongs to. It can find that out on its own, but
            // handing it over saves the round-trips.
            const role = user?.role ? `?role=${encodeURIComponent(user.role)}` : '';
            window.location.href = `/license_expired${role}`;
            return;
        }
        setShown(status.state === "near" || status.state === "grace" ? status : null);
    }, [status.state, status.daysLeft]);

    if (!shown) return null;
    const ends = shown.endsOn || user?.profile?.renew_date;
    const on = bsDateLong(ends) || ends;
    // the admin can ask for the renewal from Plan & billing; staff ask the admin
    const next = isAdmin ? " Ask for it from Plan & billing." : " Let the school's admin know.";
    return (
        <div className="fixed top-1/4 left-1/2 z-50">
            {shown.state === "near" &&
                <AttentionBox interval={NEAR_INTERVAL}
                    title={shown.trial ? "Your free trial ends soon" : "Your licence is due for renewal"}
                    description={(shown.daysLeft === 0
                        ? `${shown.trial ? "The trial" : "It"} ends today (${on}).`
                        : `${shown.trial ? "The trial" : "It"} ends in ${plural(shown.daysLeft, "day")}, on ${on}.`)
                        + (shown.trial ? " Choose a plan to keep everything you have set up." : "") + next} />}
            {shown.state === "grace" &&
                <AttentionBox interval={LAPSED_INTERVAL} title="Your licence has lapsed"
                    description={`It was due on ${on}, ${plural(shown.lapsedFor, "day")} ago. ${shown.locksIn === 0
                        ? "The system closes after today"
                        : `The system closes in ${plural(shown.locksIn, "day")}`} unless it is renewed.${next}`} />}
        </div>
    )
}

export default RenewAlert;
