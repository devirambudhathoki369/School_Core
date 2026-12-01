import { useEffect, useRef, useState } from "react";
import PageCanvas from "../PageCanvas";
import { usePdf } from "../pdf";
import { readPages } from "./PagePicker";
import styles from "../pdfTools.module.css";

const FONTS = { sans: "'Noto Sans', var(--font-app), sans-serif", serif: "'Noto Serif', Georgia, serif", mono: "'Noto Sans Mono', var(--font-mono), monospace" };
const MM = 72 / 25.4;
const PLACES = {
    "top-left": [0, 0], top: [0.5, 0], "top-right": [1, 0], left: [0, 0.5], center: [0.5, 0.5], right: [1, 0.5],
    "bottom-left": [0, 1], bottom: [0.5, 1], "bottom-right": [1, 1],
};
const FLEX = { 0: "flex-start", 0.5: "center", 1: "flex-end" };

/**
 * What a watermark or a page number will look like, on the first pages. The
 * numbers are the server's own (engine/edit.py): every size here is in points,
 * drawn at `scale` pixels for each.
 */
export default function StampPreview({ kind, file, options, picture }) {
    const { doc, pages, error } = usePdf(file);
    const box = useRef(null);
    const [width, setWidth] = useState(0);
    const [url, setUrl] = useState("");
    useEffect(() => {
        const el = box.current;
        if (!el) return undefined;
        const measure = () => setWidth(Math.max(200, Math.min(420, el.clientWidth - 32)));
        measure();
        const watch = new ResizeObserver(measure);
        watch.observe(el);
        return () => watch.disconnect();
    }, [doc]);
    useEffect(() => {
        if (!picture) { setUrl(""); return undefined; }
        const made = URL.createObjectURL(picture);
        setUrl(made);
        return () => URL.revokeObjectURL(made);
    }, [picture]);
    if (error) return <p role="alert" className={styles.problem}>{error}</p>;
    if (!doc) return <p className={styles.quiet} role="status">Opening the file…</p>;
    const written = String(options.pages || "").trim();
    const chosen = written ? pagesOf(written, pages.length) : pages.map((_, n) => n);
    return (
        <div ref={box} className={styles.previews} aria-label="How it will look">
            {width > 0 && pages.slice(0, 6).map((page, n) => {
                const scale = width / page.w;
                const place = chosen ? chosen.indexOf(n) : -1;
                return (
                    <figure key={n}>
                        <PageCanvas doc={doc} index={n} page={page} width={width}>
                            {place >= 0 && (
                                <div className={styles.overlay} style={{ overflow: "hidden", pointerEvents: "none" }} aria-hidden="true">
                                    {kind === "watermark" ? <Watermark page={page} scale={scale} options={options} url={url} />
                                        : <PageNumber page={page} scale={scale} options={options} k={place} total={chosen.length} />}
                                </div>
                            )}
                        </PageCanvas>
                        <figcaption>Page {n + 1}{place < 0 ? ", left alone" : ""}</figcaption>
                    </figure>
                );
            })}
            {pages.length > 6 && <p className={styles.quiet}>And {pages.length - 6} more page{pages.length === 7 ? "" : "s"}.</p>}
        </div>
    );
}

function pagesOf(text, total) {
    if (text === "odd" || text === "even") return Array.from({ length: total }, (_, n) => n).filter((n) => (n % 2 === 0) === (text === "odd"));
    const set = readPages(text, total);
    return set ? [...set].sort((a, b) => a - b) : null;
}

function Watermark({ page, scale, options, url }) {
    const opacity = Math.max(5, Math.min(100, Number(options.opacity) || 30)) / 100;
    const turn = { transform: `rotate(${-Number(options.angle || 0)}deg)` };
    const inner = options.kind === "image"
        ? (url ? <img src={url} alt="" style={{ width: (page.w * Math.max(5, Math.min(100, Number(options.scale) || 40)) / 100) * scale, display: "block" }} /> : null)
        : (
            <div style={{ fontFamily: FONTS[options.font], fontSize: Math.max(6, Math.min(200, Number(options.size) || 60)) * scale, fontWeight: options.bold ? 700 : 400, fontStyle: options.italic ? "italic" : "normal", color: options.color, whiteSpace: "pre", textAlign: "center", lineHeight: 1.25 }}>
                {String(options.text || "").split("\n").filter((l) => l.trim()).join("\n")}
            </div>
        );
    if (options.tile) {
        const stepX = Math.max(140, page.w / 2.4), stepY = Math.max(110, page.h / 4.5);
        const cells = [];
        for (let r = 0; r < Math.ceil(page.h / stepY); r++) {
            for (let c = 0; c < Math.ceil(page.w / stepX); c++) {
                cells.push(
                    <div key={`${r}-${c}`} style={{ position: "absolute", left: c * stepX * scale, top: r * stepY * scale, width: stepX * scale, height: stepY * scale, display: "flex", alignItems: "center", justifyContent: "center", opacity }}>
                        <div style={turn}>{inner}</div>
                    </div>
                );
            }
        }
        return cells;
    }
    const [px, py] = PLACES[options.place] || PLACES.center;
    return (
        <div style={{ position: "absolute", inset: 24 * scale, display: "flex", alignItems: FLEX[py], justifyContent: FLEX[px], opacity }}>
            <div style={turn}>{inner}</div>
        </div>
    );
}

const NEPALI = "०१२३४५६७८९";
function roman(n) {
    let out = "";
    for (const [value, letters] of [[1000, "m"], [900, "cm"], [500, "d"], [400, "cd"], [100, "c"], [90, "xc"], [50, "l"], [40, "xl"], [10, "x"], [9, "ix"], [5, "v"], [4, "iv"], [1, "i"]]) {
        while (n >= value) { out += letters; n -= value; }
    }
    return out || "0";
}
const numeral = (n, kind) => (kind === "nepali" ? String(n).replace(/\d/g, (d) => NEPALI[d]) : kind === "roman" ? roman(n) : String(n));

function PageNumber({ page, scale, options, k, total }) {
    const first = Number(options.first) || 0;
    const text = String(options.format || "{n}").replaceAll("{n}", numeral(first + k, options.numerals)).replaceAll("{total}", numeral(first + total - 1, options.numerals));
    let place = options.place;
    if (options.mirror && k % 2 && !["top", "bottom"].includes(place)) place = place.includes("left") ? place.replace("left", "right") : place.replace("right", "left");
    const [px, py] = PLACES[place] || PLACES.bottom;
    const points = Math.max(5, Math.min(60, Number(options.size) || 10)), margin = Math.max(0, Number(options.margin) || 0) * MM, high = points * 1.6;
    return (
        <div style={{
            position: "absolute", left: margin * scale, width: (page.w - 2 * margin) * scale, top: (py === 0 ? margin : page.h - margin - high) * scale, height: high * scale,
            fontFamily: FONTS[options.font], fontSize: points * scale, fontWeight: options.bold ? 700 : 400, color: options.color, textAlign: { 0: "left", 0.5: "center", 1: "right" }[px], lineHeight: `${high * scale}px`, whiteSpace: "nowrap",
        }}>{text}</div>
    );
}
