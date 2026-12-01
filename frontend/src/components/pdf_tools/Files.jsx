import { useEffect, useRef, useState } from "react";
import { ArrowDownIcon, ArrowUpIcon, DocumentPlusIcon, PlusIcon, XMarkIcon } from "@heroicons/react/24/outline";
import { openPdf, newId, sizeOf } from "./pdf";
import styles from "./pdfTools.module.css";

export const wrap = (file) => ({ id: newId(), file });

/** Which of `list` a tool takes, and why it does not take the others. */
export function accepted(spec, list, already, maxMb) {
    const good = [], bad = [];
    let room = spec.max_files - already.length;
    let total = already.reduce((sum, f) => sum + f.file.size, 0);
    for (const file of list) {
        const ext = file.name.includes(".") ? file.name.split(".").pop().toLowerCase() : "";
        if (!spec.accepts.includes(ext)) bad.push(`${file.name} is not a file this tool takes.`);
        else if (!file.size) bad.push(`${file.name} is empty.`);
        else if (room <= 0) bad.push(spec.max_files === 1 ? "This tool takes one file at a time." : `This tool takes at most ${spec.max_files} files at a time.`);
        else if (total + file.size > maxMb * 1024 * 1024) bad.push(`The files together can be at most ${maxMb} MB.`);
        else { good.push(wrap(file)); room -= 1; total += file.size; }
    }
    return { good, problem: [...new Set(bad)].slice(0, 2).join(" ") };
}

function Picker({ spec, onFiles, children, className }) {
    const input = useRef(null);
    return (
        <>
            <button type="button" className={className} onClick={() => input.current?.click()}>{children}</button>
            <input ref={input} type="file" hidden multiple={spec.max_files > 1} accept={spec.accepts.map((e) => `.${e}`).join(",")}
                onChange={(e) => { onFiles([...e.target.files]); e.target.value = ""; }} />
        </>
    );
}

/** The first thing on a tool's page: a place to drop a file. */
export function Drop({ spec, onFiles, maxMb, note }) {
    const [over, setOver] = useState(false);
    const kinds = spec.accepts.slice(0, 5).map((e) => e.toUpperCase()).join(", ");
    return (
        <div className={styles.drop} data-over={over || undefined}
            onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); onFiles([...e.dataTransfer.files]); }}>
            <DocumentPlusIcon aria-hidden="true" />
            <Picker spec={spec} onFiles={onFiles} className={styles.primary}>{spec.max_files > 1 ? "Choose files" : "Choose a file"}</Picker>
            <p>or drop {spec.max_files > 1 ? "them" : "it"} here</p>
            <small>{kinds}{spec.max_files > 1 ? `, up to ${spec.max_files} files` : ""}, {maxMb} MB at most. {note || "Files are removed from the server after an hour."}</small>
        </div>
    );
}

/** The files chosen: with a picture of each first page, in an order that can be changed. */
export function FileList({ spec, files, setFiles, onFiles, ordered }) {
    const [dragged, setDragged] = useState(null);
    function go(from, to) {
        if (to < 0 || to >= files.length || from === to) return;
        const next = [...files];
        next.splice(to, 0, next.splice(from, 1)[0]);
        setFiles(next);
    }
    return (
        <div className={styles.files} onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); if (e.dataTransfer.files.length) onFiles([...e.dataTransfer.files]); }}>
            {files.map((entry, n) => (
                <div key={entry.id} className={styles.file} draggable={ordered} data-dragged={dragged === n || undefined}
                    onDragStart={(e) => { setDragged(n); e.dataTransfer.effectAllowed = "move"; }} onDragEnd={() => setDragged(null)}
                    onDragEnter={() => { if (dragged !== null && dragged !== n) { go(dragged, n); setDragged(n); } }}>
                    <Thumb file={entry.file} />
                    <span className={styles.fileName} title={entry.file.name}>{entry.file.name}</span>
                    <small>{sizeOf(entry.file.size)}</small>
                    <span className={styles.fileTools}>
                        {ordered && <button type="button" aria-label={`Move ${entry.file.name} earlier`} disabled={n === 0} onClick={() => go(n, n - 1)}><ArrowUpIcon /></button>}
                        {ordered && <button type="button" aria-label={`Move ${entry.file.name} later`} disabled={n === files.length - 1} onClick={() => go(n, n + 1)}><ArrowDownIcon /></button>}
                        <button type="button" aria-label={`Remove ${entry.file.name}`} onClick={() => setFiles(files.filter((f) => f.id !== entry.id))}><XMarkIcon /></button>
                    </span>
                </div>
            ))}
            {files.length < spec.max_files && <Picker spec={spec} onFiles={onFiles} className={styles.addFile}><PlusIcon aria-hidden="true" />Add {spec.accepts.includes("pdf") ? "PDF" : "file"}</Picker>}
        </div>
    );
}

export function Thumb({ file }) {
    const canvas = useRef(null);
    const [url, setUrl] = useState("");
    const ext = file.name.split(".").pop().toLowerCase();
    useEffect(() => {
        let gone = false, doc = null, made = "";
        if (ext === "pdf" && file.size < 40 * 1024 * 1024) {
            (async () => {
                try {
                    doc = await openPdf(file);
                    const page = await doc.getPage(1);
                    if (gone || !canvas.current) return;
                    const base = page.getViewport({ scale: 1 });
                    const viewport = page.getViewport({ scale: 260 / Math.max(base.width, base.height) });
                    canvas.current.width = viewport.width;
                    canvas.current.height = viewport.height;
                    await page.render({ canvasContext: canvas.current.getContext("2d"), viewport }).promise;
                } catch { /* locked or damaged: the plain sheet stays */ } finally { doc?.destroy?.(); }
            })();
        } else if (["jpg", "jpeg", "png", "webp", "gif", "bmp"].includes(ext)) {
            made = URL.createObjectURL(file);
            setUrl(made);
        }
        return () => { gone = true; if (made) URL.revokeObjectURL(made); };
    }, [file, ext]);
    return (
        <span className={styles.thumb}>
            {ext === "pdf" ? <canvas ref={canvas} width="184" height="260" aria-hidden="true" /> : url ? <img src={url} alt="" /> : <b>{ext.toUpperCase()}</b>}
        </span>
    );
}
