// The TypeScript half of scripts/simplify_guard.py: read each file's behavior
// surface with the compiler API and print it as JSON. It is run by that
// script, never by hand, and nothing here edits a file.
//
//   node web/scripts/simplify-surface.mjs FILE ...
//
// Output: {"ok": true, "files": {FILE: {counts, exports, local, byName} | {error}}}
// or {"ok": false, "error": "..."} when typescript itself cannot be loaded.
// The Python side treats anything but a clean surface as "cannot verify".

import { readFileSync } from 'node:fs';

let ts;
try {
  ts = (await import('typescript')).default;
} catch (err) {
  process.stdout.write(JSON.stringify({ ok: false, error: `cannot load typescript: ${err.message}` }));
  process.exit(0);
}

const K = ts.SyntaxKind;

// Operators a legibility edit never changes. Plain `=` and `,` are left out
// (splitting an expression across named parts adds them), and prefix `!` is
// left out so `if (!(<original condition>)) return` passes as an early return.
const EXCLUDED_BINARY = new Set([K.EqualsToken, K.CommaToken]);

// Declarations whose name binds something in the file's own scope: renaming
// one is a legibility edit, so references to it drop out of the surface.
// Imports are not among them: an imported name is reached outside the file,
// so a call that swaps one import for another must show.
const BINDING_PARENTS = new Set([
  K.VariableDeclaration, K.FunctionDeclaration, K.FunctionExpression, K.ClassDeclaration,
  K.ClassExpression, K.Parameter, K.BindingElement, K.InterfaceDeclaration,
  K.TypeAliasDeclaration, K.EnumDeclaration, K.TypeParameter, K.ModuleDeclaration,
]);

const MEMBER_PARENTS = new Set([
  K.MethodDeclaration, K.PropertyDeclaration, K.GetAccessor, K.SetAccessor,
  K.PropertySignature, K.MethodSignature, K.EnumMember,
]);

const isPrivateName = (name) => name.startsWith('_') || name.startsWith('#');
const squash = (text) => text.replace(/\s+/g, ' ').trim();

function jsxText(raw) {
  // JSX collapses whitespace the way React renders it: each line trimmed,
  // blank lines dropped, the rest joined with one space.
  return raw.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).join(' ');
}

function hasModifier(node, kind) {
  return (ts.canHaveModifiers(node) ? ts.getModifiers(node) ?? [] : []).some((m) => m.kind === kind);
}

function inTypePosition(node) {
  for (let p = node.parent; p; p = p.parent) {
    if (ts.isTypeNode(p) && !ts.isExpressionWithTypeArguments(p)) return true;
    if (ts.isInterfaceDeclaration(p) || ts.isTypeAliasDeclaration(p)) return true;
    if (ts.isHeritageClause(p) && p.token === K.ImplementsKeyword) return true;
  }
  return false;
}

function paramSignature(param, sf) {
  const rest = param.dotDotDotToken ? '...' : '';
  const optional = param.questionToken ? '?' : '';
  const type = param.type ? `: ${squash(param.type.getText(sf))}` : '';
  const init = param.initializer ? ` = ${squash(param.initializer.getText(sf))}` : '';
  return `${rest}${optional}${type}${init}`;
}

function functionSignature(fn, sf) {
  const params = fn.parameters.map((p) => paramSignature(p, sf)).join(', ');
  const ret = fn.type ? `: ${squash(fn.type.getText(sf))}` : '';
  const kind = hasModifier(fn, K.AsyncKeyword) ? 'async ' : '';
  return `${kind}(${params})${ret}`;
}

