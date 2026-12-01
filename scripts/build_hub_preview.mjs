#!/usr/bin/env node
// Public browser assets only. No Git metadata, packages, credentials or network are needed.
import * as fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const output = path.join(root, 'hub-preview-static');
const receiptName = '_hub-preview-manifest.json';
const kind = 'gaie-hub-static-preview';
const assets = [
  'motion-studio/index.html', 'motion-studio/studio.mjs', 'motion-studio/styles.css',
  'motion-lab/index.html', 'motion-lab/app.mjs', 'motion-lab/styles.css', 'motion-lab/motions.css',
  'packages/motion-sdk/index.mjs',
  'motion-library/expansion/catalog.mjs', 'motion-library/expansion/families.mjs',
  'motion-library/expansion/systems.mjs', 'motion-library/expansion/geometry.mjs',
  'motion-library/MOTION_CATALOG.json', 'motion-library/components.json',
  'motion-library/runtime/core.mjs', 'motion-library/runtime/hub-motion.mjs',
  'motion-library/runtime/glsl/fresnel-rim.frag',
  'motion-library/adapters/remotion.mjs', 'motion-library/adapters/three.mjs',
  'motion-library/specs/cinema-crane-rise.json', 'motion-library/specs/cinema-dolly-in.json',
  'motion-library/specs/cinema-dolly-out.json', 'motion-library/specs/cinema-rack-focus.json',
  'motion-library/specs/cinema-truck-left.json', 'motion-library/specs/cinema-truck-right.json',
  'motion-library/specs/cinema-whip-pan.json', 'motion-library/specs/cross-dissolve.json',
  'motion-library/specs/fade-in.json', 'motion-library/specs/fade-out.json',
  'motion-library/specs/fresnel-rim.json', 'motion-library/specs/legacy-10.json',
  'motion-library/specs/legacy-4.json', 'motion-library/specs/orbit-camera.json',
  'motion-library/specs/press-feedback.json', 'motion-library/specs/scale-reveal.json',
  'motion-library/specs/slide-inline-end.json', 'motion-library/specs/slide-inline-start.json',
  'motion-library/specs/ui-dialog-reveal.json', 'motion-library/specs/ui-drawer-reveal.json',
  'motion-library/specs/ui-focus-halo.json', 'motion-library/specs/ui-hover-lift.json',
  'motion-library/specs/ui-slide-up.json', 'motion-library/specs/ui-spring-card.json',
  'motion-library/specs/ui-toast-entrance.json', 'motion-library/specs/waapi-keyframes.json',
  'motion-library/specs/word-stagger.json',
].sort();
const allowed = new Set(assets);
const hash = bytes => createHash('sha256').update(bytes).digest('hex');
const fail = message => { throw new Error(message); };

function readSource(relative) {
  if (!allowed.has(relative) || path.isAbsolute(relative) || relative.split('/').includes('..')) {
    fail('Source path is outside the explicit asset allowlist');
  }
  let current = root;
  for (const segment of relative.split('/')) {
    current = path.join(current, segment);
    if (fs.lstatSync(current).isSymbolicLink()) fail(`Symlink source refused: ${relative}`);
  }
  const fd = fs.openSync(current, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW);
  try {
    const stat = fs.fstatSync(fd);
    if (!stat.isFile() || stat.size > 2 * 1024 * 1024) fail(`Unexpected source file: ${relative}`);
    const bytes = fs.readFileSync(fd);
    const text = bytes.toString('utf8');
    if (!Buffer.from(text, 'utf8').equals(bytes)) fail(`Non-text browser asset: ${relative}`);
    if (/-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{30,}|\bsk-[A-Za-z0-9_-]{30,}/.test(text)) {
      fail(`Credential-shaped content refused: ${relative}`);
    }
    return bytes;
  } finally { fs.closeSync(fd); }
}

