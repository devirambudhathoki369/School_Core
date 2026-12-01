import dynamic from "next/dynamic";

const PhoneScan = dynamic(() => import("@/components/pdf_tools/PhoneScan"), { ssr: false });

/** What a phone opens to send photos to the computer. Nobody signs in here: the link is the key. */
export default function ScanPage({ token }) {
    return <PhoneScan token={token} />;
}

export async function getServerSideProps({ params, res }) {
    res.setHeader("Referrer-Policy", "no-referrer");
    res.setHeader("Cache-Control", "no-store");
    return { props: { token: params.token } };
}
