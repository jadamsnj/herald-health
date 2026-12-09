import test from "node:test";
import assert from "node:assert/strict";

import {
  GATT_UUIDS,
  base64ToBytes,
  decodeWinslowBandSummaryPacket,
  syncBleBloodPressureCuff,
} from "./bleSyncService.mjs";

function toBase64(uint8) {
  return Buffer.from(uint8).toString("base64");
}

test("base64ToBytes decodes padded GATT payloads identically to Node Buffer", () => {
  const sample = Uint8Array.from([0x1e, 0x7a, 0x00, 0x50, 0x00, 0xff]);
  assert.deepEqual(Array.from(base64ToBytes(toBase64(sample))), Array.from(sample));
});

test("decodeWinslowBandSummaryPacket unpacks 27-byte little-endian binary summary", () => {
  const buf = new ArrayBuffer(27);
  const view = new DataView(buf);
  view.setUint16(0, 2026, true);
  view.setUint8(2, 12);
  view.setUint8(3, 1);
  view.setUint16(4, 1350, true);
  view.setUint16(6, 584, true);
  view.setUint16(8, 442, true);
  view.setUint16(10, 156, true);
  view.setUint16(12, 968, true);
  view.setUint16(14, 940, true);
  view.setInt16(16, 35, true);
  view.setUint16(18, 435, true);
  view.setUint8(20, 88);
  view.setUint32(21, 9420, true);
  view.setUint16(25, 114, true);

  const summary = decodeWinslowBandSummaryPacket(new Uint8Array(buf), { serialNumber: "WB1-00941" });
  assert.equal(summary.summary_date, "2026-12-01");
  assert.equal(summary.verified_skin_contact_hours, 22.5);
  assert.equal(summary.rhr_bpm, 58.4);
});

test("syncBleBloodPressureCuff scans, decodes 0x2A35 indications, and posts to FastAPI", async () => {
  const bpPacket = Uint8Array.from([
    0x12, 0x7a, 0x00, 0x50, 0x00, 0x5e, 0x00,
    0xea, 0x07, 0x0c, 0x01, 0x0d, 0x2d, 0x09, 0x01, 0x00,
  ]);
  const mockBle = {
    state: async () => "PoweredOn",
    startDeviceScan: (_u, _o, cb) => cb(null, { id: "cuff_1", name: "Omron" }),
    stopDeviceScan: () => {},
    connectToDevice: async (id) => ({ id, name: "Omron" }),
    discoverAllServicesAndCharacteristicsForDevice: async () => {},
    readCharacteristicForDevice: async () => ({ value: null }),
    monitorCharacteristicForDevice: (_i, _s, _c, listener) => {
      setTimeout(() => listener(null, { value: toBase64(bpPacket) }), 5);
      return { remove: () => {} };
    },
    cancelDeviceConnection: async () => {},
  };
  const posted = [];
  const out = await syncBleBloodPressureCuff({
    bleManager: mockBle,
    apiBaseUrl: "https://herald.example.org",
    mobileToken: "tok",
    idleTimeoutMs: 25,
    fetchImpl: async (_url, init) => {
      posted.push(JSON.parse(init.body));
      return { ok: true, status: 200, json: async () => ({ status: "recorded" }) };
    },
  });
  assert.equal(out.syncedCount, 1);
  assert.equal(posted[0].systolic, 122);
});
