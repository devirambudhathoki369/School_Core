import { useEffect, useRef, useState } from "react";
import Head from "next/head";
import { ArrowDownTrayIcon, CheckIcon } from "@heroicons/react/24/outline";
import OurLogo from "@/components/OurLogo";
import { declineSignature, getPublicSign, getPublicSignFile, sendSignature } from "@/services/functions/pdfPublic";
import SignaturePad from "./editors/SignaturePad";
import Stage from "./Stage";
import { save, usePdf } from "./pdf";
import styles from "./pdfTools.module.css";

const WORDS = { signature: "Signature", name: "Name", date: "Date", text: "Write here" };

export default function SignDocument({ token }) {
    const [info, setInfo] = useState(null);
    const [file, setFile] = useState(null);
    const [problem, setProblem] = useState("");
    const [name, setName] = useState("");
    const [agree, setAgree] = useState(false);
    const [signature, setSignature] = useState(null);
    const [answers, setAnswers] = useState({});
    const [busy, setBusy] = useState(false);
    const [finished, setFinished] = useState("");
    const [declining, setDeclining] = useState(false);
    const [why, setWhy] = useState("");
    const last = useRef("");
    const { doc, pages, error } = usePdf(file);

    async function load() {
        try {
            const data = await getPublicSign(token);
            setInfo(data);
            setName((now) => now || data.me.name);
            setFile(await getPublicSignFile(token));
        } catch (caught) { setProblem(caught.message); }
    }
    useEffect(() => { load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [token]);
    useEffect(() => () => { if (last.current) URL.revokeObjectURL(last.current); }, []);
    function ready(made) {
        if (last.current) URL.revokeObjectURL(last.current);
        last.current = made ? URL.createObjectURL(made) : "";
        setSignature(made ? { file: made, url: last.current } : null);
    }
    async function act(work, words) {
        setBusy(true);
        setProblem("");
        try { await work(); setFinished(words); await load(); } catch (caught) { setProblem(caught.message); } finally { setBusy(false); }
    }
    const open = info && info.status === "waiting" && ["waiting", "opened"].includes(info.me.status);
    const items = (info?.fields || []).map((f) => ({ ...f, name: WORDS[f.kind] }));

    return (
        <div className={styles.signPage}>
            <Head><title>{info ? `Sign: ${info.title}` : "Sign a document"} · SchoolCore</title><meta name="robots" content="noindex" /></Head>
            <header className={styles.signHead}>
                <OurLogo size={36} />
                <div>
                    <h1>{info?.title || "Sign a document"}</h1>
                    {info && <p>{info.sender} asks {info.me.name} to sign.{info.message ? ` “${info.message}”` : ""}</p>}
                </div>
            </header>
            {problem && <p role="alert" className={styles.problem}>{problem}</p>}
            {finished && <p role="status" className={styles.finished}><CheckIcon aria-hidden="true" />{finished}</p>}
            {info && !open && !finished && <p className={styles.quiet}>{info.me.status === "signed" ? "You have signed this document." : info.me.status === "declined" ? "You declined to sign this document." : "This document is no longer waiting to be signed."}</p>}
            {info && (
                <div className={styles.work} data-wide>
                    <div className={styles.main}>
                        {error && <p role="alert" className={styles.problem}>{error}</p>}
                        {!doc && !error && <p className={styles.quiet} role="status">Opening the document…</p>}
                        {doc && <Stage doc={doc} pages={pages} items={info.me.status === "signed" && info.status === "completed" ? [] : items} setItems={() => {}} fixed label="The document"
                            render={(field) => field.kind === "signature"
                                ? (signature ? <img className={styles.imageItem} src={signature.url} alt="Your signature" /> : <span className={styles.signBox}>Signature</span>)
                                : field.kind === "text" && open ? <input className={styles.formField} aria-label="Text" maxLength={200} value={answers[field.id] || ""} placeholder="Write here" onChange={(e) => setAnswers({ ...answers, [field.id]: e.target.value })} />
                                    : <span className={styles.signBox}>{field.kind === "name" ? name : field.kind === "date" ? new Date().toLocaleDateString("en-CA") : answers[field.id] || ""}</span>} />}
                    </div>
                    <aside className={styles.side}>
                        {open && (
                            <>
                                <span className={styles.label}>Your signature</span>
                                <SignaturePad name={info.me.name} onReady={ready} />
                                <label className={styles.field}><span className={styles.label}>Your full name</span><input type="text" maxLength={80} value={name} autoComplete="name" onChange={(e) => setName(e.target.value)} /></label>
                                <label className={styles.flag}><input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} /><span>I have read this document and agree to sign it. The time, my network address and my device are recorded with my signature.</span></label>
                                <button type="button" className={styles.run} disabled={busy || !signature || !agree || name.trim().length < 2} onClick={() => act(() => sendSignature(token, { name: name.trim(), signature: signature.file, answers }), "Signed. Thank you.")}>{busy ? "Signing…" : "Sign"}</button>
                                {!declining ? <button type="button" className={styles.secondary} disabled={busy} onClick={() => setDeclining(true)}>I do not want to sign</button> : (
                                    <div className={styles.field}>
                                        <label className={styles.label} htmlFor="why">Why not? The sender sees this.</label>
                                        <textarea id="why" rows={2} maxLength={300} value={why} onChange={(e) => setWhy(e.target.value)} />
                                        <button type="button" className={styles.danger} disabled={busy} onClick={() => act(() => declineSignature(token, why), "You declined to sign. The sender can see this.")}>Decline</button>
                                        <button type="button" onClick={() => setDeclining(false)}>Go back</button>
                                    </div>
                                )}
                            </>
                        )}
                        {file && <button type="button" className={styles.secondary} onClick={() => save(file, info.file_name)}><ArrowDownTrayIcon aria-hidden="true" />{info.status === "completed" ? "Download the signed document" : "Download the document"}</button>}
                        {info.others.length > 0 && <p className={styles.quiet}>Also asked: {info.others.map((o) => `${o.name} (${o.status})`).join(", ")}.</p>}
                    </aside>
                </div>
            )}
        </div>
    );
}
