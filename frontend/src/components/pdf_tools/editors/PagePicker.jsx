import { useMemo } from "react";
import PageCanvas from "../PageCanvas";
import { usePdf } from "../pdf";
import styles from "../pdfTools.module.css";

/** "1-3, 5" -> a set of page numbers from 0; null when it cannot be read. */
export function readPages(text, total) {
    const found = new Set();
    for (const part of String(text || "").split(/[;,\s]+/).filter(Boolean)) {
        const match = part.match(/^(\d*)-(\d*)$|^(\d+)$/);
        if (!match || part === "-") return null;
        const first = Number(match[3] || match[1] || 1), last = Number(match[3] || match[2] || total);
        if (first < 1 || last < 1 || first > total || last > total) return null;
        for (let n = Math.min(first, last); n <= Math.max(first, last); n++) found.add(n - 1);
    }
    return found;
}

/** The shortest way to write a set of pages: "1-3, 5". */
export function writePages(set) {
    const list = [...set].sort((a, b) => a - b);
    const out = [];
    for (let i = 0; i < list.length; i++) {
        let j = i;
        while (list[j + 1] === list[j] + 1) j++;
        out.push(i === j ? `${list[i] + 1}` : `${list[i] + 1}-${list[j] + 1}`);
        i = j;
    }
    return out.join(", ");
}

/** The pages of a file to tick, kept in step with the box they are written in. */
export default function PagePicker({ file, options, setOptions }) {
    const { doc, pages, error } = usePdf(file);
    const picking = options.mode === "extract" || options.mode === "ranges";
    const chosen = useMemo(() => readPages(options.pages, pages.length) || new Set(), [options.pages, pages.length]);
    const colours = useMemo(() => groupsOf(options, pages.length), [options, pages.length]);
    if (error) return <p role="alert" className={styles.problem}>{error}</p>;
    if (!doc) return <p className={styles.quiet} role="status">Opening the file…</p>;
    function tick(n) {
        if (options.mode !== "extract") return;
        const next = new Set(chosen);
        if (next.has(n)) next.delete(n); else next.add(n);
        setOptions({ ...options, pages: writePages(next) });
    }
    return (
        <div className={styles.grid}>
            {pages.map((page, n) => (
                <button key={n} type="button" className={styles.tile} data-on={picking ? chosen.has(n) || undefined : undefined} aria-pressed={options.mode === "extract" ? chosen.has(n) : undefined}
                    disabled={options.mode !== "extract"} onClick={() => tick(n)}>
                    <PageCanvas doc={doc} index={n} page={page} width={128} />
                    <span>{n + 1}{colours[n] !== undefined && <em> · file {colours[n] + 1}</em>}</span>
                </button>
            ))}
        </div>
    );
}

/** Which file each page will go to, so the split can be seen before it is made. */
function groupsOf(options, total) {
    const out = {};
    if (options.mode === "each") for (let n = 0; n < total; n++) out[n] = n;
    if (options.mode === "every") for (let n = 0; n < total; n++) out[n] = Math.floor(n / Math.max(1, options.every || 1));
    if (options.mode === "ranges") {
        const text = String(options.pages || "");
        const parts = text.includes(";") ? text.split(";") : text.split(",");
        parts.filter((p) => p.trim()).forEach((part, g) => { for (const n of readPages(part, total) || []) out[n] = g; });
    }
    return out;
}
