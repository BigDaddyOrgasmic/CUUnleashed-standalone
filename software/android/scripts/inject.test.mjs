import test from 'node:test';
import assert from 'node:assert/strict';
import { inject } from './inject.mjs';

const page = (body) => `<!doctype html>\n<html><head>\n${body}\n</head></html>\n`;
const APP = '  <script type="module" src="./app.mjs"></script>';
const SHIM = '  <script type="module" src="./native-bluetooth.mjs"></script>';

test('the shim tag is inserted directly before the app tag', () => {
  const result = inject(page(APP));
  assert.equal(result.changed, true);
  assert.equal(result.html, page(`${SHIM}\n${APP}`));
  assert.ok(result.html.indexOf('native-bluetooth') < result.html.indexOf('app.mjs'));
});

test('an injected page is left untouched', () => {
  const once = inject(page(APP));
  const twice = inject(once.html);
  assert.equal(twice.changed, false);
  assert.equal(twice.html, once.html);
});

test('a missing app tag fails', () => {
  assert.throws(() => inject(page('<script src="./other.mjs"></script>')), /exactly one app\.mjs/);
});

test('two app tags fail', () => {
  assert.throws(() => inject(page(`${APP}\n${APP}`)), /exactly one app\.mjs/);
});

test('the shim without an app tag fails', () => {
  assert.throws(() => inject(page(SHIM)), /exactly one app\.mjs/);
});
