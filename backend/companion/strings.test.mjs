import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {deviceLanguage, say, SPANISH_LINES} from './strings.mjs';

test('picks Spanish from the phone locale', () => {
  assert.equal(deviceLanguage('es-MX'), 'es');
  assert.equal(deviceLanguage('en-US'), 'en');
  assert.equal(say('Pair this phone', 'es'), 'Conectar este teléfono');
  assert.equal(say('Pair this phone', 'en'), 'Pair this phone');
});

test('every message the app can show has a Spanish line', () => {
  const source = readFileSync(new URL('./flow.mjs', import.meta.url), 'utf8') + readFileSync(new URL('./App.js', import.meta.url), 'utf8') + readFileSync(new URL('./deviceCheck.mjs', import.meta.url), 'utf8');
  const shown = [...source.matchAll(/(?:Error\(|return \[?|setMessage\(\[?|button\(|copy}>|label}>|say\(|\? |: |\[)'([^']+)'/g)].map(m => m[1]);
  const missing = [...new Set(shown)].filter(text => /[a-z]/.test(text) && !SPANISH_LINES[text] && !['android', 'ios', 'apple', 'google', 'health_connect', 'error', 'Apple Health', 'Health Connect', 'en', 'es', 'Bearer '].includes(text));
  assert.deepEqual(missing, []);
});
