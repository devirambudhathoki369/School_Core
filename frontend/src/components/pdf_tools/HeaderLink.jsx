import Link from "next/link";
import { DocumentDuplicateIcon } from "@heroicons/react/24/outline";
import { useAppContext } from "@/contexts/AppContext";
import styles from "./HeaderLink.module.css";

export const PDF_TOOLS_VIEW = "pdf-tools";

/** The header's way to the PDF tools, for a school that has them and whoever may use them. */
export default function PdfToolsHeaderLink() {
    const { menu: { menus }, user: { user } } = useAppContext();
    if (!["admin", "staff"].includes(user?.role) || !menus?.views?.[PDF_TOOLS_VIEW]) return null;
    return (
        <Link href="/pdf-tools" prefetch={false} title="PDF tools" aria-label="PDF tools" className={styles.link}>
            <DocumentDuplicateIcon className="h-5 w-5 shrink-0" /><span className="hidden 2xl:inline whitespace-nowrap">PDF tools</span>
        </Link>
    );
}
