import { useEffect, useRef, useState } from "react";
import { MinusIcon, PlusIcon } from "@heroicons/react/24/outline";
import PageCanvas from "./PageCanvas";
import { newId } from "./pdf";
import styles from "./pdfTools.module.css";

const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2];

/**
 * A document with things placed on its pages. Every place is a fraction of the
 * page as it is shown, from its top left corner: what the server draws with.
 *
 *   items, setItems(items)   [{ id, page, x, y, w, h, … }] or { points } for a drawn line
 *   drawing                  null (select and move), "box", "path" or "spot"
 *   onBox(page, rect)        a box was drawn, or a spot clicked: returns the new item, or null
 *   onPath(page, points)     the same for a drawn line
 *   render(item, scale)      what an item looks like; `scale` is pixels for each point
 *   everyPage                items are shown on every page (one crop for all)
 */
export default function Stage({ doc, pages, items, setItems, drawing = null, onBox, onPath, render, selected, onSelect, everyPage = false, fixed = false, label = "Pages" }) {
    const room = useRef(null);
    const [width, setWidth] = useState(0);
    const [zoom, setZoom] = useState(1);
    const [draft, setDraft] = useState(null);
    const act = useRef(null);

    useEffect(() => {
        const el = room.current;
        if (!el) return undefined;
        const measure = () => setWidth(Math.min(el.clientWidth - 32, 860));
        measure();
        const watch = new ResizeObserver(measure);
        watch.observe(el);
        return () => watch.disconnect();
    }, []);
    const wide = Math.max(160, Math.round(width * zoom));

    function at(event, page) {
        const frame = act.current?.frame || event.currentTarget.getBoundingClientRect();
        return { x: clamp((event.clientX - frame.left) / frame.width, 0, 1), y: clamp((event.clientY - frame.top) / frame.height, 0, 1), page };
    }
    function down(event, page) {
        if (event.button > 0) return;
        const frame = event.currentTarget.getBoundingClientRect();
        act.current = { frame, kind: drawing || "none", page };
        const point = at(event, page);
        if (!drawing) { onSelect?.(null); act.current = null; return; }
        event.preventDefault();
        event.currentTarget.setPointerCapture(event.pointerId);
        if (drawing === "path") act.current.points = [[point.x, point.y]];
        act.current.from = point;
        setDraft(drawing === "path" ? { page, points: [[point.x, point.y]] } : { page, x: point.x, y: point.y, w: 0, h: 0 });
    }
    function move(event, page) {
        const now = act.current;
        if (!now) return;
        const point = at(event, page);
        if (now.kind === "path") {
            const last = now.points[now.points.length - 1];
            if (Math.hypot(point.x - last[0], point.y - last[1]) > 0.002 && now.points.length < 4000) {
                now.points.push([Number(point.x.toFixed(4)), Number(point.y.toFixed(4))]);
                setDraft({ page: now.page, points: [...now.points] });
            }
        } else if (now.kind === "box" || now.kind === "spot") {
            setDraft({ page: now.page, ...rectOf(now.from, point), flip: (point.x - now.from.x) * (point.y - now.from.y) < 0, back: point.x < now.from.x });
        } else if (now.kind === "move") {
            const item = now.item;
            patch(item.id, { x: clamp(item.x + point.x - now.from.x, 0, Math.max(0, 1 - item.w)), y: clamp(item.y + point.y - now.from.y, 0, Math.max(0, 1 - item.h)) });
        } else if (now.kind === "size") {
            const item = now.item;
            let w = clamp(item.w + point.x - now.from.x, 0.008, 1 - item.x);
            let h = clamp(item.h + point.y - now.from.y, 0.005, 1 - item.y);
            if (item.keep) h = clamp((w * item.h) / item.w, 0.005, 1 - item.y);
            patch(item.id, { w, h });
        }
    }
    function up(event, page) {
        const now = act.current;
        act.current = null;
        setDraft(null);
        if (!now) return;
        let made = null;
        if (now.kind === "path") {
            if (now.points.length > 1) made = onPath?.(now.page, now.points);
        } else if (now.kind === "box" || now.kind === "spot") {
            const point = { ...at({ clientX: event.clientX, clientY: event.clientY, currentTarget: event.currentTarget }, page) };
            const rect = rectOf(now.from, point);
            const small = rect.w < 0.01 || rect.h < 0.005;
            const line = { flip: (point.x - now.from.x) * (point.y - now.from.y) < 0, back: point.x < now.from.x };
            if (!small || now.kind === "spot") made = onBox?.(now.page, small ? { x: now.from.x, y: now.from.y, w: 0, h: 0 } : rect, line);
        }
        if (made) {
            const item = { id: newId(), page: now.page, ...made };
            setItems([...items, item]);
            onSelect?.(item.id);
        }
    }
    function patch(id, change) {
        setItems(items.map((i) => (i.id === id ? { ...i, ...change } : i)));
    }
    function grab(event, item, kind) {
        if (drawing || event.button > 0) return;
        event.stopPropagation();
        event.preventDefault();
        const frame = event.currentTarget.closest(`[data-overlay]`).getBoundingClientRect();
        act.current = { frame, kind, page: item.page, item };
        act.current.from = at(event, item.page);
        event.currentTarget.closest(`[data-overlay]`).setPointerCapture(event.pointerId);
        onSelect?.(item.id);
    }
    function keys(event, item) {
        const step = event.shiftKey ? 0.02 : 0.004;
        const go = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key];
        if (event.target !== event.currentTarget) return;
        if (event.key === "Delete" || event.key === "Backspace") {
            event.preventDefault();
            setItems(items.filter((i) => i.id !== item.id));
            onSelect?.(null);
        } else if (go && !item.points) {
            event.preventDefault();
            patch(item.id, { x: clamp(item.x + go[0], 0, 1 - item.w), y: clamp(item.y + go[1], 0, 1 - item.h) });
        }
    }

    return (
        <div className={styles.stage}>
            <div className={styles.zoom} role="group" aria-label="Zoom">
                <button type="button" aria-label="Smaller" disabled={zoom <= ZOOMS[0]} onClick={() => setZoom(ZOOMS[Math.max(0, ZOOMS.indexOf(zoom) - 1)])}><MinusIcon /></button>
                <span>{Math.round(zoom * 100)}%</span>
                <button type="button" aria-label="Larger" disabled={zoom >= 2} onClick={() => setZoom(ZOOMS[Math.min(ZOOMS.length - 1, ZOOMS.indexOf(zoom) + 1)])}><PlusIcon /></button>
            </div>
            <div ref={room} className={styles.pages} aria-label={label}>
                {width > 0 && pages.map((page, index) => {
                    const scale = wide / page.w;
                    const here = items.filter((i) => everyPage || i.page === index);
                    const drawn = draft && (everyPage || draft.page === index) ? draft : null;
                    return (
                        <figure key={index} className={styles.sheet}>
                            <PageCanvas doc={doc} index={index} page={page} width={wide}>
                                <div data-overlay className={styles.overlay} data-drawing={drawing || undefined}
                                    onPointerDown={(e) => down(e, index)} onPointerMove={(e) => move(e, index)} onPointerUp={(e) => up(e, index)} onPointerCancel={() => { act.current = null; setDraft(null); }}>
                                    <svg className={styles.ink} viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
                                        {[...here, ...(drawn ? [drawn] : [])].filter((i) => i.points).map((i, n) => (
                                            <polyline key={i.id || `d${n}`} points={i.points.map((p) => p.join(",")).join(" ")} fill="none" stroke={i.color || "#1F44C2"} vectorEffect="non-scaling-stroke"
                                                strokeWidth={(i.stroke || 2) * scale} strokeLinecap="round" strokeLinejoin="round" opacity={i.opacity ?? 1} />
                                        ))}
                                    </svg>
                                    {here.map((item) => item.points ? (
                                        <button key={item.id} type="button" aria-label="Drawing" className={styles.inkGrip} data-on={selected === item.id || undefined} style={boundsOf(item.points)}
                                            onPointerDown={(e) => { if (!drawing) { e.stopPropagation(); onSelect?.(item.id); } }} onKeyDown={(e) => keys(e, item)} />
                                    ) : (
                                        <div key={item.id} role="button" tabIndex={0} aria-label={item.name || item.text || item.type || "Area"} className={styles.item} data-on={selected === item.id || undefined}
                                            style={{ left: `${item.x * 100}%`, top: `${item.y * 100}%`, width: `${item.w * 100}%`, height: `${item.h * 100}%` }}
                                            onPointerDown={(e) => !fixed && grab(e, item, "move")} onFocus={() => onSelect?.(item.id)} onKeyDown={(e) => !fixed && keys(e, item)}>
                                            {render(item, scale, selected === item.id, (change) => patch(item.id, change))}
                                            {selected === item.id && !fixed && <span className={styles.handle} onPointerDown={(e) => grab(e, item, "size")} />}
                                        </div>
                                    ))}
                                    {drawn && !drawn.points && <div className={styles.draft} style={{ left: `${drawn.x * 100}%`, top: `${drawn.y * 100}%`, width: `${drawn.w * 100}%`, height: `${drawn.h * 100}%` }} />}
                                </div>
                            </PageCanvas>
                            <figcaption>Page {index + 1} of {pages.length}</figcaption>
                        </figure>
                    );
                })}
            </div>
        </div>
    );
}

function rectOf(a, b) {
    return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) };
}
function boundsOf(points) {
    const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
    const x = Math.min(...xs), y = Math.min(...ys);
    return { left: `${x * 100}%`, top: `${y * 100}%`, width: `${Math.max(0.01, Math.max(...xs) - x) * 100}%`, height: `${Math.max(0.01, Math.max(...ys) - y) * 100}%` };
}
