// The PDF viewer (pdf.js) is served as files of our own, not bundled: its
// worker has to be a file, and bundling its modules breaks them in development.
// Run before `dev` and `build`; public/pdfjs is never committed.
const fs = require("node:fs");
const path = require("node:path");

const from = path.dirname(require.resolve("pdfjs-dist/package.json"));
const to = path.join(__dirname, "..", "public", "pdfjs");
const version = require("pdfjs-dist/package.json").version;
const stamp = path.join(to, "version.txt");
if (!fs.existsSync(stamp) || fs.readFileSync(stamp, "utf8") !== version) {
    fs.rmSync(to, { recursive: true, force: true });
    fs.mkdirSync(to, { recursive: true });
    for (const file of ["pdf.min.mjs", "pdf.worker.min.mjs"]) fs.copyFileSync(path.join(from, "build", file), path.join(to, file));
    // what files that do not carry their own fonts are drawn with
    for (const folder of ["cmaps", "standard_fonts"]) fs.cpSync(path.join(from, folder), path.join(to, folder), { recursive: true });
    fs.writeFileSync(stamp, version);
}
