// The TypeScript half of scripts/rules_lint.py: blank comments, and string,
// template, regex and JSX text, the way the compiler reads them. It is run by
// that script, never by hand, and nothing here edits a file.
//
//   node web/scripts/lint-blank.mjs < {"FILE": "source text", ...}
//
// Output: {"ok": true, "files": {FILE: {"comments": TEXT, "code": TEXT}}}, or
// {"ok": false, "error": "..."} when typescript itself cannot be loaded.
// "comments" has comments blanked and everything else kept; "code" also
// blanks every string, template, regex and JSX text, leaving identifiers.
// Blanked characters become spaces and newlines stay, so a line number in the
// output is the line number in the source.
//
// A hand-written lexer cannot tell a regex from a division, or JSX text from
// code, without the parser: `</td>` opened a phantom regex and `Don't` in
// JSX text a phantom string, and code after either on the same line went
// unlinted. The parser knows both.

import { readFileSync } from 'node:fs';

let ts;
try {
  ts = (await import('typescript')).default;
} catch (err) {
  process.stdout.write(JSON.stringify({ ok: false, error: `cannot load typescript: ${err.message}` }));
  process.exit(0);
}

const K = ts.SyntaxKind;

function blankRanges(text, ranges) {
  const out = text.split('');
  for (const [start, end] of ranges) {
    for (let k = Math.max(0, start); k < Math.min(end, out.length); k++) {
      if (out[k] !== '\n' && out[k] !== '\r') out[k] = ' ';
    }
  }
  return out.join('');
}

function blank(name, text) {
  const kind = name.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const sf = ts.createSourceFile(name, text, ts.ScriptTarget.Latest, true, kind);
  const comments = [];
  const literals = [];
  const jsxText = [];
  const seen = new Set();
  const collect = (ranges) => {
    for (const range of ranges ?? []) {
      if (!seen.has(range.pos)) {
        seen.add(range.pos);
        comments.push([range.pos, range.end]);
      }
    }
  };

  const isJsDoc = (node) => node.kind >= K.FirstJSDocNode && node.kind <= K.LastJSDocNode;

  const visit = (node) => {
    // A JSDoc node lies inside a comment; a walk into it would start a
    // "comment" at a `//` in `/** @type {T} // x */` and run past the `*/`.
    if (isJsDoc(node)) return;
    // A comment is trivia of a token: *trailing* when it starts on the line
    // the token before it ends (`a; // x`, `f(/* x */ b)`), *leading* of the
    // token after it otherwise. Both are asked for. JSX text is not trivia,
    // and asking for comments inside it would read `// x` as one; the ranges
    // that land in JSX text are dropped below.
    if (node.kind !== K.JsxText) {
      collect(ts.getLeadingCommentRanges(text, node.pos));
      collect(ts.getTrailingCommentRanges(text, node.end));
    } else {
      jsxText.push([node.pos, node.end]);
    }
    const start = node.kind === K.JsxText ? node.pos : node.getStart(sf);
    switch (node.kind) {
      case K.StringLiteral:
      case K.NoSubstitutionTemplateLiteral:
        literals.push([start + 1, node.end - 1]);
        break;
      case K.TemplateHead:
      case K.TemplateMiddle:
        literals.push([start + 1, node.end - 2]);
        break;
      case K.TemplateTail:
        literals.push([start + 1, node.end - 1]);
        break;
      case K.RegularExpressionLiteral:
        literals.push([start + 1, text.lastIndexOf('/', node.end - 1)]);
        break;
      case K.JsxText:
        literals.push([node.pos, node.end]);
        break;
      default:
        break;
    }
    for (const child of node.getChildren(sf)) visit(child);
  };
  visit(sf);
  const inJsxText = ([start]) => jsxText.some(([from, to]) => start >= from && start < to);
  // A range that starts inside another comment is not a comment of its own:
  // the comment around it is, and it ends where that one does.
  const kept = [];
  for (const range of comments.filter((r) => !inJsxText(r)).sort((a, b) => a[0] - b[0])) {
    if (kept.length === 0 || range[0] >= kept[kept.length - 1][1]) kept.push(range);
  }
  const withComments = blankRanges(text, kept);
  return { comments: withComments, code: blankRanges(withComments, literals) };
}

const input = JSON.parse(readFileSync(0, 'utf8'));
const files = {};
for (const [name, text] of Object.entries(input)) {
  try {
    files[name] = blank(name, text);
  } catch (err) {
    files[name] = { error: `could not read: ${err.message}` };
  }
}
process.stdout.write(JSON.stringify({ ok: true, files }));
