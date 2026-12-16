#!/usr/bin/env node
// Adds the Web Bluetooth shim to a site bundle. One pass: a page that already
// carries the shim is left alone. The shim installs only when the native bridge
// exists, so the same bundle keeps working in a browser.

import { readFile, writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';

const PAGE = /^([ \t]*)<script type="module" src="\.\/(app|update)\.mjs"><\/script>[ \t]*$/gm;
const SHIM_TAG = (indent) => `${indent}<script type="module" src="./native-bluetooth.mjs"></script>`;

export function inject(html) {
  const pages = [...html.matchAll(PAGE)];
  const shims = html.includes('src="./native-bluetooth.mjs"');
  if (shims && pages.length === 1) {
    return { html, changed: false };
  }
  if (pages.length !== 1) {
    throw new Error(`expected exactly one page module tag, found ${pages.length}`);
  }
  const [match] = pages;
  const tag = `${SHIM_TAG(match[1])}\n`;
  return { html: html.slice(0, match.index) + tag + html.slice(match.index), changed: true };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const [target] = process.argv.slice(2);
  if (!target) {
    console.error('usage: inject.mjs <path/to/page.html>');
    process.exit(2);
  }
  const { html, changed } = inject(await readFile(target, 'utf8'));
  if (changed) {
    await writeFile(target, html);
  }
  console.log(changed ? `injected ${target}` : `already injected ${target}`);
}
