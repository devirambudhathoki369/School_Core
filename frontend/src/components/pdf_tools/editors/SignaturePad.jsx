import { useEffect, useRef, useState } from "react";
import styles from "../pdfTools.module.css";

const WIDE = 900, HIGH = 300;
const HANDS = ["'Segoe Script', 'Brush Script MT', 'Snell Roundhand', cursive", "Georgia, 'Times New Roman', serif", "'Bradley Hand', 'Comic Sans MS', cursive"];

/** Draw, type or choose a signature. `onReady(file | null, ratio)`: a PNG with nothing behind the ink. */
export default function SignaturePad({ name = "", onReady }) {
    const [way, setWay] = useState("draw");
    const [colour, setColour] = useState("#12235f");
    const [typed, setTyped] = useState(name);
    const [hand, setHand] = useState(0);
    const [problem, setProblem] = useState("");
    const canvas = useRef(null);
    const strokes = useRef([]);

    useEffect(() => { strokes.current = []; paint(); onReady(null); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [way]);
    useEffect(() => { if (way !== "upload") { paint(); finish(); } /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [colour, typed, hand]);

    function paint() {
        const ink = canvas.current?.getContext("2d");
        if (!ink) return;
        ink.clearRect(0, 0, WIDE, HIGH);
        ink.strokeStyle = ink.fillStyle = colour;
        ink.lineCap = ink.lineJoin = "round";
        ink.lineWidth = 5;
        if (way === "type") {
            let size = 130;
            const set = () => { ink.font = `italic ${size}px ${HANDS[hand]}`; };
            set();
            while (size > 24 && ink.measureText(typed).width > WIDE - 80) { size -= 4; set(); }
            ink.textBaseline = "middle";
            ink.textAlign = "center";
            ink.fillText(typed, WIDE / 2, HIGH / 2);
            return;
        }
        for (const points of strokes.current) {
            ink.beginPath();
            ink.moveTo(points[0][0], points[0][1]);
            for (let i = 1; i < points.length - 1; i++) ink.quadraticCurveTo(points[i][0], points[i][1], (points[i][0] + points[i + 1][0]) / 2, (points[i][1] + points[i + 1][1]) / 2);
            const last = points[points.length - 1];
            ink.lineTo(last[0] + 0.01, last[1]);
            ink.stroke();
        }
    }
    /** Hand on the ink alone, with the empty space around it cut away. */
    function finish(source = canvas.current) {
        if (!source) return;
        const { width, height } = source;
        const pixels = source.getContext("2d").getImageData(0, 0, width, height).data;
        let x0 = width, y0 = height, x1 = -1, y1 = -1;
        for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
            if (pixels[(y * width + x) * 4 + 3] > 8) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
        }
        if (x1 - x0 < 8 || y1 - y0 < 3) return void onReady(null);
        const cut = document.createElement("canvas");
        cut.width = x1 - x0 + 13;
        cut.height = y1 - y0 + 13;
        cut.getContext("2d").drawImage(source, x0 - 6, y0 - 6, cut.width, cut.height, 0, 0, cut.width, cut.height);
        cut.toBlob((blob) => onReady(new File([blob], "signature.png", { type: "image/png" }), cut.height / cut.width), "image/png");
    }
    const at = (e) => { const r = e.currentTarget.getBoundingClientRect(); return [((e.clientX - r.left) * WIDE) / r.width, ((e.clientY - r.top) * HIGH) / r.height]; };
    function upload(file) {
        setProblem("");
        if (!file) return;
        const url = URL.createObjectURL(file);
        const image = new Image();
        image.onerror = () => { setProblem("That picture could not be opened."); URL.revokeObjectURL(url); };
        image.onload = () => {
            const scale = Math.min(1, 1200 / Math.max(image.width, image.height));
            const sheet = document.createElement("canvas");
            sheet.width = Math.max(1, Math.round(image.width * scale));
            sheet.height = Math.max(1, Math.round(image.height * scale));
            const ink = sheet.getContext("2d");
            ink.drawImage(image, 0, 0, sheet.width, sheet.height);
            URL.revokeObjectURL(url);
            // paper is taken away: what is light becomes clear
            const data = ink.getImageData(0, 0, sheet.width, sheet.height);
            for (let i = 0; i < data.data.length; i += 4) {
                const light = (data.data[i] * 3 + data.data[i + 1] * 6 + data.data[i + 2]) / 10;
                data.data[i + 3] = Math.min(data.data[i + 3], Math.round(Math.max(0, Math.min(1, (225 - light) / 70)) * 255));
            }
            ink.putImageData(data, 0, 0);
            finish(sheet);
            const show = canvas.current.getContext("2d");
            const fit = Math.min(WIDE / sheet.width, HIGH / sheet.height);
            show.clearRect(0, 0, WIDE, HIGH);
            show.drawImage(sheet, (WIDE - sheet.width * fit) / 2, (HIGH - sheet.height * fit) / 2, sheet.width * fit, sheet.height * fit);
        };
        image.src = url;
    }

    return (
        <div className={styles.pad}>
            <div className={styles.bar} role="tablist">
                {[["draw", "Draw"], ["type", "Type"], ["upload", "Picture"]].map(([code, label]) => <button key={code} type="button" role="tab" aria-selected={way === code} data-on={way === code || undefined} onClick={() => setWay(code)}>{label}</button>)}
                {way !== "upload" && ["#12235f", "#111827", "#1F44C2"].map((c) => <button key={c} type="button" className={styles.swatch} aria-label={`Ink ${c}`} aria-pressed={colour === c} data-on={colour === c || undefined} onClick={() => setColour(c)}><i style={{ background: c }} /></button>)}
                {way === "draw" && <button type="button" onClick={() => { strokes.current = []; paint(); onReady(null); }}>Clear</button>}
            </div>
            {way === "type" && (
                <div className={styles.bar}>
                    <input type="text" value={typed} maxLength={60} placeholder="Your name" aria-label="Your name" onChange={(e) => setTyped(e.target.value)} />
                    {HANDS.map((h, n) => <button key={h} type="button" aria-label={`Handwriting ${n + 1}`} data-on={hand === n || undefined} style={{ fontFamily: h, fontStyle: "italic" }} onClick={() => setHand(n)}>Aa</button>)}
                </div>
            )}
            {way === "upload" && <input type="file" accept="image/png,image/jpeg,image/webp" aria-label="A picture of your signature" onChange={(e) => upload(e.target.files[0])} />}
            <canvas ref={canvas} width={WIDE} height={HIGH} className={styles.padCanvas} data-way={way} aria-label={way === "draw" ? "Draw your signature here" : "Your signature"}
                onPointerDown={(e) => { if (way !== "draw") return; e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); strokes.current.push([at(e)]); paint(); }}
                onPointerMove={(e) => { if (way !== "draw" || !e.buttons || !strokes.current.length) return; strokes.current[strokes.current.length - 1].push(at(e)); paint(); }}
                onPointerUp={() => { if (way === "draw") finish(); }} />
            {problem && <p role="alert" className={styles.problem}>{problem}</p>}
        </div>
    );
}
