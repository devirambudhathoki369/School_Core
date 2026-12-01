import dynamic from "next/dynamic";

const PdfToolsApp = dynamic(() => import("@/components/pdf_tools/App"), { ssr: false });

export default function PdfToolsPage({ path }) {
    return <PdfToolsApp path={path} />;
}

export async function getServerSideProps({ params }) {
    const path = params?.tool || [];
    return path.length > 1 ? { notFound: true } : { props: { path } };
}
