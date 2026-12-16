import test from 'node:test';
import assert from 'node:assert/strict';
import { inject } from './inject.mjs';

const page = (body) => `<!doctype html>\n<html><head>\n${body}\n</head></html>\n`;
const APP = '  <script type="module" src="./app.mjs"></script>';
const UPDATE = '  <script type="module" src="./update.mjs"></script>';
const SHIM = '  <script type="module" src="./native-bluetooth.mjs"></script>';

test('the shim tag is inserted directly before the app tag', () => {
  const result = inject(page(APP));
  assert.equal(result.changed, true);
  assert.equal(result.html, page(`${SHIM}\n${APP}`));
  assert.ok(result.html.indexOf('native-bluetooth') < result.html.indexOf('app.mjs'));
});

test('the update page gets the shim before its module', () => {
  const result = inject(page(UPDATE));
  assert.equal(result.changed, true);
  assert.equal(result.html, page(`${SHIM}\n${UPDATE}`));
  assert.ok(result.html.indexOf('native-bluetooth') < result.html.indexOf('update.mjs'));
});

test('an injected page is left untouched', () => {
  const once = inject(page(APP));
  const twice = inject(once.html);
  assert.equal(twice.changed, false);
  assert.equal(twice.html, once.html);
});

test('a missing page tag fails', () => {
  assert.throws(() => inject(page('<script src="./other.mjs"></script>')), /exactly one page module tag/);
});

test('two page tags fail', () => {
  assert.throws(() => inject(page(`${APP}\n${UPDATE}`)), /exactly one page module tag/);
});

test('the shim without a page tag fails', () => {
  assert.throws(() => inject(page(SHIM)), /exactly one page module tag/);
});
