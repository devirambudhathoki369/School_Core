import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowDownIcon, ArrowLeftIcon, ArrowUpIcon, PlusIcon, TrashIcon } from "@heroicons/react/24/outline";
import { confirmAction } from "@/components/ConfirmDialog";
import { deleteWorkflow, getWorkflows, reason, runJob, saveWorkflow } from "@/services/functions/pdfTools";
import Options, { defaultsOf } from "./Options";
import { accepted, Drop, FileList } from "./Files";
import Result from "./Result";
import { iconOf } from "./icons";
import { newId } from "./pdf";
import styles from "./pdfTools.module.css";

const NO_PASSWORDS = ["protect", "unlock"];

/** Tools one after another, kept by name and run on any file. */
export default function Workflow({ catalog }) {
    const tools = useMemo(() => Object.fromEntries(catalog.tools.map((t) => [t.code, t])), [catalog]);
    const [saved, setSaved] = useState(null);
    const [id, setId] = useState(null);
    const [name, setName] = useState("");
    const [steps, setSteps] = useState([]);
    const [files, setFiles] = useState([]);
    const [problem, setProblem] = useState("");
    const [said, setSaid] = useState("");
    const [progress, setProgress] = useState(null);
    const [job, setJob] = useState(null);

    useEffect(() => { (async () => { try { setSaved(await getWorkflows()); } catch (error) { setSaved([]); setProblem(await reason(error)); } })(); }, []);

    const last = steps.length ? tools[steps[steps.length - 1].tool] : null;
    // what can come next: a tool that takes what the last one makes
    const next = catalog.tools.filter((t) => (t.chain || (!steps.length && t.code === "merge")) && !t.missing.length && (!last || t.accepts.includes(last.makes)));
    const first = steps.length ? tools[steps[0].tool] : null;
    const spec = first ? { ...first, code: "workflow", title: "Workflow", max_files: steps.length === 1 ? first.max_files : Math.min(30, first.max_files) } : null;
    const broken = steps.findIndex((s, n) => n > 0 && !tools[s.tool].accepts.includes(tools[steps[n - 1].tool].makes));

    function open(row) {
        setId(row.id);
        setName(row.name);
        setSteps(row.steps.filter((s) => tools[s.tool]).map((s) => ({ id: newId(), tool: s.tool, options: { ...defaultsOf(tools[s.tool]), ...s.options } })));
        setFiles([]); setJob(null); setProblem(""); setSaid("");
    }
    function fresh() { setId(null); setName(""); setSteps([]); setFiles([]); setJob(null); setProblem(""); setSaid(""); }
    function move(from, to) {
        if (to < 0 || to >= steps.length) return;
        const changed = [...steps];
        changed.splice(to, 0, changed.splice(from, 1)[0]);
        setSteps(changed);
        setFiles([]);
    }
    const bare = () => steps.map(({ tool, options }) => ({ tool, options }));
    async function keep() {
        setProblem(""); setSaid("");
        try {
            const row = await saveWorkflow({ id: id || undefined, name, steps: bare() });
            setId(row.id);
            setSaved(await getWorkflows());
            setSaid("Saved. Everyone at the school who has the PDF tools can use it.");
        } catch (error) { setProblem(await reason(error)); }
    }
    async function run() {
        setProblem(""); setSaid("");
        setProgress({ status: "sending", part: 0 });
        try {
            setJob(await runJob("workflow", files.map((f) => f.file), { steps: bare() }, [], { onProgress: setProgress }));
        } catch (error) { setProblem(error.message); } finally { setProgress(null); }
    }
    // a picture cannot be kept in a workflow, nor an area drawn on one file's page
    const options = (tool) => tool.options.filter((o) => !(tool.code === "watermark" && o.name === "kind"))
        .map((o) => (tool.code === "crop" && o.name === "mode" ? { ...o, options: o.options.filter((c) => c.value !== "area") } : o));

    return (
        <div className={styles.tool}>
            <header className={styles.toolHead}>
                <Link href="/pdf-tools" className={styles.back}><ArrowLeftIcon aria-hidden="true" />All tools</Link>
                <h1>Workflows</h1>
                <p>Put tools in a row, keep the row by name, and run it on any file.</p>
            </header>
            <div className={styles.work}>
                <div className={styles.main}>
                    {job ? <Result job={job} spec={{ code: "workflow", title: name || "Workflow" }} catalog={catalog} onAgain={() => { setJob(null); setFiles([]); }} /> : (
                        <>
                            <ol className={styles.steps}>
                                {steps.map((step, n) => {
                                    const tool = tools[step.tool], Icon = iconOf(step.tool);
                                    return (
                                        <li key={step.id} data-broken={broken === n || undefined}>
                                            <header>
                                                <b>{n + 1}</b><Icon aria-hidden="true" /><h3>{tool.title}</h3>
                                                <button type="button" aria-label={`Move ${tool.title} earlier`} disabled={n === 0} onClick={() => move(n, n - 1)}><ArrowUpIcon /></button>
                                                <button type="button" aria-label={`Move ${tool.title} later`} disabled={n === steps.length - 1} onClick={() => move(n, n + 1)}><ArrowDownIcon /></button>
                                                <button type="button" aria-label={`Remove ${tool.title}`} onClick={() => { setSteps(steps.filter((s) => s.id !== step.id)); if (!n) setFiles([]); }}><TrashIcon /></button>
                                            </header>
                                            {broken === n && <p className={styles.problem}>{tool.title} does not take what the step before it makes.</p>}
                                            <Options spec={{ ...tool, options: options(tool) }} values={step.options} onChange={(values) => setSteps(steps.map((s) => (s.id === step.id ? { ...s, options: values } : s)))} />
                                        </li>
                                    );
                                })}
                            </ol>
                            {steps.length < 12 && (
                                <label className={styles.addStep}>
                                    <PlusIcon aria-hidden="true" />
                                    <select value="" aria-label="Add a step" onChange={(e) => {
                                        const tool = tools[e.target.value];
                                        if (!tool) return;
                                        const made = defaultsOf(tool);
                                        if (tool.code === "crop") made.mode = "margins";
                                        setSteps([...steps, { id: newId(), tool: tool.code, options: made }]);
                                    }}>
                                        <option value="">{steps.length ? (next.length ? "Add a step" : "Nothing can follow this step") : "Choose the first step"}</option>
                                        {catalog.groups.map((group) => {
                                            const here = next.filter((t) => t.group === group.code);
                                            return here.length ? <optgroup key={group.code} label={group.title}>{here.map((t) => <option key={t.code} value={t.code}>{t.title}</option>)}</optgroup> : null;
                                        })}
                                    </select>
                                </label>
                            )}
                            {spec && steps.length > 0 && (
                                <>
                                    <h2 className={styles.subhead}>Run it</h2>
                                    {files.length ? <FileList spec={spec} files={files} setFiles={setFiles} onFiles={addFiles} ordered={spec.max_files > 1} /> : <Drop spec={spec} onFiles={addFiles} maxMb={catalog.max_mb} />}
                                </>
                            )}
                        </>
                    )}
                </div>
                <aside className={styles.side}>
                    <label className={styles.field}><span className={styles.label}>Name</span><input type="text" maxLength={80} value={name} placeholder="Such as: Scan for the archive" onChange={(e) => setName(e.target.value)} /></label>
                    {steps.some((s) => NO_PASSWORDS.includes(s.tool)) && <p className={styles.quiet}>A workflow with a password in it can be run but not saved.</p>}
                    <button type="button" className={styles.secondary} disabled={!steps.length || name.trim().length < 2 || broken >= 0} onClick={keep}>{id ? "Save changes" : "Save workflow"}</button>
                    {said && <p role="status" className={styles.quiet}>{said}</p>}
                    {problem && <p role="alert" className={styles.problem}>{problem}</p>}
                    {progress ? <div className={styles.progress} role="status"><span>{progress.text || "Working"}…</span><progress value={progress.total > 1 ? progress.done / progress.total : undefined} max={1} /></div>
                        : <button type="button" className={styles.run} disabled={!files.length || broken >= 0 || !!job || files.length < (first?.min_files || 1)} onClick={run}>Run the workflow</button>}
                    <div className={styles.savedList}>
                        <span className={styles.label}>Saved workflows</span>
                        {saved === null ? <p className={styles.quiet}>Loading…</p> : saved.length ? saved.map((row) => (
                            <div key={row.id} data-on={row.id === id || undefined}>
                                <button type="button" onClick={() => open(row)}>{row.name}<small>{row.steps.map((s) => tools[s.tool]?.title || s.tool).join(", ")}</small></button>
                                <button type="button" aria-label={`Delete ${row.name}`} onClick={async () => {
                                    if (!(await confirmAction({ title: `Delete “${row.name}”?`, body: "It is removed for everyone at the school." }))) return;
                                    try { await deleteWorkflow(row.id); setSaved(await getWorkflows()); if (row.id === id) fresh(); } catch (error) { setProblem(await reason(error)); }
                                }}><TrashIcon /></button>
                            </div>
                        )) : <p className={styles.quiet}>None yet.</p>}
                        {(id || steps.length > 0) && <button type="button" className={styles.secondary} onClick={fresh}>Start a new one</button>}
                    </div>
                </aside>
            </div>
        </div>
    );

    function addFiles(list) {
        const { good, problem: bad } = accepted(spec, list, files, catalog.max_mb);
        setProblem(bad);
        setFiles([...files, ...good]);
    }
}
