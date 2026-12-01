import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowRightIcon, MagnifyingGlassIcon, QueueListIcon } from "@heroicons/react/24/outline";
import { deleteJob, getJobs, getResult, reason } from "@/services/functions/pdfTools";
import { FROM_TO, iconOf } from "./icons";
import { save } from "./pdf";
import styles from "./pdfTools.module.css";

const FLOW = "create a workflow put your usual tools in a row and run them together several at once";

/** Every tool as a box. Clicking one opens it. */
export default function Home({ catalog }) {
    const [query, setQuery] = useState("");
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const found = useMemo(() => catalog.tools.filter((t) => {
        const text = `${t.title} ${t.about} ${t.accepts.join(" ")} ${t.makes}`.toLowerCase();
        return words.every((w) => text.includes(w));
    }), [catalog, query]); // eslint-disable-line react-hooks/exhaustive-deps
    return (
        <div className={styles.home}>
            <header className={styles.homeHead}>
                <div>
                    <h1>PDF tools</h1>
                    <p>Everything the office does with a PDF. Files are worked on by your school’s own server and removed after an hour.</p>
                </div>
                <label className={styles.search}><MagnifyingGlassIcon aria-hidden="true" /><input type="search" value={query} placeholder="Find a tool" aria-label="Find a tool" onChange={(e) => setQuery(e.target.value)} /></label>
            </header>
            {catalog.groups.map((group) => {
                const tools = found.filter((t) => t.group === group.code);
                if (!tools.length) return null;
                return (
                    <section key={group.code} aria-labelledby={`group-${group.code}`}>
                        <h2 id={`group-${group.code}`}>{group.title}</h2>
                        <div className={styles.boxes}>
                            {tools.map((tool) => {
                                const Icon = iconOf(tool.code), pair = FROM_TO[tool.code];
                                return (
                                    <Link key={tool.code} href={`/pdf-tools/${tool.code.replaceAll("_", "-")}`} className={styles.box} data-off={tool.missing.length > 0 || undefined}>
                                        <span className={styles.boxTop}><Icon aria-hidden="true" />{pair && <span className={styles.pair} aria-hidden="true">{pair[0]}<ArrowRightIcon />{pair[1]}</span>}</span>
                                        <h3>{tool.title}</h3>
                                        <p>{tool.about}</p>
                                        {tool.missing.length > 0 && <small>Needs setting up on the server</small>}
                                    </Link>
                                );
                            })}
                        </div>
                    </section>
                );
            })}
            {words.every((w) => FLOW.includes(w)) && (
                <section aria-labelledby="group-flow">
                    <h2 id="group-flow">Several tools at once</h2>
                    <div className={styles.boxes}>
                        <Link href="/pdf-tools/workflow" className={`${styles.box} ${styles.flowBox}`}>
                            <span className={styles.boxTop}><QueueListIcon aria-hidden="true" /></span>
                            <h3>Create a workflow</h3>
                            <p>Put your usual tools in a row and run them together.</p>
                        </Link>
                    </div>
                </section>
            )}
            {!words.length && <Recent catalog={catalog} />}
            {!found.length && !words.every((w) => FLOW.includes(w)) && <p className={styles.quiet}>No tool matches “{query}”.</p>}
        </div>
    );
}

/** What this person made in the last hour, so a closed tab does not lose it. */
function Recent({ catalog }) {
    const [jobs, setJobs] = useState([]);
    const [problem, setProblem] = useState("");
    const load = () => getJobs().then((all) => setJobs(all.filter((j) => j.status === "done" && j.files?.length)), () => {});
    useEffect(() => { load(); }, []);
    if (!jobs.length) return null;
    const titleOf = (code) => catalog.tools.find((t) => t.code === code)?.title || (code === "form_create" ? "PDF Forms" : "Workflow");
    async function take(job) {
        setProblem("");
        try {
            const many = job.files.length > 1;
            save(await getResult(job.job, many ? "zip" : 0), many ? `${titleOf(job.tool)}.zip` : job.files[0].name);
        } catch (error) { setProblem(await reason(error)); load(); }
    }
    return (
        <section aria-labelledby="recent-files">
            <h2 id="recent-files">Your files from the last hour</h2>
            <ul className={styles.results}>
                {jobs.slice(0, 10).map((job) => (
                    <li key={job.job}>
                        <span title={job.files[0].name}>{job.files.length > 1 ? `${job.files.length} files` : job.files[0].name}</span>
                        <small>{titleOf(job.tool)}, removed at {new Date(job.expires_at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</small>
                        <button type="button" onClick={() => take(job)}>Download</button>
                        <button type="button" onClick={async () => { await deleteJob(job.job).catch(() => {}); load(); }}>Delete</button>
                    </li>
                ))}
            </ul>
            {problem && <p role="alert" className={styles.problem}>{problem}</p>}
        </section>
    );
}
