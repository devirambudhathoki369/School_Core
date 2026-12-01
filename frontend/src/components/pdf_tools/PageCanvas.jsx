import { useEffect, useRef, useState } from "react";
import styles from "./pdfTools.module.css";

/** One page of a PDF, drawn when it comes into view. Children are laid over it. */
export default function PageCanvas({ doc, index, page, width, turn = 0, children, className = "", ...rest }) {
    const box = useRef(null);
    const canvas = useRef(null);
    const [seen, setSeen] = useState(false);
    const side = turn % 180 !== 0;
    const ratio = page ? (side ? page.w / page.h : page.h / page.w) : 1.414;

    useEffect(() => {
        const el = box.current;
        if (!el) return undefined;
        const watch = new IntersectionObserver(([entry]) => { if (entry.isIntersecting) setSeen(true); }, { rootMargin: "600px" });
        watch.observe(el);
        return () => watch.disconnect();
    }, []);

    useEffect(() => {
        if (!seen || !doc || !width) return undefined;
        let task = null, gone = false;
        (async () => {
            try {
                const view = await doc.getPage(index + 1);
                if (gone || !canvas.current) return;
                const base = view.getViewport({ scale: 1, rotation: (view.rotate + turn) % 360 });
                const sharp = Math.min(window.devicePixelRatio || 1, 2);
                const viewport = view.getViewport({ scale: (width * sharp) / base.width, rotation: (view.rotate + turn) % 360 });
                const el = canvas.current;
                el.width = Math.round(viewport.width);
                el.height = Math.round(viewport.height);
                task = view.render({ canvasContext: el.getContext("2d"), viewport });
                await task.promise;
            } catch { /* cancelled, or a page that cannot be drawn stays white */ }
        })();
        return () => { gone = true; task?.cancel?.(); };
    }, [seen, doc, index, width, turn]);

    return (
        <div ref={box} className={`${styles.page} ${className}`} style={{ width, height: Math.round(width * ratio) }} {...rest}>
            <canvas ref={canvas} aria-hidden="true" />
            {children}
        </div>
    );
}
