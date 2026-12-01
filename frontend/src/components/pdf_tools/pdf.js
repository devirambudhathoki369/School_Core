import { useEffect, useState } from "react";

const PLACE = "/pdfjs/";
const VERSION = "4.10.38";
let loading = null;

/** pdf.js, loaded the first time a page has to be drawn (scripts/copy-pdfjs.js puts it there). */
export function pdfjs() {
    if (!loading) {
        loading = import(/* webpackIgnore: true */ `${PLACE}pdf.min.mjs?v=${VERSION}`).then((lib) => {
            lib.GlobalWorkerOptions.workerSrc = `${PLACE}pdf.worker.min.mjs?v=${VERSION}`;
            return lib;
        }).catch((error) => { loading = null; throw error; });
    }
    return loading;
}

export async function openPdf(blob) {
    const lib = await pdfjs();
    const data = new Uint8Array(await blob.arrayBuffer());
    const task = lib.getDocument({
        data, isEvalSupported: false, cMapUrl: `${PLACE}cmaps/`, cMapPacked: true, standardFontDataUrl: `${PLACE}standard_fonts/`,
    });
    try {
        return await task.promise;
    } catch (error) {
        if (error?.name === "PasswordException") throw new Error("This file is locked with a password. Use Unlock PDF first.");
        throw new Error("This file could not be opened as a PDF. Try Repair PDF on it.");
    }
}

/** { doc, pages: [{w, h}], error } for a file, in points as the page is shown. */
export function usePdf(file) {
    const [state, setState] = useState({ doc: null, pages: [], error: "" });
    useEffect(() => {
        let gone = false, opened = null;
        setState({ doc: null, pages: [], error: "" });
        if (!file) return undefined;
        (async () => {
            try {
                opened = await openPdf(file);
                if (gone) return void opened.destroy();
                const pages = [];
                for (let n = 1; n <= opened.numPages; n++) {
                    const view = (await opened.getPage(n)).getViewport({ scale: 1 });
                    pages.push({ w: view.width, h: view.height });
                    if (gone) return;
                }
                setState({ doc: opened, pages, error: "" });
            } catch (error) {
                if (!gone) setState({ doc: null, pages: [], error: error.message });
            }
        })();
        return () => { gone = true; opened?.destroy?.(); };
    }, [file]);
    return state;
}

export function save(blob, name) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export function sizeOf(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
    return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

let nextId = 1;
export const newId = () => nextId++;

/** Files a finished job hands to the next tool. */
let handed = [];
export function handOver(files) { handed = files; }
export function takeOver() { const files = handed; handed = []; return files; }
