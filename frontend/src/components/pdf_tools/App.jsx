import { useEffect, useState } from "react";
import Head from "next/head";
import Link from "next/link";
import { useRouter } from "next/router";
import { ArrowLeftIcon, MoonIcon, SunIcon } from "@heroicons/react/24/outline";
import OurLogo from "@/components/OurLogo";
import { useColorMode } from "@/configs/colorMode";
import { applyTheme } from "@/configs/uiThemes";
import { sessionHolder } from "@/services/functions/auth/login";
import { getTools, reason } from "@/services/functions/pdfTools";
import Home from "./Home";
import ToolPage from "./ToolPage";
import Workflow from "./Workflow";
import styles from "./pdfTools.module.css";

/**
 * The PDF tools: a section of their own, beside the portal rather than inside
 * it. It uses whichever portal this browser is signed in to (a browser holds one
 * sign-in), and the header's way back goes there.
 */
export default function PdfToolsApp({ path = [] }) {
    const router = useRouter();
    const { mode, toggle } = useColorMode();
    const [user, setUser] = useState(undefined);
    const [catalog, setCatalog] = useState(null);
    const [problem, setProblem] = useState("");
    const code = path.length === 1 ? path[0].replaceAll("-", "_") : "";
    const tool = catalog?.tools.find((t) => t.code === code);
    const role = user?.role || "admin";

    useEffect(() => { applyTheme(document.documentElement, "classic"); }, []);
    useEffect(() => {
        let gone = false;
        (async () => {
            for (const portal of ["admin", "staff"]) {
                const { answered, user: holder } = await sessionHolder(portal);
                if (gone) return;
                if (!answered) { setProblem("The server could not be reached. Check your connection."); return; }
                if (holder) { setUser(holder); return; }
            }
            setUser(null);
        })();
        return () => { gone = true; };
    }, []);
    useEffect(() => {
        if (!user) return;
        (async () => {
            try { setCatalog(await getTools()); } catch (error) {
                setProblem(error?.response?.status === 403 ? await reason(error, "Your account does not have the PDF tools. Ask your school’s office for them.") : await reason(error));
            }
        })();
    }, [user]);
    useEffect(() => {
        const go = (event) => router.push(`/pdf-tools/${event.detail.replaceAll("_", "-")}`);
        window.addEventListener("pdf-tools-go", go);
        return () => window.removeEventListener("pdf-tools-go", go);
    }, [router]);

    return (
        <div className={styles.app}>
            <Head><title>{tool ? `${tool.title} · PDF tools` : code === "workflow" ? "Workflows · PDF tools" : "PDF tools"} · SchoolCore</title></Head>
            <header className={styles.top}>
                <Link href="/pdf-tools" className={styles.brand}><OurLogo size={32} tone="rail" /><b>PDF tools</b></Link>
                <span className={styles.school}>{user?.profile?.school_name || user?.profile?.name || ""}</span>
                <button type="button" className={styles.mode} onClick={toggle} aria-label={mode === "dark" ? "Switch to light mode" : "Switch to dark mode"}>{mode === "dark" ? <SunIcon /> : <MoonIcon />}</button>
                {user && <Link href={`/${role}`} className={styles.out}><ArrowLeftIcon aria-hidden="true" /><span>Back to the portal</span></Link>}
            </header>
            <main className={styles.body}>
                {problem ? <p role="alert" className={styles.problem}>{problem}</p>
                    : user === null ? (
                        <section className={styles.signIn}>
                            <h1>Sign in to use the PDF tools</h1>
                            <p>They are for a school’s office and its staff.</p>
                            <div><Link href="/admin" className={styles.primary}>School office</Link><Link href="/staff" className={styles.secondary}>Staff</Link></div>
                        </section>
                    ) : !catalog ? <p className={styles.quiet} role="status">Loading…</p>
                        : code === "" && !path.length ? <Home catalog={catalog} />
                            : code === "workflow" ? <Workflow catalog={catalog} />
                                : tool ? <ToolPage key={tool.code} spec={tool} catalog={catalog} />
                                    : <p className={styles.quiet}>There is no such tool. <Link href="/pdf-tools">See all of them.</Link></p>}
            </main>
        </div>
    );
}
