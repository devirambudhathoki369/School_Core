import { useState } from "react";
import Link from "next/link";
import { ArrowDownTrayIcon, CheckIcon, EyeIcon, TrashIcon } from "@heroicons/react/24/outline";
import { deleteJob, getResult, reason } from "@/services/functions/pdfTools";
import Stage from "./Stage";
import { handOver, save, sizeOf, usePdf } from "./pdf";
import styles from "./pdfTools.module.css";

const NEXT = ["compress", "merge", "protect", "sign", "watermark", "page_numbers", "pdf_to_word"];

/** A finished job: what was made, what to know about it, and what to do with it next. */
export default function Result({ job, spec, catalog, onAgain, children }) {
    const [busy, setBusy] = useState("");
    const [problem, setProblem] = useState("");
    const [gone, setGone] = useState(false);
    const [preview, setPreview] = useState(null);
    const files = job.files || [];
    const allPdf = files.length > 0 && files.every((f) => f.name.toLowerCase().endsWith(".pdf"));
    const next = NEXT.filter((code) => code !== spec.code).map((code) => catalog.tools.find((t) => t.code === code)).filter((t) => t && !t.missing.length && (files.length <= t.max_files)).slice(0, 5);

    async function take(name, then) {
        setBusy(String(name));
        setProblem("");
        try {
            await then(await getResult(job.job, name));
        } catch (error) {
            setProblem(await reason(error));
        } finally {
            setBusy("");
        }
    }
    async function useNext(code) {
        setBusy(code);
        try {
            handOver(await Promise.all(files.map(async (f, n) => new File([await getResult(job.job, n)], f.name, { type: "application/pdf" }))));
            window.dispatchEvent(new CustomEvent("pdf-tools-go", { detail: code }));
        } catch (error) {
            setProblem(await reason(error));
            setBusy("");
        }
    }
    async function remove() {
        try { await deleteJob(job.job); } catch { /* it goes by itself within the hour */ }
        setGone(true);
        setPreview(null);
    }

    return (
        <section className={styles.result} aria-live="polite">
            <header>
                <span className={styles.done}><CheckIcon aria-hidden="true" /></span>
                <div>
                    <h2>{gone ? "Deleted" : files.length > 1 ? `${files.length} files are ready` : files.length ? "Your file is ready" : "Done"}</h2>
                    {gone && <p>The files were removed from the server.</p>}
                </div>
            </header>
            {(job.notes || []).length > 0 && <ul className={styles.notes}>{job.notes.map((note) => <li key={note}>{note}</li>)}</ul>}
            {children}
            {!gone && files.length > 0 && (
                <>
                    {files.length > 1 && <button type="button" className={styles.primary} disabled={!!busy} onClick={() => take("zip", (blob) => save(blob, `${spec.title}.zip`))}><ArrowDownTrayIcon aria-hidden="true" />Download all as a ZIP</button>}
                    <ul className={styles.results}>
                        {files.slice(0, 60).map((file, n) => (
                            <li key={file.name}>
                                <span title={file.name}>{file.name}</span>
                                <small>{sizeOf(file.size)}</small>
                                {file.name.toLowerCase().endsWith(".pdf") && (
                                    <button type="button" disabled={!!busy} onClick={() => take(n, setPreview)}><EyeIcon aria-hidden="true" />View</button>
                                )}
                                <button type="button" className={files.length === 1 ? styles.primary : undefined} disabled={!!busy} onClick={() => take(n, (blob) => save(blob, file.name))}><ArrowDownTrayIcon aria-hidden="true" />{busy === String(n) ? "Getting it…" : "Download"}</button>
                            </li>
                        ))}
                    </ul>
                    {files.length > 60 && <p className={styles.quiet}>And {files.length - 60} more, in the ZIP.</p>}
                </>
            )}
            {problem && <p role="alert" className={styles.problem}>{problem}</p>}
            {preview && <Preview blob={preview} />}
            {!gone && allPdf && next.length > 0 && (
                <div className={styles.next}>
                    <span>Go on with this file:</span>
                    {next.map((t) => <button key={t.code} type="button" disabled={!!busy} onClick={() => useNext(t.code)}>{t.title}</button>)}
                </div>
            )}
            <footer>
                <button type="button" onClick={onAgain}>Do another</button>
                <Link href="/pdf-tools">All tools</Link>
                {!gone && files.length > 0 && <button type="button" className={styles.danger} onClick={remove}><TrashIcon aria-hidden="true" />Delete from the server now</button>}
            </footer>
        </section>
    );
}

/** The result, drawn by the same viewer the editors use: phones have none of their own. */
function Preview({ blob }) {
    const { doc, pages, error } = usePdf(blob);
    if (error) return <p className={styles.quiet}>{error.includes("locked") ? "It is locked with the password now, so it cannot be shown here." : error}</p>;
    if (!doc) return <p className={styles.quiet} role="status">Opening it…</p>;
    return <Stage doc={doc} pages={pages} items={[]} setItems={() => {}} fixed label="The result" />;
}
