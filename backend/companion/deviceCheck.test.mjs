import test from 'node:test';
import assert from 'node:assert/strict';
import {clinicStatus, syncCuff} from './deviceCheck.mjs';

const reply = (status, body) => async () => ({status, ok: status < 400, json: async () => body});

test('reports what the clinic received, not what the phone thinks', async () => {
  assert.deepEqual(await clinicStatus({clinic: 'https://c.example', token: 't', request: reply(200, {health_data_received_at: '2026-12-09T12:00:00Z', blood_pressure_received_at: null})}),
    ['The clinic has received your health data.', 'The clinic has no blood pressure readings from you yet.']);
  assert.deepEqual(await clinicStatus({clinic: 'https://c.example', token: 't', request: reply(401, {})}),
    ['Your session needs a new pairing code. Open your clinic invitation to get one.']);
  assert.deepEqual(await clinicStatus({clinic: 'https://c.example', token: null}), ['Pair this phone first.']);
});

test('cuff sync outcomes', async () => {
  const base = {token: 't', clinic: 'https://c.example', manager: {}, permissions: async () => true};
  assert.deepEqual(await syncCuff({...base, sync: async () => ({syncedCount: 1, results: [{status: 'recorded'}]})}), ['Cuff reading sent to your clinic.']);
  assert.deepEqual(await syncCuff({...base, sync: async () => ({syncedCount: 0, results: []})}),
    ['No reading found. Take a reading on the cuff, then tap Sync within a minute.']);
  assert.deepEqual(await syncCuff({...base, sync: async () => { throw Error('Scan timeout'); }}),
    ['No cuff found nearby. Put the cuff in pairing mode, keep it close, and try again.']);
  assert.deepEqual(await syncCuff({...base, sync: async () => { throw Object.assign(Error('x'), {status: 401}); }}),
    ['Your session needs a new pairing code. Open your clinic invitation to get one.']);
  assert.deepEqual(await syncCuff({...base, permissions: async () => false, sync: async () => null}),
    ['Turn on Bluetooth and allow Herald Health to use it.']);
});
