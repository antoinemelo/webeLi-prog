// npm ci && node build.mjs (dans tools/editor). Le site utilise le bundle local.
import { build } from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
const root = path.dirname(fileURLToPath(import.meta.url));
const output = path.resolve(root, "../../assets/js/dist/codemirror");
const result = await build({
  absWorkingDir:root, entryPoints:["library.mjs"], bundle:true, minify:true, format:"iife",
  globalName:"TecCM", target:"es2020", supported:{"template-literal":false}, metafile:true, outfile:path.join(output,"editor.js")
});
await build({absWorkingDir:root,entryPoints:["html-lint.mjs"],bundle:true,minify:true,
  format:"iife",target:"es2020",outfile:path.join(output,"html-lint.js")});
const packages = new Set();
for (const file of Object.keys(result.metafile.inputs)) {
  if (!file.includes("node_modules/")) continue;
  let dir = path.dirname(path.resolve(root,file));
  while (!fs.existsSync(path.join(dir,"package.json"))) dir=path.dirname(dir);
  if (!fs.existsSync(path.join(dir,"LICENSE"))) dir=path.dirname(dir);
  packages.add(dir);
}
const licenses = [...packages].sort().map(dir=>{
  const pkg=JSON.parse(fs.readFileSync(path.join(dir,"package.json")));
  return pkg.name+" "+pkg.version+"\n"+fs.readFileSync(path.join(dir,"LICENSE"),"utf8");
});
fs.writeFileSync(path.join(output,"LICENSE"),licenses.join("\n"));
