import { useEffect, useRef, useState } from "react";
import Head from "next/head";
import { CameraIcon, CheckIcon, PhotoIcon } from "@heroicons/react/24/outline";
import OurLogo from "@/components/OurLogo";
import { getPublicScan, sendScanPhoto } from "@/services/functions/pdfPublic";
import styles from "./pdfTools.module.css";

export default function PhoneScan({ token }) {
    const [state, setState] = useState(null);
    const [problem, setProblem] = useState("");
    const [busy, setBusy] = useState(0);
    const camera = useRef(null), gallery = useRef(null);
    useEffect(() => { getPublicScan(token).then(setState, (error) => setProblem(error.message)); }, [token]);
    async function send(list) {
        setProblem("");
        for (const photo of list) {
            setBusy((n) => n + 1);
            try { setState({ ...(state || {}), ...(await sendScanPhoto(token, photo)) }); } catch (error) { setProblem(error.message); }
            setBusy((n) => n - 1);
        }
    }
    return (
        <div className={styles.phone}>
            <Head><title>Scan to PDF · SchoolCore</title><meta name="robots" content="noindex" /></Head>
            <header><OurLogo size={36} /><h1>Scan to PDF</h1></header>
            {!state && !problem && <p className={styles.quiet} role="status">Opening…</p>}
            {state && (
                <>
                    <p>Photograph one sheet at a time, flat and in good light. Each photo goes straight to the computer that showed the code.</p>
                    <button type="button" className={styles.run} disabled={busy > 0} onClick={() => camera.current.click()}><CameraIcon aria-hidden="true" />Take a photo</button>
                    <button type="button" className={styles.secondary} disabled={busy > 0} onClick={() => gallery.current.click()}><PhotoIcon aria-hidden="true" />Choose photos</button>
                    <input ref={camera} type="file" hidden accept="image/jpeg,image/png,image/webp" capture="environment" onChange={(e) => { send([...e.target.files]); e.target.value = ""; }} />
                    <input ref={gallery} type="file" hidden multiple accept="image/jpeg,image/png,image/webp" onChange={(e) => { send([...e.target.files]); e.target.value = ""; }} />
                    <p role="status" className={styles.count}>{busy ? "Sending…" : state.photos ? <><CheckIcon aria-hidden="true" />{state.photos} photo{state.photos === 1 ? "" : "s"} sent</> : "No photos sent yet"}</p>
                </>
            )}
            {problem && <p role="alert" className={styles.problem}>{problem}</p>}
        </div>
    );
}
