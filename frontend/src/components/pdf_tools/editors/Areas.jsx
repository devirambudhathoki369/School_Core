import { useState } from "react";
import { TrashIcon } from "@heroicons/react/24/outline";
import Stage from "../Stage";
import { usePdf } from "../pdf";
import styles from "../pdfTools.module.css";

const bare = ({ page, x, y, w, h }) => ({ page, x, y, w, h });

/** Crop: one area, the same on every page. */
export function CropArea({ file, options, setOptions }) {
    const { doc, pages, error } = usePdf(file);
    const [selected, setSelected] = useState(null);
    const items = options.area ? [{ id: "area", page: 0, name: "The area to keep", ...options.area }] : [];
    if (error) return <p role="alert" className={styles.problem}>{error}</p>;
    if (!doc) return <p className={styles.quiet} role="status">Opening the file…</p>;
    return (
        <>
            <p className={styles.quiet}>{options.area ? "Move the area, or pull its corner. What is outside it is cut." : "Draw the area to keep on any page."}</p>
            <Stage doc={doc} pages={pages} items={items} everyPage drawing={options.area ? null : "box"} selected={selected} onSelect={setSelected}
                setItems={(next) => setOptions({ ...options, area: next.length ? { x: next[0].x, y: next[0].y, w: next[0].w, h: next[0].h } : null })}
                onBox={(page, rect) => { setOptions({ ...options, area: rect }); setSelected("area"); return null; }}
                render={() => <span className={styles.cropArea} />} />
            {options.area && <div className={styles.bar}><button type="button" onClick={() => setOptions({ ...options, area: null })}>Draw it again</button></div>}
        </>
    );
}

/** Redact: any number of areas. */
export function RedactAreas({ file, options, setOptions }) {
    const { doc, pages, error } = usePdf(file);
    const [items, setItems] = useState([]);
    const [selected, setSelected] = useState(null);
    const [moving, setMoving] = useState(false);
    function keep(next) {
        setItems(next);
        setOptions({ ...options, areas: next.map(bare) });
    }
    if (error) return <p role="alert" className={styles.problem}>{error}</p>;
    if (!doc) return <p className={styles.quiet} role="status">Opening the file…</p>;
    return (
        <>
            <div className={styles.bar}>
                <button type="button" data-on={!moving || undefined} onClick={() => setMoving(false)}>Draw boxes</button>
                <button type="button" data-on={moving || undefined} onClick={() => setMoving(true)}>Move boxes</button>
                <button type="button" disabled={!items.length} onClick={() => keep(selected ? items.filter((i) => i.id !== selected) : [])}><TrashIcon aria-hidden="true" />{selected ? "Remove this box" : "Remove all"}</button>
                <span>{items.length} box{items.length === 1 ? "" : "es"}</span>
            </div>
            <Stage doc={doc} pages={pages} items={items} setItems={keep} drawing={moving ? null : "box"} selected={selected} onSelect={setSelected}
                onBox={(page, rect) => ({ type: "Area to remove", ...rect })} render={() => <span className={styles.redactArea} />} />
        </>
    );
}
