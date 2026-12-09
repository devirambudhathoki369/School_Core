// Who publishes SchoolCore: the one place its owner's details are written.
// The website, the signed-out support page and the privacy policy all read
// from here. Blank until decided; every page shows only what is filled in.
//
// The support details people actually see are the ones the superadmin keeps
// under Help Centre ▸ Support Details. These are only what a page shows before
// those arrive, or if they never do.
export const PUBLISHER = {
    name: "SchoolCore",
    // the legal name, once there is one (the privacy policy names it)
    legalName: "",
    email: "",
    phone: "",
    // e.g. "https://…"
    website: "",
    address: "",
};

/** The website's host, for showing ("schoolcore.example"), or "". */
export function websiteHost(url = PUBLISHER.website) {
    try {
        return url ? new URL(url).host : "";
    } catch {
        return "";
    }
}
