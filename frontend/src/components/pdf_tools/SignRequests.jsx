import { useEffect, useState } from "react";
import { ArrowDownTrayIcon, LinkIcon, TrashIcon } from "@heroicons/react/24/outline";
import { confirmAction } from "@/components/ConfirmDialog";
import { getSignFile, getSignRequests, newSignLink, reason, removeSignRequest } from "@/services/functions/pdfTools";
import { save } from "./pdf";
import styles from "./pdfTools.module.css";

const STATES = { waiting: "Waiting", completed: "Signed by everyone", declined: "Declined", cancelled: "Cancelled", expired: "Expired", opened: "Opened", signed: "Signed" };
const day = (value) => new Date(value).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

function CopyLink({ link }) {
    const [copied, setCopied] = useState(false);
    const full = `${window.location.origin}${link.path}`;
    return (
        <li className={styles.link}>
            <span><b>{link.name}</b>{link.emailed ? ` · emailed to ${link.email}` : link.email ? " · not emailed, send the link yourself" : ""}</span>
            <input readOnly value={full} aria-label={`Link for ${link.name}`} onFocus={(e) => e.target.select()} />
            <button type="button" onClick={async () => { try { await navigator.clipboard.writeText(full); setCopied(true); } catch { /* the box can be copied by hand */ } }}>{copied ? "Copied" : "Copy"}</button>
        </li>
    );
}

/** The links, right after sending: the only time they are shown. */
export function SentLinks({ sent, onAgain }) {
    return (
        <section className={styles.result}>
            <header><div><h2>Sent for signing</h2><p>Each person has a link of their own. Anyone who has a link can sign as that person, so give it to them only. The links are shown once; a new one can be made under “Sent for signing”.</p></div></header>
            <ul className={styles.links}>{sent.links.map((link) => <CopyLink key={link.signer} link={link} />)}</ul>
            <footer><button type="button" onClick={onAgain}>Do another</button></footer>
        </section>
    );
}

export default function SignRequests() {
    const [rows, setRows] = useState(null);
    const [problem, setProblem] = useState("");
    const [links, setLinks] = useState({});
    async function load() {
        try { setRows((await getSignRequests()).requests); } catch (error) { setProblem(await reason(error)); setRows([]); }
    }
    useEffect(() => { load(); }, []);
    async function attempt(work) {
        setProblem("");
        try { await work(); } catch (error) { setProblem(await reason(error)); }
    }
    if (!rows) return <p className={styles.quiet} role="status">Loading…</p>;
    return (
        <div className={styles.requests}>
            {problem && <p role="alert" className={styles.problem}>{problem}</p>}
            {!rows.length && <p className={styles.quiet}>Nothing has been sent for signing yet.</p>}
            {rows.map((row) => (
                <article key={row.id} className={styles.request}>
                    <header>
                        <h3>{row.title}</h3>
                        <span data-state={row.status}>{STATES[row.status]}</span>
                    </header>
                    <small>{row.file_name} · sent {day(row.created_at)}{row.status === "waiting" ? ` · until ${day(row.expires_at)}` : ""}</small>
                    <ul>
                        {row.signers.map((person) => (
                            <li key={person.id}>
                                <span><b>{person.name}</b> {person.email}</span>
                                <span data-state={person.status}>{STATES[person.status]}{person.reason ? `: ${person.reason}` : ""}</span>
                                {row.status === "waiting" && ["waiting", "opened"].includes(person.status) && (
                                    <button type="button" onClick={() => attempt(async () => { const [link] = await newSignLink(row.id, person.id); setLinks({ ...links, [person.id]: link }); })}><LinkIcon aria-hidden="true" />New link</button>
                                )}
                            </li>
                        ))}
                    </ul>
                    <ul className={styles.links}>{row.signers.filter((p) => links[p.id]).map((p) => <CopyLink key={p.id} link={links[p.id]} />)}</ul>
                    <footer>
                        <button type="button" onClick={() => attempt(async () => save(await getSignFile(row.id, "original"), row.file_name))}><ArrowDownTrayIcon aria-hidden="true" />As sent</button>
                        {row.signers.some((p) => p.status === "signed") && <button type="button" onClick={() => attempt(async () => save(await getSignFile(row.id, "signed"), `${row.title} signed.pdf`))}><ArrowDownTrayIcon aria-hidden="true" />{row.status === "completed" ? "Signed" : "Signed so far"}</button>}
                        <button type="button" className={styles.danger} onClick={async () => {
                            const waiting = row.status === "waiting";
                            if (await confirmAction({ title: waiting ? `Cancel “${row.title}”?` : `Delete “${row.title}”?`, confirmText: waiting ? "Cancel it" : "Delete", cancelText: "Keep it", body: waiting ? "The links stop working at once." : "The document, the signatures and their record are removed for good." })) attempt(async () => { await removeSignRequest(row.id); await load(); });
                        }}><TrashIcon aria-hidden="true" />{row.status === "waiting" ? "Cancel" : "Delete"}</button>
                    </footer>
                </article>
            ))}
        </div>
    );
}
