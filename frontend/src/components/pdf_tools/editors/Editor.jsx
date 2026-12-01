import { useEffect, useRef, useState } from "react";
import {
    ArrowLongRightIcon, ArrowUturnLeftIcon, ArrowUturnRightIcon, Bars3BottomLeftIcon, Bars3BottomRightIcon, Bars3Icon, CheckIcon, CursorArrowRaysIcon, DocumentDuplicateIcon, MinusIcon, PaintBrushIcon, PencilIcon, PhotoIcon, StopIcon, TrashIcon, XMarkIcon,
} from "@heroicons/react/24/outline";
import Stage from "../Stage";
import { newId, usePdf } from "../pdf";
import styles from "../pdfTools.module.css";

const Letter = () => <b className={styles.glyph}>T</b>;
const Circle = () => <i className={styles.circle} />;
const TOOLS = [
    { code: "select", label: "Select and move", Icon: CursorArrowRaysIcon }, { code: "text", label: "Text", Icon: Letter }, { code: "image", label: "Picture", Icon: PhotoIcon },
    { code: "path", label: "Draw", Icon: PencilIcon }, { code: "highlight", label: "Highlight", Icon: PaintBrushIcon }, { code: "rect", label: "Rectangle", Icon: StopIcon }, { code: "ellipse", label: "Circle", Icon: Circle },
    { code: "line", label: "Line", Icon: MinusIcon }, { code: "arrow", label: "Arrow", Icon: ArrowLongRightIcon }, { code: "check", label: "Tick", Icon: CheckIcon }, { code: "cross", label: "Cross", Icon: XMarkIcon }, { code: "whiteout", label: "Cover with white", Icon: DocumentDuplicateIcon },
];
const FONTS = { sans: "'Noto Sans', var(--font-app), sans-serif", serif: "'Noto Serif', Georgia, serif", mono: "'Noto Sans Mono', var(--font-mono), monospace" };
const START = { color: "#111827", fill: "", stroke: 1.5, size: 14, font: "sans", bold: false, italic: false, underline: false, align: "left", opacity: 1 };

