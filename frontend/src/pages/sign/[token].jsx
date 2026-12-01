import dynamic from "next/dynamic";

const SignDocument = dynamic(() => import("@/components/pdf_tools/SignDocument"), { ssr: false });

/** What a signer's link opens. Nobody signs in here: the link is the key. */
export default function SignPage({ token }) {
    return <SignDocument token={token} />;
}

export async function getServerSideProps({ params, res }) {
    res.setHeader("Referrer-Policy", "no-referrer");
    res.setHeader("Cache-Control", "no-store");
    return { props: { token: params.token } };
}
