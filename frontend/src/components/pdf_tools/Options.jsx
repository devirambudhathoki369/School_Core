import { useId } from "react";
import styles from "./pdfTools.module.css";

/** The starting options of a tool, as the server declares them. */
export function defaultsOf(spec) {
    return Object.fromEntries((spec?.options || []).map((o) => [o.name, o.default]));
}

/** Is this option asked for, given the others? (`when: {mode: ["ranges"]}`) */
export function isAsked(option, values) {
    return Object.entries(option.when || {}).every(([name, wanted]) => wanted.includes(values[name]));
}

export default function Options({ spec, values, onChange, skip = [], disabled }) {
    const shown = spec.options.filter((o) => o.type !== "data" && !skip.includes(o.name) && isAsked(o, values));
    if (!shown.length) return null;
    return (
        <fieldset className={styles.options} disabled={disabled}>
            {shown.map((option) => <Field key={option.name} option={option} value={values[option.name]} onChange={(value) => onChange({ ...values, [option.name]: value })} />)}
        </fieldset>
    );
}

function Field({ option, value, onChange }) {
    const id = useId();
    const hint = option.hint ? <small id={`${id}-hint`}>{option.hint}</small> : null;
    const described = option.hint ? `${id}-hint` : undefined;

    if (option.type === "flag") {
        return (
            <label className={styles.flag}>
                <input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />
                <span>{option.label}{hint}</span>
            </label>
        );
    }
    if (option.type === "several") {
        return (
            <div className={styles.field} role="group" aria-label={option.label}>
                <span className={styles.label}>{option.label}</span>
                {option.options.map((o) => (
                    <label key={o.value} className={styles.flag}>
                        <input type="checkbox" checked={(value || []).includes(o.value)}
                            onChange={(e) => onChange(e.target.checked ? [...(value || []), o.value] : (value || []).filter((v) => v !== o.value))} />
                        <span>{o.label}</span>
                    </label>
                ))}
            </div>
        );
    }
    if (option.type === "choice" && option.kind === "grid") {
        return (
            <div className={styles.field} role="radiogroup" aria-label={option.label}>
                <span className={styles.label}>{option.label}</span>
                <div className={styles.places}>
                    {option.options.map((o) => (
                        <button key={o.value} type="button" role="radio" aria-checked={value === o.value} title={o.label} aria-label={o.label}
                            data-on={value === o.value || undefined} onClick={() => onChange(o.value)} />
                    ))}
                </div>
            </div>
        );
    }
    if (option.type === "choice" && option.options.length <= 5) {
        return (
            <div className={styles.field} role="radiogroup" aria-label={option.label}>
                <span className={styles.label}>{option.label}</span>
                <div className={styles.choices}>
                    {option.options.map((o) => (
                        <label key={o.value} data-on={value === o.value || undefined}>
                            <input type="radio" name={id} checked={value === o.value} onChange={() => onChange(o.value)} />
                            <span>{o.label}</span>
                        </label>
                    ))}
                </div>
                {hint}
            </div>
        );
    }
    return (
        <div className={styles.field}>
            <label className={styles.label} htmlFor={id}>{option.label}</label>
            {option.type === "choice" && (
                <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
                    {option.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
            )}
            {option.type === "number" && (
                <span className={styles.number}>
                    <input id={id} type="number" min={option.min} max={option.max} step={option.step} value={value} aria-describedby={described}
                        onChange={(e) => onChange(e.target.value === "" ? "" : Number(e.target.value))} />
                    {option.unit && <i>{option.unit}</i>}
                </span>
            )}
            {option.type === "color" && <input id={id} type="color" className={styles.color} value={value} onChange={(e) => onChange(e.target.value)} />}
            {option.type === "long" && <textarea id={id} rows={3} maxLength={option.most} value={value} aria-describedby={described} onChange={(e) => onChange(e.target.value)} />}
            {option.type === "text" && <input id={id} type="text" maxLength={option.most} value={value} aria-describedby={described} autoComplete="off" onChange={(e) => onChange(e.target.value)} />}
            {option.type === "password" && <input id={id} type="password" maxLength={option.most} value={value} aria-describedby={described} autoComplete="new-password" onChange={(e) => onChange(e.target.value)} />}
            {hint}
        </div>
    );
}