/** Edit PDF: things placed on pages. `onChange(elements, pictures)` after every change. */
export default function Editor({ file, onChange }) {
    const { doc, pages, error } = usePdf(file);
    const [items, setRaw] = useState([]);
    const [past, setPast] = useState([]);
    const [future, setFuture] = useState([]);
    const [tool, setTool] = useState("text");
    const [style, setStyle] = useState(START);
    const [selected, setSelected] = useState(null);
    const [pictures, setPictures] = useState([]);
    const pick = useRef(null);
    const lastKept = useRef(0);

    function setItems(next) {
        // one step back for each thing done, not for each pixel it moved
        const now = Date.now();
        if (now - lastKept.current > 600) setPast((p) => [...p.slice(-60), items]);
        lastKept.current = now;
        setFuture([]);
        setRaw(next);
    }
    function back() {
        if (!past.length) return;
        setFuture([items, ...future]);
        setRaw(past[past.length - 1]);
        setPast(past.slice(0, -1));
        setSelected(null);
    }
    function forward() {
        if (!future.length) return;
        setPast([...past, items]);
        setRaw(future[0]);
        setFuture(future.slice(1));
    }
    useEffect(() => {
        const used = pictures.filter((p) => items.some((i) => i.picture === p.id));
        onChange(items.filter((i) => i.type !== "text" || i.text.trim()).map((i) => elementOf(i, used)), used.map((p) => p.file));
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [items, pictures]);
    useEffect(() => {
        function keys(event) {
            if (!(event.ctrlKey || event.metaKey) || event.target.closest("input, textarea, [contenteditable]")) return;
            if (event.key.toLowerCase() === "z") { event.preventDefault(); if (event.shiftKey) forward(); else back(); }
        }
        window.addEventListener("keydown", keys);
        return () => window.removeEventListener("keydown", keys);
    });
    useEffect(() => () => pictures.forEach((p) => URL.revokeObjectURL(p.url)), []); // eslint-disable-line react-hooks/exhaustive-deps

    const chosen = items.find((i) => i.id === selected);
    const shown = chosen ? { ...style, ...chosen } : style;
    function look(change) {
        setStyle({ ...style, ...change });
        if (chosen) setItems(items.map((i) => (i.id === chosen.id ? { ...i, ...change } : i)));
    }
    function addPicture(picked) {
        if (!picked) return;
        const url = URL.createObjectURL(picked);
        const image = new Image();
        image.onload = () => {
            const entry = { id: newId(), file: picked, url, ratio: image.height / image.width };
            setPictures((now) => [...now, entry]);
            setTool("image");
            pick.current = entry;
        };
        image.onerror = () => URL.revokeObjectURL(url);
        image.src = url;
    }
    function made(page, rect, line) {
        const size = pages[page];
        let item = null;
        if (tool === "text") item = { type: "text", text: "", ...rect, w: rect.w || 0.35, h: rect.h || (style.size * 1.6) / size.h };
        else if (tool === "image") {
            const entry = pick.current || pictures[pictures.length - 1];
            if (!entry) return null;
            const w = rect.w || 0.3;
            item = { type: "image", picture: entry.id, ...rect, w, h: (w * size.w * entry.ratio) / size.h, keep: true };
        } else if (tool === "check" || tool === "cross") item = { type: tool, ...rect, w: rect.w || 18 / size.w, h: rect.h || 18 / size.h };
        else if (rect.w) item = { type: tool, ...rect, ...(tool === "line" || tool === "arrow" ? line : {}) };
        if (!item) return null;
        item.x = Math.min(item.x, Math.max(0, 1 - item.w));
        item.y = Math.min(item.y, Math.max(0, 1 - item.h));
        setTool("select");
        const { color, fill, stroke, size: points, font, bold, italic, underline, align, opacity } = style;
        const own = { color: tool === "highlight" ? "#fde047" : color, opacity };
        if (tool === "text") Object.assign(own, { size: points, font, bold, italic, underline, align });
        if (["rect", "ellipse"].includes(tool)) Object.assign(own, { stroke, fill });
        if (["line", "arrow"].includes(tool)) Object.assign(own, { stroke });
        return { ...item, ...own };
    }
    if (error) return <p role="alert" className={styles.problem}>{error}</p>;
    if (!doc) return <p className={styles.quiet} role="status">Opening the file…</p>;
    const kind = chosen?.type || (chosen?.points ? "path" : tool);

    return (
        <>
            <div className={`${styles.bar} ${styles.sticky}`} role="toolbar" aria-label="Add to the page">
                {TOOLS.map(({ code, label, Icon }) => (
                    code === "image" ? (
                        <label key={code} className={styles.toolButton} data-on={tool === code || undefined} title={label}>
                            <Icon aria-hidden="true" /><span className="sr-only">{label}</span>
                            <input type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" onChange={(e) => { addPicture(e.target.files[0]); e.target.value = ""; }} />
                        </label>
                    ) : (
                        <button key={code} type="button" className={styles.toolButton} title={label} aria-label={label} aria-pressed={tool === code} data-on={tool === code || undefined} onClick={() => { setTool(code); setSelected(null); }}><Icon aria-hidden="true" /></button>
                    )
                ))}
                <span className={styles.rule} />
                <button type="button" className={styles.toolButton} title="Undo" aria-label="Undo" disabled={!past.length} onClick={back}><ArrowUturnLeftIcon /></button>
                <button type="button" className={styles.toolButton} title="Redo" aria-label="Redo" disabled={!future.length} onClick={forward}><ArrowUturnRightIcon /></button>
                <button type="button" className={styles.toolButton} title="Delete" aria-label="Delete what is selected" disabled={!chosen} onClick={() => { setItems(items.filter((i) => i.id !== selected)); setSelected(null); }}><TrashIcon /></button>
                <span className={styles.rule} />
                {kind !== "image" && kind !== "whiteout" && <input type="color" className={styles.color} aria-label="Colour" value={shown.color} onChange={(e) => look({ color: e.target.value })} />}
                {kind === "text" && (
                    <>
                        <select aria-label="Font" value={shown.font} onChange={(e) => look({ font: e.target.value })}><option value="sans">Sans</option><option value="serif">Serif</option><option value="mono">Typewriter</option></select>
                        <input type="number" aria-label="Size" min={5} max={200} value={shown.size} onChange={(e) => look({ size: Math.max(3, Math.min(300, Number(e.target.value) || 12)) })} />
                        <button type="button" className={styles.toolButton} aria-pressed={shown.bold} data-on={shown.bold || undefined} aria-label="Bold" onClick={() => look({ bold: !shown.bold })}><b className={styles.glyph}>B</b></button>
                        <button type="button" className={styles.toolButton} aria-pressed={shown.italic} data-on={shown.italic || undefined} aria-label="Italic" onClick={() => look({ italic: !shown.italic })}><i className={styles.glyph}>I</i></button>
                        <button type="button" className={styles.toolButton} aria-pressed={shown.underline} data-on={shown.underline || undefined} aria-label="Underline" onClick={() => look({ underline: !shown.underline })}><u className={styles.glyph}>U</u></button>
                        {[["left", Bars3BottomLeftIcon], ["center", Bars3Icon], ["right", Bars3BottomRightIcon]].map(([side, Icon]) => (
                            <button key={side} type="button" className={styles.toolButton} aria-label={`Align ${side}`} aria-pressed={shown.align === side} data-on={shown.align === side || undefined} onClick={() => look({ align: side })}><Icon /></button>
                        ))}
                    </>
                )}
                {["rect", "ellipse", "line", "arrow", "path"].includes(kind) && <input type="number" aria-label="Thickness" min={0.5} max={40} step={0.5} value={shown.stroke} onChange={(e) => look({ stroke: Math.max(0.2, Math.min(40, Number(e.target.value) || 1)) })} />}
                {["rect", "ellipse"].includes(kind) && (
                    <label className={styles.inline}><input type="checkbox" checked={!!shown.fill} onChange={(e) => look({ fill: e.target.checked ? "#ffffff" : "" })} />Fill{shown.fill && <input type="color" className={styles.color} aria-label="Fill colour" value={shown.fill} onChange={(e) => look({ fill: e.target.value })} />}</label>
                )}
                {kind !== "select" && kind !== "whiteout" && (
                    <label className={styles.inline}>Strength<input type="range" min={10} max={100} value={Math.round((shown.opacity ?? 1) * 100)} onChange={(e) => look({ opacity: Number(e.target.value) / 100 })} /></label>
                )}
            </div>
            <Stage doc={doc} pages={pages} items={items} setItems={setItems} selected={selected} onSelect={setSelected}
                drawing={tool === "select" ? null : tool === "path" ? "path" : ["text", "image", "check", "cross"].includes(tool) ? "spot" : "box"}
                onBox={made} onPath={(page, points) => ({ type: "path", points, color: style.color, stroke: Math.max(style.stroke, 1.5), opacity: style.opacity })}
                render={(item, scale, on, patch) => <Thing item={item} scale={scale} on={on} patch={patch} pictures={pictures} />} />
        </>
    );
}

function elementOf(item, pictures) {
    const { id, keep, picture, ...rest } = item;
    return picture ? { ...rest, asset: pictures.findIndex((p) => p.id === picture) } : rest;
}

function Thing({ item, scale, on, patch, pictures }) {
    const box = useRef(null);
    useEffect(() => { if (on && item.type === "text" && !item.text) box.current?.focus(); }, [on, item.type]); // eslint-disable-line react-hooks/exhaustive-deps
    const opacity = item.opacity ?? 1;
    const line = Math.max(0.5, (item.stroke || 1.5) * scale);
    if (item.type === "text") {
        return (
            <textarea ref={box} className={styles.textItem} value={item.text} placeholder="Write here" spellCheck={false} aria-label="Text"
                onPointerDown={(e) => { if (on) e.stopPropagation(); }} onChange={(e) => patch({ text: e.target.value, ...grown(e.target, item) })}
                style={{ fontSize: item.size * scale, lineHeight: 1.3, color: item.color, fontFamily: FONTS[item.font], fontWeight: item.bold ? 700 : 400, fontStyle: item.italic ? "italic" : "normal", textDecoration: item.underline ? "underline" : "none", textAlign: item.align, opacity }} />
        );
    }
    if (item.type === "image") return <img className={styles.imageItem} src={pictures.find((p) => p.id === item.picture)?.url || item.url} alt="" draggable={false} style={{ opacity }} />;
    if (item.type === "highlight") return <span className={styles.fillItem} style={{ background: item.color, opacity, mixBlendMode: "multiply" }} />;
    if (item.type === "whiteout") return <span className={styles.fillItem} style={{ background: "#fff" }} />;
    if (item.type === "rect" || item.type === "ellipse") return <span className={styles.fillItem} style={{ border: `${line}px solid ${item.color}`, background: item.fill || "transparent", borderRadius: item.type === "ellipse" ? "50%" : 0, opacity }} />;
    if (item.type === "check" || item.type === "cross") {
        return (
            <svg className={styles.fillItem} viewBox="0 0 24 24" preserveAspectRatio="none" style={{ opacity }} aria-hidden="true">
                <path d={item.type === "check" ? "M3 13 L9 19 L21 5" : "M4 4 L20 20 M20 4 L4 20"} fill="none" stroke={item.color} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
        );
    }
    let [ax, ay, bx, by] = item.flip ? [0, 100, 100, 0] : [0, 0, 100, 100];
    if (item.back) [ax, ay, bx, by] = [bx, by, ax, ay];
    const id = `head-${item.id}`;
    return (
        <svg className={styles.fillItem} viewBox="0 0 100 100" preserveAspectRatio="none" style={{ opacity, overflow: "visible" }} aria-hidden="true">
            {item.type === "arrow" && <defs><marker id={id} markerWidth="8" markerHeight="8" refX="5" refY="3" orient="auto" markerUnits="strokeWidth"><path d="M0 0 L5 3 L0 6" fill="none" stroke={item.color} strokeWidth="1" /></marker></defs>}
            <line x1={ax} y1={ay} x2={bx} y2={by} stroke={item.color} strokeWidth={line} vectorEffect="non-scaling-stroke" strokeLinecap="round" markerEnd={item.type === "arrow" ? `url(#${id})` : undefined} />
        </svg>
    );
}

/** A text box grows as it is written in, so what is seen is what is kept. */
function grown(area, item) {
    const page = area.closest("[data-overlay]")?.getBoundingClientRect();
    if (!page) return {};
    const need = area.scrollHeight / page.height;
    return need > item.h ? { h: Math.min(need, 1 - item.y) } : {};
}
