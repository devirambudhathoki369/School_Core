import { useEffect, useRef, useState } from "react";
import { PlusIcon, TrashIcon } from "@heroicons/react/24/outline";
import Stage from "../Stage";
import { newId, usePdf } from "../pdf";
import SignaturePad from "./SignaturePad";
import styles from "../pdfTools.module.css";

const TONES = ["#1F44C2", "#A96704", "#0E7C86", "#8B3FB8", "#B42318", "#3F6212"];
const KINDS = [["signature", "Signature"], ["name", "Name"], ["date", "Date"], ["text", "Text"]];
const today = () => new Date().toLocaleDateString("en-CA");

/** Sign a file yourself: make a signature, click where it goes. */
export function SignSelf({ file, onChange }) {
    const { doc, pages, error } = usePdf(file);
    const [items, setItems] = useState([]);
    const [selected, setSelected] = useState(null);
    const [signature, setSignature] = useState(null); // { file, url, ratio }
    const [tool, setTool] = useState("image");
    const last = useRef("");

    function ready(made, ratio) {
        if (last.current) URL.revokeObjectURL(last.current);
        last.current = made ? URL.createObjectURL(made) : "";
        setSignature(made ? { file: made, ratio, url: last.current } : null);
    }
    useEffect(() => () => { if (last.current) URL.revokeObjectURL(last.current); }, []);
    useEffect(() => {
        const placed = signature ? items : items.filter((i) => i.type !== "image");
        onChange(placed.map(({ id, keep, ...i }) => (i.type === "image" ? { ...i, asset: 0 } : i)), signature ? [signature.file] : []);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [items, signature]);

    if (error) return <p role="alert" className={styles.problem}>{error}</p>;
    if (!doc) return <p className={styles.quiet} role="status">Opening the file…</p>;
    function made(page, rect) {
        const size = pages[page];
        if (tool === "image") {
            if (!signature) return null;
            const w = rect.w || 0.26, h = (w * size.w * signature.ratio) / size.h;
            return { type: "image", keep: true, name: "Signature", x: Math.max(0, Math.min(rect.x, 1 - w)), y: Math.max(0, Math.min(rect.w ? rect.y : rect.y - h / 2, 1 - h)), w, h };
        }
        const w = rect.w || 0.22, h = 20 / size.h;
        return { type: "text", text: tool === "date" ? today() : "", size: 12, color: "#111827", font: "sans", x: Math.min(rect.x, 1 - w), y: Math.max(0, rect.y - h / 2), w, h };
    }
    return (
        <>
            <SignaturePad onReady={ready} />
            <div className={styles.bar}>
                {[["image", "Place signature"], ["date", "Date"], ["text", "Text"], ["", "Move"]].map(([code, label]) => <button key={label} type="button" data-on={tool === code || undefined} aria-pressed={tool === code} onClick={() => setTool(code)}>{label}</button>)}
                <button type="button" disabled={!selected} onClick={() => { setItems(items.filter((i) => i.id !== selected)); setSelected(null); }}><TrashIcon aria-hidden="true" />Remove</button>
                <span>{tool === "image" ? (signature ? "Click the page where the signature goes." : "Make your signature first.") : ""}</span>
            </div>
            <Stage doc={doc} pages={pages} items={items} setItems={setItems} selected={selected} onSelect={setSelected} drawing={tool ? "spot" : null}
                onBox={(page, rect) => { const item = made(page, rect); if (item) setTool(""); return item; }}
                render={(item, scale, on, patch) => item.type === "image"
                    ? <img className={styles.imageItem} src={signature?.url} alt="" draggable={false} />
                    : <input className={styles.textItem} value={item.text} placeholder="Write here" aria-label="Text" onPointerDown={(e) => { if (on) e.stopPropagation(); }} onChange={(e) => patch({ text: e.target.value })} style={{ fontSize: item.size * scale }} />} />
        </>
    );
}

/** Ask others: who signs, and where. `onChange({ title, message, days, signers })`. */
export function SignOthers({ file, onChange }) {
    const { doc, pages, error } = usePdf(file);
    const [people, setPeople] = useState([{ id: newId(), name: "", email: "" }]);
    const [items, setItems] = useState([]);
    const [selected, setSelected] = useState(null);
    const [who, setWho] = useState(0);
    const [kind, setKind] = useState("signature");
    const [title, setTitle] = useState(file.name.replace(/\.pdf$/i, ""));
    const [message, setMessage] = useState("");
    const [days, setDays] = useState(14);

    useEffect(() => {
        onChange({
            title, message, days,
            signers: people.map((p) => ({ name: p.name.trim(), email: p.email.trim(), fields: items.filter((i) => i.person === p.id).map(({ kind: k, page, x, y, w, h }) => ({ kind: k, page, x, y, w, h })) })),
        });
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [people, items, title, message, days]);

    const person = people[Math.min(who, people.length - 1)];
    const toneOf = (id) => TONES[Math.max(0, people.findIndex((p) => p.id === id)) % TONES.length];
    const edit = (id, change) => setPeople(people.map((p) => (p.id === id ? { ...p, ...change } : p)));
    if (error) return <p role="alert" className={styles.problem}>{error}</p>;
    if (!doc) return <p className={styles.quiet} role="status">Opening the file…</p>;
    return (
        <>
            <div className={styles.people}>
                <label className={styles.field}><span className={styles.label}>Title</span><input type="text" maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} /></label>
                <label className={styles.field}><span className={styles.label}>Message (optional)</span><textarea rows={2} maxLength={1000} value={message} onChange={(e) => setMessage(e.target.value)} /></label>
                <label className={styles.field}><span className={styles.label}>The link works for</span><select value={days} onChange={(e) => setDays(Number(e.target.value))}>{[3, 7, 14, 30, 60, 90].map((d) => <option key={d} value={d}>{d} days</option>)}</select></label>
                <span className={styles.label}>Who signs</span>
                {people.map((p, n) => (
                    <div key={p.id} className={styles.person} data-on={person.id === p.id || undefined}>
                        <button type="button" className={styles.swatch} aria-label={`Place boxes for ${p.name || `person ${n + 1}`}`} aria-pressed={person.id === p.id} onClick={() => setWho(n)}><i style={{ background: toneOf(p.id) }} /></button>
                        <input type="text" placeholder="Name" aria-label="Name" maxLength={80} value={p.name} onFocus={() => setWho(n)} onChange={(e) => edit(p.id, { name: e.target.value })} />
                        <input type="email" placeholder="Email (optional)" aria-label="Email" maxLength={254} value={p.email} onFocus={() => setWho(n)} onChange={(e) => edit(p.id, { email: e.target.value })} />
                        <button type="button" aria-label="Remove" disabled={people.length === 1} onClick={() => { setPeople(people.filter((o) => o.id !== p.id)); setItems(items.filter((i) => i.person !== p.id)); setWho(0); }}><TrashIcon /></button>
                    </div>
                ))}
                {people.length < 10 && <div className={styles.bar}><button type="button" onClick={() => { setPeople([...people, { id: newId(), name: "", email: "" }]); setWho(people.length); }}><PlusIcon aria-hidden="true" />Add a person</button></div>}
            </div>
            <div className={`${styles.bar} ${styles.sticky}`}>
                <span>{person.name || "This person"}:</span>
                {KINDS.map(([code, label]) => <button key={code} type="button" data-on={kind === code || undefined} aria-pressed={kind === code} onClick={() => setKind(code)}>{label}</button>)}
                <button type="button" data-on={kind === "" || undefined} onClick={() => setKind("")}>Move</button>
                <button type="button" disabled={!selected} onClick={() => { setItems(items.filter((i) => i.id !== selected)); setSelected(null); }}><TrashIcon aria-hidden="true" />Remove</button>
            </div>
            <Stage doc={doc} pages={pages} items={items} setItems={setItems} selected={selected} onSelect={setSelected} drawing={kind ? "spot" : null}
                onBox={(page, rect) => {
                    const size = pages[page];
                    const w = rect.w || (kind === "signature" ? 0.3 : 0.22), h = rect.h || (kind === "signature" ? 52 / size.h : 20 / size.h);
                    return { person: person.id, kind, name: kind, x: Math.max(0, Math.min(rect.x, 1 - w)), y: Math.max(0, Math.min(rect.y, 1 - h)), w, h };
                }}
                render={(item) => {
                    const owner = people.find((p) => p.id === item.person);
                    return <span className={styles.signBox} style={{ borderColor: toneOf(item.person), color: toneOf(item.person) }}>{KINDS.find(([c]) => c === item.kind)?.[1]}<small>{owner?.name || ""}</small></span>;
                }} />
        </>
    );
}