// Capture once: the bytes validated here are the bytes written to the artifact.
const captured = new Map(assets.map(relative => [relative, readSource(relative)]));
const components = JSON.parse(captured.get('motion-library/components.json'));
for (const component of components.components) {
  for (const key of ['spec', 'source_spec']) {
    if (component[key] === undefined) continue;
    const relative = `motion-library/${component[key]}`;
    if (!allowed.has(relative)) fail(`Unlisted Motion Lab dependency: ${relative}`);
    const spec = JSON.parse(captured.get(relative));
    if (spec.shader && !allowed.has(`motion-library/${spec.shader}`)) {
      fail('Unlisted shader dependency');
    }
  }
}
const studio = captured.get('motion-studio/index.html').toString('utf8');
if ((studio.match(/<head>/g) ?? []).length !== 1 || /<base\b/i.test(studio)) {
  fail('Unexpected Studio document base');
}
const landing = Buffer.from(studio.replace('<head>', '<head><base href="/motion-studio/">'));
const revision = process.env.VERCEL_GIT_COMMIT_SHA ?? null;
if (revision !== null && !/^[a-f0-9]{40}$/.test(revision)) fail('Invalid source revision metadata');
const outputs = Object.fromEntries([...captured].map(([relative, bytes]) => [relative, hash(bytes)]));
outputs['index.html'] = hash(landing);
const receipt = {
  schema_version: 1, kind, source_revision: revision,
  revision_scope: 'Provider-supplied metadata; verify deployment Git source separately.',
  native_assets: assets,
  generated_landing: 'Motion Studio HTML with one base URL; native Studio bytes are unchanged.',
  outputs,
};

function validateExistingOutput() {
  if (!fs.existsSync(output)) {
    // existsSync is false for a dangling symlink as well.
    try { fs.lstatSync(output); fail('Dangling output symlink refused'); }
    catch (error) { if (error.code !== 'ENOENT') throw error; }
    return;
  }
  const stat = fs.lstatSync(output);
  if (stat.isSymbolicLink() || !stat.isDirectory()) fail('Unsafe existing output path');
  const marker = path.join(output, receiptName);
  if (fs.lstatSync(marker).isSymbolicLink()) fail('Symlink output manifest refused');
  const previous = JSON.parse(fs.readFileSync(marker, 'utf8'));
  if (previous.kind !== kind || previous.schema_version !== 1 || !previous.outputs) {
    fail('Existing output does not belong to this builder');
  }
  const known = new Set([...Object.keys(previous.outputs), receiptName]);
  function inspect(directory) {
    for (const entry of fs.readdirSync(directory, {withFileTypes: true})) {
      const target = path.join(directory, entry.name);
      const relative = path.relative(output, target).split(path.sep).join('/');
      if (entry.isSymbolicLink()) fail('Symlink in existing output refused');
      if (entry.isDirectory()) {
        if (![...known].some(file => file.startsWith(relative + '/'))) fail('Unknown output directory refused');
        inspect(target);
      } else if (!entry.isFile() || !known.has(relative)) fail('Unknown existing output file refused');
    }
  }
  inspect(output);
}

validateExistingOutput();
const stage = fs.mkdtempSync(path.join(root, 'hub-preview-static-stage-'));
try {
  for (const [relative, bytes] of captured) {
    const destination = path.join(stage, relative);
    fs.mkdirSync(path.dirname(destination), {recursive: true});
    fs.writeFileSync(destination, bytes, {flag: 'wx'});
  }
  fs.writeFileSync(path.join(stage, 'index.html'), landing, {flag: 'wx'});
  fs.writeFileSync(path.join(stage, receiptName), JSON.stringify(receipt, null, 2) + '\n', {flag: 'wx'});
  validateExistingOutput();
  if (fs.existsSync(output)) fs.rmSync(output, {recursive: true});
  fs.renameSync(stage, output);
} finally {
  if (fs.existsSync(stage)) fs.rmSync(stage, {recursive: true});
}
console.log(JSON.stringify({status: 'built', native_assets: assets.length, output: 'hub-preview-static', source_revision: revision}));
