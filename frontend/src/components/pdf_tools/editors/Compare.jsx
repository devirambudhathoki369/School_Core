import { useEffect, useRef, useState } from "react";
import PageCanvas from "../PageCanvas";
import { usePdf } from "../pdf";
import styles from "../pdfTools.module.css";

const WORDS = { changed: "Changed", removed: "Removed", added: "Added" };

/** Two versions side by side, with what differs marked on both and listed. */
export default function Compare({ files, data }) {
    const left = usePdf(files[0]), right = usePdf(files[1]);
    const box = useRef(null);
    const [width, setWidth] = useState(0);
    useEffect(() => {
        const measure = () => setWidth(Math.max(150, Math.min(520, Math.floor(((box.current?.clientWidth || 700) - 24) / 2))));
        measure();
        window.addEventListener("resize", measure);
        return () => window.removeEventListener("resize", measure);
    }, []);
    const go = (change) => box.current?.querySelector(`[data-row="${Math.max(change.old_page, change.new_page)}"]`)?.scrollIntoView({ behavior: "smooth", block: "start" });
    const rows = Math.max(left.pages.length, right.pages.length);
    return (
        <div className={styles.compare}>
            <ol className={styles.changes} aria-label="Differences">
                {data.changes.length === 0 && <li>No differences were found.</li>}
                {data.changes.slice(0, 400).map((change, n) => (
                    <li key={n}>
                        <button type="button" onClick={() => go(change)}>
                            <b data-kind={change.kind}>{WORDS[change.kind]}</b> <small>page {Math.max(change.old_page, change.new_page) + 1}</small>
                            {change.old && <del>{change.old}</del>}{change.new && <ins>{change.new}</ins>}
                        </button>
                    </li>
                ))}
            </ol>
            <div ref={box} className={styles.sides}>
                {Array.from({ length: rows }, (_, n) => (
                    <div key={n} data-row={n} className={styles.sideRow}>
                        {[[left, 0, "Before"], [right, 1, "After"]].map(([side, which, label]) => (
                            <figure key={which}>
                                {side.pages[n] ? (
                                    <PageCanvas doc={side.doc} index={n} page={side.pages[n]} width={width}>
                                        <div className={styles.overlay}>
                                            {(data.marks[which][n] || []).map(([x, y, w, h], m) => <span key={m} className={styles.mark} data-side={which} style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` }} />)}
                                        </div>
                                    </PageCanvas>
                                ) : <div className={styles.noPage} style={{ width, height: width * 1.3 }}>No page {n + 1}</div>}
                                <figcaption>{label}, page {n + 1}</figcaption>
                            </figure>
                        ))}
                    </div>
                ))}
            </div>
        </div>
    );
}
