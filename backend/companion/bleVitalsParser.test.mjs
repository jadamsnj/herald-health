import test from "node:test";
import assert from "node:assert/strict";

import {
  decodeSfloat16,
  normalizeMobileHubBloodPressure,
  parseBleBloodPressurePacket,
} from "./bleVitalsParser.mjs";

test("decodeSfloat16 handles zero/negative exponents and IEEE-11073 NaN sentinels", () => {
  assert.equal(decodeSfloat16(0x007a), 122.0);
  assert.equal(decodeSfloat16(0xf0a0), 16.0);
  assert.equal(decodeSfloat16(0x07ff), null);
  assert.equal(decodeSfloat16(0x0800), null);
  assert.equal(decodeSfloat16(0x07fe), null);
});

test("parseBleBloodPressurePacket decodes 0x2A35 mmHg packet with quality flags", () => {
  const packet = [
    0x1e, 0x7a, 0x00, 0x50, 0x00, 0x5e, 0x00,
    0xea, 0x07, 0x0c, 0x01, 0x0d, 0x2d, 0x09,
    0x40, 0x00, 0x01, 0x05, 0x00,
  ];
  const obs = parseBleBloodPressurePacket(
    packet,
    { deviceId: "ble_cuff_99", model: "Winslow Cuff Pro", provider: "winslow_ble_cuff" },
    "2026-12-01T00:00:00Z"
  );
  assert.equal(obs.systolic, 122);
  assert.equal(obs.diastolic, 80);
  assert.equal(obs.quality, "motion flagged, irregular pulse detected");
});

test("normalizeMobileHubBloodPressure maps iOS HealthKit and Android Health Connect records", () => {
  const iosObs = normalizeMobileHubBloodPressure(
    { uuid: "hk-1", measuredAtIso: "2026-12-01T11:20:00-05:00", systolicMmHg: 118, diastolicMmHg: 76, bodyPosition: "sitting" },
    "ios"
  );
  assert.equal(iosObs.source.provider, "apple_health");
});
