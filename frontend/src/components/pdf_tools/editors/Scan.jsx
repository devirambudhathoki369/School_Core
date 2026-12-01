import { useEffect, useRef, useState } from "react";
import QRCode from "react-qr-code";
import { closeScan, getScan, getScanPhoto, openScan, reason } from "@/services/functions/pdfTools";
import styles from "../pdfTools.module.css";

/** A code for the phone's camera to open. Photos it sends are added as they come. */
export default function Scan({ onPhotos }) {
    const [session, setSession] = useState(null);
    const [problem, setProblem] = useState("");
    const [count, setCount] = useState(0);
    const had = useRef(new Set());
    const add = useRef(onPhotos);
    add.current = onPhotos;

    async function start() {
        setProblem("");
        try { setSession(await openScan()); } catch (error) { setProblem(await reason(error)); }
    }
    useEffect(() => {
        if (!session) return undefined;
        let gone = false, timer = null;
        async function look() {
            try {
                const { photos } = await getScan(session.token);
                for (const name of photos) {
                    if (gone || had.current.has(name)) continue;
                    had.current.add(name);
                    const blob = await getScanPhoto(session.token, name);
                    if (gone) return;
                    setCount((c) => c + 1);
                    add.current([new File([blob], `scan ${had.current.size}.jpg`, { type: "image/jpeg" })]);
                }
            } catch (error) {
                if (error?.response?.status === 404 && !gone) { setProblem("The code has closed."); setSession(null); return; }
            }
            if (!gone) timer = setTimeout(look, 2500);
        }
        look();
        return () => { gone = true; clearTimeout(timer); closeScan(session.token).catch(() => {}); };
    }, [session]);

    const link = session && typeof window !== "undefined" ? `${window.location.origin}/scan/${session.token}` : "";
    return (
        <section className={styles.scan}>
            {!session ? (
                <>
                    <h3>Use your phone’s camera</h3>
                    <p>Show a code here, open it with your phone, and photograph each sheet. The photos appear on this page.</p>
                    <button type="button" className={styles.primary} onClick={start}>Show the code</button>
                </>
            ) : (
                <>
                    <span className={styles.qr}><QRCode value={link} size={168} /></span>
                    <div>
                        <h3>Open this with your phone</h3>
                        <p>Point the phone’s camera at the code. It works for 20 minutes, and whoever has it can only add photos.</p>
                        <p role="status">{count ? `${count} photo${count === 1 ? "" : "s"} received.` : "Waiting for photos…"}</p>
                        <button type="button" onClick={() => setSession(null)}>Close the code</button>
                    </div>
                </>
            )}
            {problem && <p role="alert" className={styles.problem}>{problem}</p>}
        </section>
    );
}
