import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(scriptDir, "..");
const ssrDir = path.join(frontendDir, "dist-ssr");
const uiDir = path.resolve(frontendDir, "../src/idat_sync/ui");
const prerenderDir = path.join(uiDir, "prerender");
const indexPath = path.join(uiDir, "index.html");

const ssrEntryUrl = pathToFileURL(path.join(ssrDir, "entry-server.js")).href;
const { generateHydrationScript, renderStartupView } = await import(ssrEntryUrl);

const indexHtml = fs.readFileSync(indexPath, "utf8");
const hydrationScript = generateHydrationScript();
if (!indexHtml.includes("<!--HYDRATION_SCRIPT-->")) {
  throw new Error("Missing <!--HYDRATION_SCRIPT--> placeholder in built index.html");
}
fs.writeFileSync(
  indexPath,
  indexHtml.replace("<!--HYDRATION_SCRIPT-->", hydrationScript),
  "utf8",
);

const VIEWS = {
  login: {
    view: "login",
    mfa_open: false,
    is_login: false,
    error: "",
    username: "",
  },
  onboarding: {
    view: "sync",
    folder_path: "",
    courses_loaded: false,
    is_syncing: false,
    error: "",
  },
  workspace: {
    view: "sync",
    folder_path: "__IDAT_FOLDER_PATH__",
    courses: [],
    courses_loaded: false,
    is_syncing: false,
    can_sync: true,
    can_download: true,
    status: "Loading courses...",
    status_msg: { code: "loading_courses" },
    error: "",
  },
};

fs.mkdirSync(prerenderDir, { recursive: true });
for (const [name, state] of Object.entries(VIEWS)) {
  for (const locale of ["en", "es"]) {
    const html = renderStartupView(state, locale);
    if (!html || !html.trim()) {
      throw new Error(`Empty prerender output for ${name}-${locale}`);
    }
    fs.writeFileSync(
      path.join(prerenderDir, `${name}-${locale}.html`),
      html,
      "utf8",
    );
  }
}

fs.rmSync(ssrDir, { recursive: true, force: true });
