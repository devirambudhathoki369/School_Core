import { __fetch, __update } from ".";

/**
 * Per-school mobile app listing details.
 *
 * Each school that takes the mobile product gets its own Play build, and each
 * of those listings needs a privacy policy that names it. `fetchAppListing` is
 * what the policy page calls from `getServerSideProps` — deliberately a bare
 * `fetch`, not the shared axios instance, because that instance is built for
 * the browser (cookies, CSRF header) and this call runs on the server for a
 * visitor who has no session at all.
 */

const LISTING = "/api/app/listing";

/**
 * Where the SERVER-side lookup goes.
 *
 * `INTERNAL_API_URL` first: the frontend's server reaches the API over the
 * internal network (compose.yaml sets `http://backend:8000`), so a CDN in front
 * of the public address can never challenge the server's own requests.
 *
 * Unset in development, which is correct: there the public URL is already the
 * local backend.
 */
const BASE_URL =
    process.env.INTERNAL_API_URL ||
    process.env.NEXT_PUBLIC_BASE_URL ||
    process.env.NEXT_PUBLIC_BASE_LOCAL_URL;

/**
 * Read one school's app identity, server-side.
 *
 * Returns `null` for a missing id, an unknown school, or an unreachable API —
 * the caller then renders the generic SchoolCore policy. A policy page that
 * fails to render is a failed Play review, so nothing in here is allowed to
 * throw.
 *
 * @param {string|number} schoolId
 */
export async function fetchAppListing(schoolId) {
    const id = String(schoolId ?? "").trim();
    if (!id || !/^\d+$/.test(id)) return null;

    try {
        const res = await fetch(
            `${BASE_URL}${LISTING}/public?school=${encodeURIComponent(id)}`,
            { headers: { Accept: "application/json" } }
        );
        if (!res.ok) return null;
        const data = await res.json();
        return data && data.app_name ? data : null;
    } catch {
        return null;
    }
}

/** Superadmin: every app school's listing, or one of them. */
export async function getAppListings(schoolId) {
    return __fetch(LISTING, schoolId ? { school: schoolId } : undefined);
}

/** Superadmin: save one school's listing. */
export async function updateAppListing(payload) {
    // `clean = false`: a deliberately blanked override must reach the API, or
    // clearing a custom app name would silently keep the old one.
    return __update(LISTING, payload, false);
}
