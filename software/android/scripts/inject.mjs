#!/usr/bin/env node
// Adds the Web Bluetooth shim to a site bundle. One pass: a page that already
// carries the shim is left alone. The shim installs only when the native bridge
// exists, so the same bundle keeps working in a browser.

import { readFile, writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';

const APP = /^([ \t]*)<script type="module" src="\.\/app\.mjs"><\/script>[ \t]*$/gm;
const SHIM_TAG = (indent) => `${indent}<script type="module" src="./native-bluetooth.mjs"></script>`;

export function inject(html) {
  const apps = [...html.matchAll(APP)];
  const shims = html.includes('src="./native-bluetooth.mjs"');
  if (shims && apps.length === 1) {
    return { html, changed: false };
  }
  if (apps.length !== 1) {
    throw new Error(`expected exactly one app.mjs module tag, found ${apps.length}`);
  }
  const [match] = apps;
  const tag = `${SHIM_TAG(match[1])}\n`;
  return { html: html.slice(0, match.index) + tag + html.slice(match.index), changed: true };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const [target] = process.argv.slice(2);
  if (!target) {
    console.error('usage: inject.mjs <path/to/index.html>');
    process.exit(2);
  }
  const { html, changed } = inject(await readFile(target, 'utf8'));
  if (changed) {
    await writeFile(target, html);
  }
  console.log(changed ? `injected ${target}` : `already injected ${target}`);
}