function exportsOf(sf) {
  const out = {};
  for (const stmt of sf.statements) {
    const exported = hasModifier(stmt, K.ExportKeyword);
    const isDefault = hasModifier(stmt, K.DefaultKeyword);
    if (ts.isExportDeclaration(stmt) || ts.isExportAssignment(stmt)) {
      out[`export ${squash(stmt.getText(sf))}`] = 'present';
      continue;
    }
    if (!exported) continue;
    const prefix = isDefault ? 'default ' : '';
    if (ts.isFunctionDeclaration(stmt)) {
      out[`${prefix}${stmt.name?.text ?? '(anonymous)'}`] = `function${functionSignature(stmt, sf)}`;
    } else if (ts.isVariableStatement(stmt)) {
      for (const decl of stmt.declarationList.declarations) {
        const name = squash(decl.name.getText(sf));
        const init = decl.initializer;
        const type = decl.type ? `: ${squash(decl.type.getText(sf))}` : '';
        if (init && (ts.isArrowFunction(init) || ts.isFunctionExpression(init))) {
          out[name] = `const${type} = function${functionSignature(init, sf)}`;
        } else {
          out[name] = `const${type}`;
        }
      }
    } else if (ts.isClassDeclaration(stmt)) {
      const name = `${prefix}${stmt.name?.text ?? '(anonymous)'}`;
      out[name] = `class ${squash((stmt.heritageClauses ?? []).map((h) => h.getText(sf)).join(' '))}`;
      for (const member of stmt.members) {
        if (!member.name || hasModifier(member, K.PrivateKeyword)) continue;
        const memberName = member.name.getText(sf);
        if (isPrivateName(memberName)) continue;
        const sig = ts.isMethodDeclaration(member) || ts.isConstructorDeclaration(member)
          ? `method${functionSignature(member, sf)}`
          : `member${member.type ? `: ${squash(member.type.getText(sf))}` : ''}`;
        out[`${name}.${memberName}`] = sig;
      }
    } else if (ts.isInterfaceDeclaration(stmt) || ts.isTypeAliasDeclaration(stmt) || ts.isEnumDeclaration(stmt)) {
      // A type is API: its whole text, whitespace-normalised, is the signature.
      out[`${prefix}${stmt.name.text}`] = squash(stmt.getText(sf).replace(/\/\/[^\n]*|\/\*[\s\S]*?\*\//g, ''));
    }
  }
  return out;
}

function surfaceOf(path) {
  const text = readFileSync(path, 'utf8');
  const kind = path.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const check = ts.transpileModule(text, {
    fileName: path,
    reportDiagnostics: true,
    compilerOptions: { jsx: ts.JsxEmit.Preserve, target: ts.ScriptTarget.Latest },
  });
  const syntax = (check.diagnostics ?? []).filter((d) => d.category === ts.DiagnosticCategory.Error);
  if (syntax.length > 0) {
    return { error: ts.flattenDiagnosticMessageText(syntax[0].messageText, ' ') };
  }

  const sf = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, kind);
  const counts = new Map();
  const byName = {};
  const local = new Set();
  const bump = (key, n = 1) => counts.set(key, (counts.get(key) ?? 0) + n);
  const named = (key, name) => { bump(key); byName[key] = name; };

  const visit = (node) => {
    switch (node.kind) {
      case K.StringLiteral:
        bump(`string ${JSON.stringify(node.text)}`);
        break;
      case K.NoSubstitutionTemplateLiteral:
      case K.TemplateHead:
      case K.TemplateMiddle:
      case K.TemplateTail:
        bump(`template ${JSON.stringify(node.text)}`);
        break;
      case K.JsxText: {
        const shown = jsxText(node.text);
        if (shown) bump(`jsx text ${JSON.stringify(shown)}`);
        break;
      }
      case K.NumericLiteral:
        bump(`literal number ${Number(node.text)}`);
        break;
      case K.BigIntLiteral:
        bump(`literal bigint ${node.text}`);
        break;
      case K.TrueKeyword:
      case K.FalseKeyword:
      case K.NullKeyword:
        bump(`literal ${ts.tokenToString(node.kind)}`);
        break;
      case K.BinaryExpression:
        if (!EXCLUDED_BINARY.has(node.operatorToken.kind)) {
          bump(`operator ${JSON.stringify(ts.tokenToString(node.operatorToken.kind))}`);
        }
        break;
      case K.PrefixUnaryExpression:
        if (node.operator !== K.ExclamationToken) {
          bump(`operator ${JSON.stringify(`unary ${ts.tokenToString(node.operator)}`)}`);
        }
        break;
      case K.PostfixUnaryExpression:
        bump(`operator ${JSON.stringify(`postfix ${ts.tokenToString(node.operator)}`)}`);
        break;
      case K.ConditionalExpression:
        bump('operator "? :"');
        break;
      // Control flow. An early return keeps these counts; an early
      // `continue` adds one, so that form is restored (fails closed).
      case K.IfStatement: bump('flow if'); break;
      case K.WhileStatement: bump('flow while'); break;
      case K.DoStatement: bump('flow do'); break;
      case K.ForStatement: bump('flow for'); break;
      case K.ForInStatement: bump('flow for in'); break;
      case K.ForOfStatement: bump(node.awaitModifier ? 'flow for await of' : 'flow for of'); break;
      case K.BreakStatement: bump('flow break'); break;
      case K.ContinueStatement: bump('flow continue'); break;
      case K.TryStatement: bump('flow try'); if (node.finallyBlock) bump('flow finally'); break;
      case K.CatchClause: bump('flow catch'); break;
      case K.SwitchStatement: bump('flow switch'); break;
      case K.CaseClause: bump('flow case'); break;
      case K.DefaultClause: bump('flow default'); break;
      case K.AwaitExpression: bump('await'); break;
      case K.YieldExpression: bump('yield'); break;
      case K.TypeOfExpression: bump('typeof'); break;
      case K.DeleteExpression: bump('delete'); break;
      case K.VoidExpression: bump('void'); break;
      case K.SpreadElement:
      case K.SpreadAssignment:
      case K.JsxSpreadAttribute:
        bump('spread');
        break;
      case K.ThrowStatement:
        bump(`throw ${node.expression && ts.isNewExpression(node.expression) ? squash(node.expression.expression.getText(sf)) : '(value)'}`);
        break;
      case K.ImportDeclaration: {
        const from = node.moduleSpecifier.getText(sf);
        const clause = node.importClause;
        const typeOnly = clause?.isTypeOnly ? 'type ' : '';
        if (!clause) bump(`import ${from}`);
        if (clause?.name) bump(`import ${typeOnly}default ${clause.name.text} from ${from}`);
        const bindings = clause?.namedBindings;
        if (bindings && ts.isNamespaceImport(bindings)) bump(`import ${typeOnly}* as ${bindings.name.text} from ${from}`);
        if (bindings && ts.isNamedImports(bindings)) {
          for (const el of bindings.elements) {
            const as = el.propertyName ? ` as ${el.name.text}` : '';
            bump(`import ${typeOnly}${el.isTypeOnly ? 'type ' : ''}${(el.propertyName ?? el.name).getText(sf)}${as} from ${from}`);
          }
        }
        break;
      }
      case K.Identifier: {
        const parent = node.parent;
        const name = node.text;
        if (BINDING_PARENTS.has(parent.kind) && parent.name === node) {
          local.add(name);
        } else if (ts.isPropertyAccessExpression(parent) && parent.name === node) {
          if (!isPrivateName(name)) {
            const called = ts.isCallExpression(parent.parent) && parent.parent.expression === parent;
            bump(`${called ? 'call' : 'property'} .${name}`);
          }
        } else if ((ts.isPropertyAssignment(parent) || ts.isMethodDeclaration(parent) && ts.isObjectLiteralExpression(parent.parent)) && parent.name === node) {
          bump(`key ${name}`);
        } else if (ts.isShorthandPropertyAssignment(parent) && parent.name === node) {
          // `{ side }` is the key `side` *and* a reference to the local.
          bump(`key ${name}`);
        } else if (ts.isJsxAttribute(parent) && parent.name === node) {
          bump(`jsx attribute ${name}`);
        } else if (MEMBER_PARENTS.has(parent.kind) && parent.name === node) {
          if (!isPrivateName(name) && !hasModifier(parent, K.PrivateKeyword)) bump(`member ${name}`);
        } else if (ts.isBindingElement(parent) && parent.propertyName === node) {
          // `const { side: s } = draft` reads the key `side`.
          bump(`key ${name}`);
        } else if (ts.isImportSpecifier(parent) || ts.isExportSpecifier(parent) || ts.isImportClause(parent)
          || ts.isNamespaceImport(parent) || ts.isImportEqualsDeclaration(parent)) {
          // Counted with the import or export declaration itself.
        } else if (ts.isLabeledStatement(parent) || ts.isBreakOrContinueStatement(parent)) {
          // Labels are names only.
        } else if (!inTypePosition(node)) {
          const called = (ts.isCallExpression(parent) || ts.isNewExpression(parent)) && parent.expression === node;
          const jsxTag = (ts.isJsxOpeningElement(parent) || ts.isJsxSelfClosingElement(parent) || ts.isJsxClosingElement(parent)) && parent.tagName === node;
          if (ts.isJsxClosingElement(parent)) break;
          named(`${called ? 'call' : jsxTag ? 'jsx element' : 'reference'} ${name}`, name);
        }
        break;
      }
      default:
        break;
    }
    ts.forEachChild(node, visit);
  };
  // forEachChild skips tokens, so `?.` is found by walking the access nodes.
  const visitWithTokens = (node) => {
    if ((ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node) || ts.isCallExpression(node)) && node.questionDotToken) {
      bump('operator "?."');
    }
    ts.forEachChild(node, visitWithTokens);
  };
  visit(sf);
  visitWithTokens(sf);

  return { counts: Object.fromEntries(counts), exports: exportsOf(sf), local: [...local], byName };
}

const files = {};
for (const path of process.argv.slice(2)) {
  try {
    files[path] = surfaceOf(path);
  } catch (err) {
    files[path] = { error: `could not read: ${err.message}` };
  }
}
process.stdout.write(JSON.stringify({ ok: true, files }));
