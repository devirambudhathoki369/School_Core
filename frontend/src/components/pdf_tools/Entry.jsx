import { useEffect } from "react";
import { useRouter } from "next/router";
import Loader from "@/components/Loader";

/**
 * The portal's own address for the PDF tools (/admin/pdf-tools). They are a
 * section of their own, so this goes there; their code is fetched on the way.
 */
export default function PdfToolsEntry() {
    const router = useRouter();
    useEffect(() => {
        import("./App");
        router.replace("/pdf-tools");
    }, [router]);
    return <Loader variant="cards" label="Opening the PDF tools" />;
}
