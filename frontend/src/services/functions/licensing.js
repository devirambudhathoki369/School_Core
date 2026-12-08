import server from "../server";

/**
 * Plans, subscriptions, free trials, payments and requests (backend licensing/).
 *
 * Every call answers [status, message, data], like the rest of services/, but
 * sends the body as it is: the shared helpers strip empty fields, which here
 * would turn "no student limit" into "keep the old limit".
 */
const BASE = "/licensing";

function done(res) {
    return [res?.status || 200, res?.data?.message, res?.data];
}
function failed(e) {
    const data = e?.response?.data;
    return [e?.response?.status || 400, data?.message || data?.detail || e?.message || "Something went wrong.", data || null];
}
async function get(path, params) {
    try { return done(await server.get(`${BASE}${path}`, { params })); } catch (e) { return failed(e); }
}
async function post(path, body = {}) {
    try { return done(await server.post(`${BASE}${path}`, body)); } catch (e) { return failed(e); }
}
async function put(path, body = {}) {
    try { return done(await server.put(`${BASE}${path}`, body)); } catch (e) { return failed(e); }
}
async function remove(path, params) {
    try { return done(await server.delete(`${BASE}${path}`, { params })); } catch (e) { return failed(e); }
}

// the provider (superadmin)
export const getCatalog = () => get("/catalog");
export const savePlan = (plan) => plan?.id ? put("/plans", plan) : post("/plans", plan);
export const removePlan = (id) => remove("/plans", { id });
export const saveAddonPrices = (rows) => put("/addon-prices", { rows });
export const getLicensingSchools = () => get("/schools");
export const getLicensingSchool = (id) => get("/schools", { school: id });
export const quoteSubscription = (terms) => post("/quote", terms);
export const saveSubscription = (terms) => terms?.id ? put("/subscriptions", terms) : post("/subscriptions", terms);
export const cancelSubscription = (id, reason) => post("/subscriptions/cancel", { id, reason });
export const recordPayment = (subscription, payment) => post("/payments", { ...payment, subscription });
export const voidPayment = (id, reason) => post("/payments/void", { id, reason });
export const getPlanRequests = (status) => get("/requests", status ? { status } : undefined);
export const declinePlanRequest = (id, answer) => post("/requests/decline", { id, answer });

// the school (its admin)
export const getMyPlan = () => get("/mine");
export const requestPlan = (request) => post("/mine/requests", request);
export const withdrawPlanRequest = (id) => post("/mine/requests/withdraw", { id });

/** Rupees as the rest of the app writes them: "Rs. 1,60,000". */
export function rupees(value, { paisa = false } = {}) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "–";
    return `Rs. ${n.toLocaleString("en-IN", { minimumFractionDigits: paisa ? 2 : 0, maximumFractionDigits: 2 })}`;
}

/** What a licence state is called, and the badge tone it takes. */
export const LICENCE_STATES = {
    current: { label: "Current", tone: "success" },
    near: { label: "Due soon", tone: "warning" },
    grace: { label: "Lapsed, in grace", tone: "danger" },
    expired: { label: "Expired", tone: "danger" },
    not_started: { label: "Not started", tone: "neutral" },
    unknown: { label: "No date", tone: "neutral" },
};

export function licenceLabel(licence) {
    if (!licence) return "";
    if (licence.trial && (licence.state === "current" || licence.state === "near")) return "Free trial";
    if (licence.trial && licence.state === "expired") return "Trial ended";
    return LICENCE_STATES[licence.state]?.label || licence.state;
}
export function licenceTone(licence) {
    if (!licence) return "neutral";
    if (licence.trial && (licence.state === "current" || licence.state === "near")) return "info";
    return LICENCE_STATES[licence.state]?.tone || "neutral";
}

export const plural = (n, word) => `${Number(n).toLocaleString("en-IN")} ${word}${Number(n) === 1 ? "" : "s"}`;

/** "34 days left", "today is the last day", "lapsed 3 days ago". */
export function daysText(licence) {
    const d = licence?.days_left;
    if (typeof d !== "number") return licence?.state === "not_started" ? `Starts ${licence?.starts_on}` : "";
    if (d > 0) return `${plural(d, "day")} left`;
    if (d === 0) return "Last day today";
    return `Lapsed ${plural(-d, "day")} ago`;
}
