// The two pages that open without signing in. Plain fetch, not the portal's
// client: no session travels with these calls, and a refusal must not look like
// an ended one.
const BASE = process.env.NEXT_PUBLIC_BASE_URL || process.env.NEXT_PUBLIC_BASE_LOCAL_URL;

async function call(path, options = {}) {
    let answer;
    try {
        answer = await fetch(`${BASE}/pdf-tools/public/${path}`, { credentials: "omit", ...options });
    } catch {
        throw new Error("The server could not be reached. Check your connection.");
    }
    if (options.blob && answer.ok) return answer.blob();
    const data = await answer.json().catch(() => ({}));
    if (!answer.ok) {
        const error = new Error(data.message || data.detail || "Something went wrong. Try again.");
        error.status = answer.status;
        throw error;
    }
    return data;
}

export const getPublicScan = (token) => call(`scan/${encodeURIComponent(token)}`);
export function sendScanPhoto(token, photo) {
    const body = new FormData();
    body.append("photo", photo, photo.name || "photo.jpg");
    return call(`scan/${encodeURIComponent(token)}`, { method: "POST", body });
}
export const getPublicSign = (token) => call(`sign/${encodeURIComponent(token)}`);
export const getPublicSignFile = (token) => call(`sign/${encodeURIComponent(token)}/file`, { blob: true });
export function sendSignature(token, { name, signature, answers }) {
    const body = new FormData();
    body.append("name", name);
    body.append("agree", "true");
    body.append("answers", JSON.stringify(answers || {}));
    body.append("signature", signature, "signature.png");
    return call(`sign/${encodeURIComponent(token)}`, { method: "POST", body });
}
export const declineSignature = (token, why) => call(`sign/${encodeURIComponent(token)}?reason=${encodeURIComponent(why || "")}`, { method: "DELETE" });
