import { useEffect, useState } from "react";
import { TrashIcon } from "@heroicons/react/24/outline";
import { runJob } from "@/services/functions/pdfTools";
import Stage from "../Stage";
import { newId, usePdf } from "../pdf";
import styles from "../pdfTools.module.css";

const KINDS = [["text", "Text box"], ["checkbox", "Tick box"], ["radio", "One of several"], ["choice", "Drop-down"], ["list", "List"]];

/** The fields of a form, or the places that look like they want one, as the server finds them. */
export function useForm(file) {
    const [state, setState] = useState({ loading: true, fields: [], suggested: [], error: "" });
    useEffect(() => {
        let gone = false;
        setState({ loading: true, fields: [], suggested: [], error: "" });
        if (!file) return undefined;
        runJob("form_read", [file], {}, []).then(
            (job) => { if (!gone && job) setState({ loading: false, fields: job.data.fields, suggested: job.data.suggested, xfa: job.data.xfa, error: "" }); },
            (error) => { if (!gone) setState({ loading: false, fields: [], suggested: [], error: error.message }); },
        );
        return () => { gone = true; };
    }, [file]);
    return state;
}

export function FormFill({ file, form, values, setValues }) {
    const { doc, pages, error } = usePdf(file);
    if (error || form.error) return <p role="alert" className={styles.problem}>{error || form.error}</p>;
    if (!doc) return <p className={styles.quiet} role="status">Opening the file…</p>;
    const set = (name, value) => setValues({ ...values, [name]: value });
    return (
        <>
            {form.xfa && <p className={styles.quiet}>This form has a second version inside it that only Adobe Reader shows. The answers go into the ordinary one.</p>}
            <Stage doc={doc} pages={pages} items={form.fields.map((f, n) => ({ id: n + 1, ...f }))} setItems={() => {}} fixed
                render={(field, scale) => {
                    const value = values[field.name];
                    const size = { fontSize: Math.max(7, Math.min(16, field.h * pages[field.page].h * scale * 0.55)) };
                    if (field.type === "checkbox") return <input type="checkbox" className={styles.formCheck} aria-label={field.label} disabled={field.readonly} checked={value === true || value === field.state} onChange={(e) => set(field.name, e.target.checked ? field.state : "")} />;
                    if (field.type === "radio") return <input type="radio" className={styles.formCheck} aria-label={`${field.label}: ${field.state}`} disabled={field.readonly} checked={value === field.state} onChange={() => set(field.name, field.state)} />;
                    if (field.type === "choice" || field.type === "list") {
                        return (
                            <select className={styles.formField} style={size} aria-label={field.label} disabled={field.readonly} multiple={field.multiple} value={field.multiple ? (Array.isArray(value) ? value : value ? [value] : []) : value || ""}
                                onChange={(e) => set(field.name, field.multiple ? [...e.target.selectedOptions].map((o) => o.value) : e.target.value)}>
                                {!field.multiple && <option value="" />}
                                {field.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                            </select>
                        );
                    }
                    if (field.type === "signature") return <span className={styles.formField} title="Use Sign PDF for this">Signature</span>;
                    return field.multiline
                        ? <textarea className={styles.formField} style={{ fontSize: Math.max(7, 10 * scale) }} aria-label={field.label} readOnly={field.readonly} value={value || ""} onChange={(e) => set(field.name, e.target.value)} />
                        : <input type="text" className={styles.formField} style={size} aria-label={field.label} readOnly={field.readonly} value={value || ""} onChange={(e) => set(field.name, e.target.value)} />;
                }} />
        </>
    );
}

export function FormCreate({ file, form, onChange }) {
    const { doc, pages, error } = usePdf(file);
    const [items, setItems] = useState([]);
    const [selected, setSelected] = useState(null);
    const [kind, setKind] = useState("text");
    useEffect(() => { if (!form.loading && form.suggested.length) setItems(form.suggested.map((f) => ({ id: newId(), ...f }))); }, [form.loading]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { onChange(items.map(({ id, ...f }) => ({ ...f, options: typeof f.options === "string" ? f.options.split("\n") : f.options }))); }, [items]); // eslint-disable-line react-hooks/exhaustive-deps
    if (error || form.error) return <p role="alert" className={styles.problem}>{error || form.error}</p>;
    if (!doc || form.loading) return <p className={styles.quiet} role="status">Looking for places to write…</p>;
    const chosen = items.find((i) => i.id === selected);
    const edit = (change) => setItems(items.map((i) => (i.id === selected ? { ...i, ...change } : i)));
    const nameFor = (type) => { let n = 1; while (items.some((i) => i.name === `${type} ${n}`)) n++; return `${type} ${n}`; };
    return (
        <>
            {form.suggested.length > 0 && <p className={styles.quiet}>{form.suggested.length} place{form.suggested.length === 1 ? "" : "s"} to write {form.suggested.length === 1 ? "was" : "were"} found. Change, remove or add to them.</p>}
            <div className={`${styles.bar} ${styles.sticky}`}>
                {KINDS.map(([code, label]) => <button key={code} type="button" data-on={kind === code || undefined} aria-pressed={kind === code} onClick={() => { setKind(code); setSelected(null); }}>{label}</button>)}
                <button type="button" data-on={kind === "" || undefined} onClick={() => setKind("")}>Move</button>
                <button type="button" disabled={!chosen} onClick={() => { setItems(items.filter((i) => i.id !== selected)); setSelected(null); }}><TrashIcon aria-hidden="true" />Remove</button>
                <span>{items.length} field{items.length === 1 ? "" : "s"}</span>
            </div>
            {chosen && (
                <div className={styles.props}>
                    <label>{chosen.type === "radio" ? "Question" : "Name"}<input type="text" maxLength={80} value={chosen.name} onChange={(e) => edit({ name: e.target.value })} /></label>
                    {chosen.type === "radio" && <label>This choice<input type="text" maxLength={40} value={chosen.option || ""} onChange={(e) => edit({ option: e.target.value })} /></label>}
                    {(chosen.type === "choice" || chosen.type === "list") && <label>Choices, one on each line<textarea rows={3} value={Array.isArray(chosen.options) ? chosen.options.join("\n") : chosen.options || ""} onChange={(e) => edit({ options: e.target.value })} /></label>}
                    {chosen.type === "text" && <label className={styles.inline}><input type="checkbox" checked={!!chosen.multiline} onChange={(e) => edit({ multiline: e.target.checked })} />Several lines</label>}
                    <label className={styles.inline}><input type="checkbox" checked={!!chosen.required} onChange={(e) => edit({ required: e.target.checked })} />Must be filled</label>
                </div>
            )}
            <Stage doc={doc} pages={pages} items={items} setItems={setItems} selected={selected} onSelect={setSelected} drawing={kind ? "spot" : null}
                onBox={(page, rect) => {
                    const small = kind === "checkbox" || kind === "radio", size = pages[page];
                    const w = rect.w || (small ? 14 / size.w : 0.3), h = rect.h || (small ? 14 / size.h : kind === "list" ? 60 / size.h : 20 / size.h);
                    const group = [...items].reverse().find((i) => i.type === "radio");
                    setKind("");
                    return {
                        type: kind, x: Math.min(rect.x, 1 - w), y: Math.min(rect.y, 1 - h), w, h,
                        name: kind === "radio" && group ? group.name : nameFor(kind), ...(kind === "radio" ? { option: `choice ${items.filter((i) => i.type === "radio").length + 1}` } : {}),
                        ...(kind === "choice" || kind === "list" ? { options: ["First", "Second"] } : {}),
                    };
                }}
                render={(item) => <span className={styles.formBox} data-kind={item.type}>{item.type === "checkbox" || item.type === "radio" ? "" : item.name}</span>} />
        </>
    );
}
