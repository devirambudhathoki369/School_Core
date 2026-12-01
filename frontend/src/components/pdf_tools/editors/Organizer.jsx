import { useEffect, useRef, useState } from "react";
import { ArrowUturnRightIcon, DocumentDuplicateIcon, DocumentPlusIcon, TrashIcon } from "@heroicons/react/24/outline";
import PageCanvas from "../PageCanvas";
import { newId, openPdf } from "../pdf";
import styles from "../pdfTools.module.css";

/** Pages of one or more files to sort, turn, copy and delete. Calls `onPlan` with the pages in their new order. */
export default function Organizer({ files, onPlan }) {
    const docs = useRef(new Map());
    const [tiles, setTiles] = useState([]);
    const [error, setError] = useState("");
    const [dragged, setDragged] = useState(null);

    useEffect(() => {
        let gone = false;
        (async () => {
            for (const entry of files) {
                if (docs.current.has(entry.id)) continue;
                docs.current.set(entry.id, null);
                try {
                    const doc = await openPdf(entry.file);
                    const added = [];
                    for (let n = 1; n <= doc.numPages; n++) {
                        const view = (await doc.getPage(n)).getViewport({ scale: 1 });
                        added.push({ id: newId(), entry: entry.id, doc, page: n - 1, size: { w: view.width, h: view.height }, rotate: 0 });
                    }
                    if (gone) return;
                    docs.current.set(entry.id, doc);
                    setTiles((now) => [...now, ...added]);
                } catch (problem) {
                    docs.current.delete(entry.id);
                    if (!gone) setError(`${entry.file.name}: ${problem.message}`);
                }
            }
            const here = new Set(files.map((f) => f.id));
            for (const [id, doc] of docs.current) if (!here.has(id)) { doc?.destroy?.(); docs.current.delete(id); }
            setTiles((now) => now.filter((t) => t.blank || here.has(t.entry)));
        })();
        return () => { gone = true; };
    }, [files]);

    useEffect(() => {
        onPlan(tiles.map((t) => (t.blank ? { blank: true } : { file: files.findIndex((f) => f.id === t.entry), page: t.page, rotate: t.rotate })));
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [tiles, files]);

    const change = (id, values) => setTiles(tiles.map((t) => (t.id === id ? { ...t, ...values } : t)));
    function move(from, to) {
        if (to < 0 || to >= tiles.length) return;
        const next = [...tiles];
        next.splice(to, 0, next.splice(from, 1)[0]);
        setTiles(next);
    }
    function insert(at, tile) {
        const next = [...tiles];
        next.splice(at, 0, { ...tile, id: newId() });
        setTiles(next);
    }

    return (
        <>
            {error && <p role="alert" className={styles.problem}>{error}</p>}
            <div className={styles.bar}>
                <button type="button" onClick={() => setTiles(tiles.map((t) => ({ ...t, rotate: (t.rotate + 90) % 360 })))}><ArrowUturnRightIcon aria-hidden="true" />Turn all</button>
                <button type="button" onClick={() => setTiles([...tiles].reverse())}>Reverse order</button>
                <button type="button" onClick={() => setTiles([...tiles, { id: newId(), blank: true, rotate: 0, size: { w: 595, h: 842 } }])}><DocumentPlusIcon aria-hidden="true" />Add a blank page</button>
                <span>{tiles.length} page{tiles.length === 1 ? "" : "s"}</span>
            </div>
            <div className={styles.grid}>
                {tiles.map((tile, n) => (
                    <div key={tile.id} className={styles.tile} draggable tabIndex={0} aria-label={`Page ${n + 1}. Arrow keys move it, Delete removes it.`} data-dragged={dragged === n || undefined}
                        onKeyDown={(e) => {
                            if (e.target !== e.currentTarget) return;
                            if (e.key === "ArrowLeft") { e.preventDefault(); move(n, n - 1); }
                            if (e.key === "ArrowRight") { e.preventDefault(); move(n, n + 1); }
                            if (e.key === "Delete") setTiles(tiles.filter((t) => t.id !== tile.id));
                        }}
                        onDragStart={(e) => { setDragged(n); e.dataTransfer.effectAllowed = "move"; }} onDragEnd={() => setDragged(null)} onDragOver={(e) => e.preventDefault()}
                        onDragEnter={() => { if (dragged !== null && dragged !== n) { move(dragged, n); setDragged(n); } }}>
                        {tile.blank ? <div className={`${styles.page} ${styles.blank}`} style={{ width: 128, height: 181 }}>Blank</div>
                            : <PageCanvas doc={tile.doc} index={tile.page} page={tile.size} width={128} turn={tile.rotate} />}
                        <span>{n + 1}{!tile.blank && files.length > 1 && <em> · {String.fromCharCode(65 + files.findIndex((f) => f.id === tile.entry))}{tile.page + 1}</em>}</span>
                        <div className={styles.tileTools}>
                            <button type="button" aria-label={`Turn page ${n + 1}`} disabled={tile.blank} onClick={() => change(tile.id, { rotate: (tile.rotate + 90) % 360 })}><ArrowUturnRightIcon /></button>
                            <button type="button" aria-label={`Copy page ${n + 1}`} onClick={() => insert(n + 1, tile)}><DocumentDuplicateIcon /></button>
                            <button type="button" aria-label={`Delete page ${n + 1}`} onClick={() => setTiles(tiles.filter((t) => t.id !== tile.id))}><TrashIcon /></button>
                        </div>
                    </div>
                ))}
            </div>
        </>
    );
}
