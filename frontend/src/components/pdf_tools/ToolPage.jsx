import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeftIcon } from "@heroicons/react/24/outline";
import { deleteJob, reason, runJob, sendSignRequest } from "@/services/functions/pdfTools";
import Options, { defaultsOf, isAsked } from "./Options";
import { accepted, Drop, FileList } from "./Files";
import Result from "./Result";
import { takeOver } from "./pdf";
import { iconOf } from "./icons";
import PagePicker from "./editors/PagePicker";
import Organizer from "./editors/Organizer";
import { CropArea, RedactAreas } from "./editors/Areas";
import Editor from "./editors/Editor";
import { SignOthers, SignSelf } from "./editors/Sign";
import { FormCreate, FormFill, useForm } from "./editors/Forms";
import Compare from "./editors/Compare";
import Scan from "./editors/Scan";
import StampPreview from "./editors/StampPreview";
import SignRequests, { SentLinks } from "./SignRequests";
import styles from "./pdfTools.module.css";

/** One tool: choose files, set it up, run it, take the result. */
export default function ToolPage({ spec, catalog }) {
    const [files, setFiles] = useState([]);
    const [options, setOptions] = useState(() => defaultsOf(spec));
    const [problem, setProblem] = useState("");
    const [progress, setProgress] = useState(null);
    const [job, setJob] = useState(null);
    const [pictures, setPictures] = useState([]);
    const [tab, setTab] = useState("self");
    const [request, setRequest] = useState(null);
    const [sent, setSent] = useState(null);
    const running = useRef({ job: "", cancelled: false });
    const Icon = iconOf(spec.code);

    useEffect(() => {
        const handed = takeOver();
        if (handed.length) add(handed);
        return () => { running.current.cancelled = true; };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    function add(list) {
        setFiles((now) => {
            // a tool for one file takes the new one in its place
            const { good, problem: said } = accepted(spec, list, spec.max_files === 1 ? [] : now, catalog.max_mb);
            setProblem(said);
            return spec.max_files === 1 && good.length ? good : [...now, ...good];
        });
    }
    // waits for a file: every other tool passes none
    const form = useForm(spec.editor === "forms" && files.length ? files[0].file : null);
    useEffect(() => {
        if (spec.editor !== "forms" || form.loading || !form.fields.length) return;
        setOptions((now) => ({ ...now, values: Object.fromEntries(form.fields.filter((f) => f.value !== "" && f.value !== "Off").map((f) => [f.name, f.value])) }));
    }, [form.loading]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { if (spec.editor === "forms" && !form.loading && files.length) setTab(form.fields.length ? "fill" : "create"); }, [form.loading, files]); // eslint-disable-line react-hooks/exhaustive-deps

    async function run() {
        setProblem("");
        if (spec.editor === "sign" && tab === "others") return ask();
        let tool = spec.code, sending = { ...options };
        if (spec.editor === "forms" && tab === "create") { tool = "form_create"; sending = { fields: options.fields }; }
        if (tool === "form_fill") sending = { values: options.values || {}, flatten: options.flatten };
        setProgress({ status: "sending", part: 0 });
        running.current = { job: "", cancelled: false };
        const mine = running.current;
        try {
            const done = await runJob(tool, files.map((f) => f.file), sending, pictures, {
                onProgress: (state) => { if (!mine.cancelled) setProgress(state); },
                onStart: (id) => { mine.job = id; },
                isCancelled: () => mine.cancelled,
            });
            if (done && !mine.cancelled) setJob(done);
        } catch (error) {
            if (!mine.cancelled) setProblem(error.message);
        } finally {
            if (!mine.cancelled) setProgress(null);
        }
    }
    async function ask() {
        setProgress({ status: "sending", part: 1 });
        try {
            setSent(await sendSignRequest({ file: files[0].file, ...request }));
        } catch (error) {
            setProblem(await reason(error));
        } finally {
            setProgress(null);
        }
    }
    function stop() {
        running.current.cancelled = true;
        if (running.current.job) deleteJob(running.current.job).catch(() => {});
        setProgress(null);
    }
    function again() {
        setFiles([]);
        setOptions(defaultsOf(spec));
        setJob(null);
        setSent(null);
        setPictures([]);
        setProblem("");
    }

    const lacking = spec.missing || [];
    const enough = spec.code === "html_to_pdf" ? files.length > 0 || String(options.url || "").trim() : files.length >= Math.max(1, spec.min_files);
    const ready = enough && whatIsMissing(spec, options, { pictures, tab, request, form }) === "";
    const hint = enough ? whatIsMissing(spec, options, { pictures, tab, request, form }) : spec.min_files > 1 && files.length === 1 ? "Add one more file." : "";
    const main = spec.editor && !["compare", "summary", "watermark", "web", "scan"].includes(spec.editor);

    return (
        <div className={styles.tool}>
            <header className={styles.toolHead}>
                <Link href="/pdf-tools" className={styles.back}><ArrowLeftIcon aria-hidden="true" />All tools</Link>
                <h1><Icon aria-hidden="true" />{spec.title}</h1>
                <p>{spec.about}</p>
            </header>

            {lacking.length > 0 && <p role="alert" className={styles.problem}>This server does not have {lacking.join(" and ")} yet, so {spec.title} cannot run. Tell whoever runs the server.</p>}

            {sent ? <SentLinks sent={sent} onAgain={again} /> : job ? (
                <Result job={job} spec={spec} catalog={catalog} onAgain={again}>
                    {spec.editor === "compare" && job.data?.changes && <Compare files={files.map((f) => f.file)} data={job.data} />}
                    {spec.editor === "summary" && job.data?.summary && <Summary made={job.data.summary} />}
                </Result>
            ) : (
                <>
                    {spec.editor === "sign" && (
                        <div className={styles.tabs} role="tablist">
                            {[["self", "Sign it yourself"], ["others", "Ask others to sign"], ["sent", "Sent for signing"]].map(([code, label]) => <button key={code} type="button" role="tab" aria-selected={tab === code} data-on={tab === code || undefined} onClick={() => setTab(code)}>{label}</button>)}
                        </div>
                    )}
                    {spec.editor === "forms" && files.length > 0 && !form.loading && (
                        <div className={styles.tabs} role="tablist">
                            {[["fill", "Fill the form"], ["create", "Make fields"]].map(([code, label]) => <button key={code} type="button" role="tab" aria-selected={tab === code} data-on={tab === code || undefined} disabled={code === "fill" && !form.fields.length} onClick={() => setTab(code)}>{label}</button>)}
                        </div>
                    )}
                    {spec.editor === "sign" && tab === "sent" ? <SignRequests /> : (
                        <div className={styles.work} data-wide={main || undefined}>
                            <div className={styles.main} inert={progress ? "" : undefined}>
                                {spec.editor === "scan" && <Scan onPhotos={add} />}
                                {spec.editor === "web" && files.length === 0 && (
                                    <label className={styles.address}>
                                        <span className={styles.label}>Address of the web page</span>
                                        <input type="url" inputMode="url" placeholder="https://" maxLength={2000} value={options.url || ""} onChange={(e) => setOptions({ ...options, url: e.target.value })} />
                                    </label>
                                )}
                                {!files.length && !(spec.editor === "web" && String(options.url || "").trim()) && <Drop spec={spec} onFiles={add} maxMb={catalog.max_mb}
                                    note={spec.editor === "compare" ? "Choose the older version first, then the newer one." : undefined} />}
                                {files.length > 0 && (!main || spec.editor === "organize") && <FileList spec={spec} files={files} setFiles={setFiles} onFiles={add} ordered={spec.max_files > 1 && spec.editor !== "organize"} />}
                                {files.length > 0 && <EditorFor key={files[0].id} pictures={pictures} spec={spec} files={files} options={options} setOptions={setOptions} setPictures={setPictures} tab={tab} form={form} setRequest={setRequest} />}
                            </div>
                            <aside className={styles.side}>
                                {main && files.length > 0 && spec.max_files === 1 && <p className={styles.current} title={files[0].file.name}>{files[0].file.name}<button type="button" onClick={again}>Change file</button></p>}
                                {spec.editor === "compare" && files.length === 2 && <p className={styles.quiet}>{files[0].file.name} is the older one.</p>}
                                <Options spec={spec} values={options} onChange={setOptions} disabled={!!progress}
                                    skip={[...(spec.editor === "web" ? ["url"] : []), ...(spec.editor === "forms" && tab === "create" ? ["flatten"] : []), ...(spec.editor === "sign" ? ["elements"] : [])]} />
                                {spec.code === "watermark" && options.kind === "image" && (
                                    <label className={styles.field}><span className={styles.label}>Picture</span><input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => setPictures([...e.target.files].slice(0, 1))} /></label>
                                )}
                                {spec.sends && (spec.sends === "always" || catalog.ai) && <p className={styles.sends}>The text of the document is sent to Claude, an AI service run by Anthropic, to do this. Do not use it for papers that must not leave the school.</p>}
                                {spec.sends === "optional" && !catalog.ai && <p className={styles.sends}>This server is not connected to Claude, so the summary is made here out of the document’s own sentences. Nothing leaves the server.</p>}
                                {problem && <p role="alert" className={styles.problem}>{problem}</p>}
                                {progress ? <Progress progress={progress} onStop={stop} /> : (
                                    <>
                                        {hint && <p className={styles.quiet}>{hint}</p>}
                                        <button type="button" className={styles.run} disabled={!ready || lacking.length > 0} onClick={run}>{spec.editor === "sign" && tab === "others" ? "Send for signing" : spec.editor === "forms" && tab === "create" ? "Make the form" : spec.action}</button>
                                    </>
                                )}
                            </aside>
                        </div>
                    )}
                </>
            )}
        </div>
    );
}

function whatIsMissing(spec, options, { pictures, tab, request, form }) {
    for (const option of spec.options) {
        if (option.need && isAsked(option, options) && !options[option.name]) return `${option.label} is needed.`;
        if (option.same && options[option.name] !== options[option.same]) return "The two passwords are not the same.";
        if (option.type === "number" && isAsked(option, options) && (options[option.name] === "" || options[option.name] < option.min || options[option.name] > option.max)) return `${option.label} must be from ${option.min} to ${option.max}.`;
    }
    if (spec.code === "split" && ["ranges", "extract"].includes(options.mode) && !String(options.pages || "").trim()) return options.mode === "extract" ? "Click the pages to take out." : "Write the page ranges.";
    if (spec.code === "crop" && options.mode === "area" && !options.area) return "Draw the area to keep.";
    if (spec.code === "organize" && !(options.pages || []).length) return "Keep at least one page.";
    if (spec.code === "redact" && !(options.areas || []).length && !String(options.words || "").trim() && !(options.find || []).length) return "Draw a box, or say which words to remove.";
    if (spec.code === "edit" && !(options.elements || []).length) return "Add something to a page.";
    if (spec.code === "watermark") return options.kind === "image" ? (pictures.length ? "" : "Choose the picture.") : String(options.text || "").trim() ? "" : "Write the words to stamp.";
    if (spec.code === "sign") {
        if (tab === "others") {
            const people = request?.signers || [];
            if (!people.length || people.some((p) => p.name.length < 2)) return "Write each person’s name.";
            const without = people.find((p) => !p.fields.some((f) => f.kind === "signature"));
            return without ? `Place a signature box for ${without.name}.` : "";
        }
        return (options.elements || []).some((e) => e.type === "image") && pictures.length ? "" : "Make your signature and place it on a page.";
    }
    if (spec.code === "form_fill") {
        if (form.loading) return "Reading the form…";
        if (tab === "create") return (options.fields || []).length ? "" : "Place a field on a page.";
        const empty = form.fields.find((f) => f.required && !(options.values || {})[f.name]);
        return empty ? `${empty.label} must be filled.` : "";
    }
    return "";
}

function EditorFor({ spec, files, options, setOptions, pictures, setPictures, tab, form, setRequest }) {
    const file = files[0].file;
    if (spec.code === "watermark" || spec.code === "page_numbers") {
        const nothing = spec.code === "watermark" && (options.kind === "image" ? !pictures.length : !String(options.text || "").trim());
        return nothing ? null : <StampPreview kind={spec.code} file={file} options={options} picture={options.kind === "image" ? pictures[0] : null} />;
    }
    if (spec.editor === "pick") return <PagePicker file={file} options={options} setOptions={setOptions} />;
    if (spec.editor === "organize") return <Organizer files={files} onPlan={(pages) => setOptions((now) => ({ ...now, pages }))} />;
    if (spec.editor === "crop") return options.mode === "area" ? <CropArea file={file} options={options} setOptions={setOptions} /> : null;
    if (spec.editor === "redact") return <RedactAreas file={file} options={options} setOptions={setOptions} />;
    if (spec.editor === "edit") return <Editor file={file} onChange={(elements, pictures) => { setOptions((now) => ({ ...now, elements })); setPictures(pictures); }} />;
    if (spec.editor === "sign") {
        return tab === "others" ? <SignOthers file={file} onChange={setRequest} />
            : <SignSelf file={file} onChange={(elements, pictures) => { setOptions((now) => ({ ...now, elements })); setPictures(pictures); }} />;
    }
    if (spec.editor === "forms") {
        if (form.loading) return <p className={styles.quiet} role="status">Reading the form…</p>;
        return tab === "create" ? <FormCreate file={file} form={form} onChange={(fields) => setOptions((now) => ({ ...now, fields }))} />
            : <FormFill file={file} form={form} values={options.values || {}} setValues={(values) => setOptions((now) => ({ ...now, values }))} />;
    }
    return null;
}

function Progress({ progress, onStop }) {
    const known = progress.status === "sending" ? progress.part : progress.status === "working" && progress.total > 1 ? progress.done / progress.total : null;
    const text = progress.status === "sending" ? "Sending the file" : progress.status === "queued" ? "Waiting for its turn" : progress.text || "Working";
    return (
        <div className={styles.progress} role="status" aria-live="polite">
            <span>{text}…</span>
            <progress value={known ?? undefined} max={1} />
            <button type="button" onClick={onStop}>Stop</button>
        </div>
    );
}

function Summary({ made }) {
    return (
        <article className={styles.summary}>
            <h3>{made.title}</h3>
            {made.overview.split("\n").filter(Boolean).map((p, n) => <p key={n}>{p}</p>)}
            {made.points.length > 0 && <ul>{made.points.map((p, n) => <li key={n}>{p}</li>)}</ul>}
            {made.dates_and_actions.length > 0 && <><h4>Dates and actions</h4><ul>{made.dates_and_actions.map((p, n) => <li key={n}>{p}</li>)}</ul></>}
        </article>
    );
}

