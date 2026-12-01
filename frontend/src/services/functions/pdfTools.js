import server from "../server";

const API = "/pdf-tools";

/** What went wrong, in words for the person: the server's own when it gave some. */
export async function reason(error, fallback = "Something went wrong. Try again.") {
    let data = error?.response?.data;
    if (data instanceof Blob) {
        try { data = JSON.parse(await data.text()); } catch { data = null; }
    }
    if (error?.response?.status === 429) return data?.message || "That is a lot at once. Wait a minute and try again.";
    if (error?.response?.status === 413) return "The files are too large for the server.";
    return data?.message || data?.detail || (error?.response ? fallback : "The server could not be reached. Check your connection.");
}

export async function getTools() {
    return (await server.get(`${API}/tools`)).data;
}

function jobForm(tool, files, options, assets) {
    const form = new FormData();
    form.append("tool", tool);
    // as a small file: a page full of drawing is longer than a form field may be
    form.append("options", new Blob([JSON.stringify(options || {})], { type: "application/json" }), "options.json");
    files.forEach((file) => form.append("files", file, file.name));
    (assets || []).forEach((asset, i) => form.append("assets", asset, asset.name || `picture-${i}.png`));
    return form;
}

export async function startJob(tool, files, options, assets, onSent) {
    const form = jobForm(tool, files, options, assets);
    const answer = await server.post(`${API}/jobs`, form, {
        onUploadProgress: (event) => onSent?.(event.total ? event.loaded / event.total : 0),
    });
    return answer.data.job;
}
export async function getJob(job) {
    return (await server.get(`${API}/jobs/${job}`)).data;
}
export async function getJobs() {
    return (await server.get(`${API}/jobs`)).data.jobs;
}
export async function deleteJob(job) {
    return server.delete(`${API}/jobs/${job}`);
}
export async function getResult(job, name) {
    return (await server.get(`${API}/jobs/${job}/files/${name}`, { responseType: "blob" })).data;
}

/** Start a job and wait for it. Resolves with the finished job, rejects with an Error whose message is for the person. */
export async function runJob(tool, files, options, assets, { onProgress, onStart, isCancelled } = {}) {
    let job;
    try {
        job = await startJob(tool, files, options, assets, (part) => onProgress?.({ status: "sending", part }));
    } catch (error) {
        throw new Error(await reason(error));
    }
    onStart?.(job);
    let misses = 0;
    for (let wait = 250; ; wait = Math.min(wait + 150, 1500)) {
        await new Promise((resolve) => setTimeout(resolve, wait));
        if (isCancelled?.()) return null;
        let state;
        try {
            state = await getJob(job);
            misses = 0;
        } catch (error) {
            // one lost answer is not a lost job
            if (error?.response?.status === 404 || ++misses > 5) throw new Error(await reason(error));
            continue;
        }
        if (state.status === "done") return state;
        if (state.status === "failed") throw new Error(state.message || "This could not be done.");
        onProgress?.(state);
    }
}

// --- workflows ---
export async function getWorkflows() {
    return (await server.get(`${API}/workflows`)).data.workflows;
}
export async function saveWorkflow(workflow) {
    const answer = workflow.id ? await server.put(`${API}/workflows`, workflow) : await server.post(`${API}/workflows`, workflow);
    return answer.data.workflow;
}
export async function deleteWorkflow(id) {
    return server.delete(`${API}/workflows?id=${id}`);
}

// --- scanning with a phone ---
export async function openScan() {
    return (await server.post(`${API}/scans`, {})).data;
}
export async function getScan(token) {
    return (await server.get(`${API}/scans`, { params: { token } })).data;
}
export async function getScanPhoto(token, name) {
    return (await server.get(`${API}/scans/photos/${name}`, { params: { token }, responseType: "blob" })).data;
}
export async function closeScan(token) {
    return server.delete(`${API}/scans`, { params: { token } });
}

// --- asking others to sign ---
export async function getSignRequests() {
    return (await server.get(`${API}/sign-requests`)).data;
}
export async function sendSignRequest({ file, title, message, days, signers }) {
    const form = new FormData();
    form.append("files", file, file.name);
    form.append("title", title);
    form.append("message", message || "");
    form.append("days", String(days || 14));
    form.append("signers", JSON.stringify(signers));
    return (await server.post(`${API}/sign-requests`, form)).data;
}
export async function newSignLink(id, signer) {
    return (await server.put(`${API}/sign-requests`, { id, signer })).data.links;
}
export async function removeSignRequest(id) {
    return (await server.delete(`${API}/sign-requests?id=${id}`)).data;
}
export async function getSignFile(id, which) {
    return (await server.get(`${API}/sign-requests/${id}/${which}`, { responseType: "blob" })).data;
}
