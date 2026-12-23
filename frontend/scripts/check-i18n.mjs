// Lists visible English strings that have no Khmer entry in src/lib/locales/km.json. Exit code 1 if any.
//   node scripts/check-i18n.mjs
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

const root = path.resolve(import.meta.dirname, "..", "src");
const km = JSON.parse(fs.readFileSync(path.join(root, "lib/locales/km.json"), "utf8"));
const has = (s) => s in km || s.trim() in km || s.trim().toUpperCase().replace(/\s+/g, "_") in km;
const PROPS = new Set(["title", "subtitle", "description", "label", "placeholder", "submitLabel", "note", "hint", "done", "group", "text", "role"]);
const CALLS = new Set(["tr", "ts", "opts", "options", "status", "add", "check"]);
const NAMES = new Set(["Android", "iPhone", "iPad", "Windows", "Mac OS", "Linux"]); // product names stay as they are
const missing = new Map();

function literals(node, out = []) {
  if (!node) return out;
  if (ts.isStringLiteralLike(node)) out.push(node.text);
  else if (ts.isConditionalExpression(node)) { literals(node.whenTrue, out); literals(node.whenFalse, out); }
  else if (ts.isParenthesizedExpression(node) || ts.isJsxExpression(node)) literals(node.expression, out);
  else if (ts.isBinaryExpression(node) && ["??", "||"].includes(node.operatorToken.getText())) { literals(node.left, out); literals(node.right, out); }
  return out;
}

for (const file of fs.readdirSync(root, { recursive: true }).filter((f) => f.endsWith(".tsx") && !f.endsWith("layout.tsx") || f.endsWith("nav.ts"))) {
  const src = ts.createSourceFile(file, fs.readFileSync(path.join(root, file), "utf8"), ts.ScriptTarget.Latest, true, file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const note = (s) => {
    if (/[ក-៿]/.test(s) || !/[A-Za-z]{2}/.test(s) || /^[a-z_-]+$/.test(s) || /[/{}]{1}\w*$/.test(s) || NAMES.has(s) || has(s)) return;
    missing.set(s, file);
  };
  (function visit(n) {
    if (ts.isCallExpression(n) && CALLS.has(n.expression.getText().split(".").pop())) n.arguments.forEach((a) => literals(a).forEach(note));
    if (ts.isJsxAttribute(n) && PROPS.has(n.name.getText()) && n.initializer) literals(n.initializer).forEach(note);
    if (ts.isPropertyAssignment(n) && PROPS.has(n.name.getText())) literals(n.initializer).forEach(note);
    if (ts.isArrayLiteralExpression(n) && n.elements.length === 2 && /page|form/.test(file)) literals(n.elements[file.includes("settings") && /^[a-zA-Z_]+$/.test(n.elements[0].text ?? "") && ts.isStringLiteralLike(n.elements[1]) ? 1 : 0]).forEach(note);
    if (ts.isJsxElement(n) && ["option", "Badge"].includes(n.openingElement.tagName.getText())) n.children.forEach((c) => (ts.isJsxText(c) ? note(c.text.trim()) : literals(c).forEach(note)));
    ts.forEachChild(n, visit);
  })(src);
}
for (const [s, f] of [...missing].sort((a, b) => a[1].localeCompare(b[1]))) console.log(`${f}\t${s}`);
console.log(`${missing.size} missing`);
process.exit(missing.size ? 1 : 0);
