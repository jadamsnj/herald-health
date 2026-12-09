export function decodeSfloat16(uint16) {
  if (uint16 === 0x07ff || uint16 === 0x0800 || uint16 === 0x07fe) return null;
  let mantissa = uint16 & 0x0fff;
  if (mantissa >= 0x0800) mantissa -= 0x1000;
  let exponent = (uint16 >> 12) & 0x0f;
  if (exponent >= 0x08) exponent -= 0x10;
  return Number((mantissa * Math.pow(10, exponent)).toFixed(1));
}

export function parseBleBloodPressurePacket(bytes, deviceMeta, fallbackIsoTimestamp) {
  const view = new DataView(Uint8Array.from(bytes).buffer);
  const flags = view.getUint8(0);
  const isKpa = (flags & 0x01) !== 0;
  const hasTimestamp = (flags & 0x02) !== 0;
  const hasPulse = (flags & 0x04) !== 0;
  const hasUserId = (flags & 0x08) !== 0;
  const hasStatus = (flags & 0x10) !== 0;

  let systolic = decodeSfloat16(view.getUint16(1, true));
  let diastolic = decodeSfloat16(view.getUint16(3, true));
  if (systolic === null || diastolic === null) {
    throw new Error("Invalid SFLOAT pressure values in BLE 0x2A35 packet.");
  }
  if (isKpa) {
    systolic = Number((systolic * 7.50062).toFixed(1));
    diastolic = Number((diastolic * 7.50062).toFixed(1));
  }

  let offset = 7;
  let measuredAt = fallbackIsoTimestamp;
  if (hasTimestamp && view.byteLength >= offset + 7) {
    const year = view.getUint16(offset, true);
    const month = String(view.getUint8(offset + 2)).padStart(2, "0");
    const day = String(view.getUint8(offset + 3)).padStart(2, "0");
    const hour = String(view.getUint8(offset + 4)).padStart(2, "0");
    const min = String(view.getUint8(offset + 5)).padStart(2, "0");
    const sec = String(view.getUint8(offset + 6)).padStart(2, "0");
    if (year >= 2020) measuredAt = `${year}-${month}-${day}T${hour}:${min}:${sec}Z`;
    offset += 7;
  }
  if (hasPulse) offset += 2;
  if (hasUserId) offset += 1;

  const qualityFlags = [];
  if (hasStatus && view.byteLength >= offset + 2) {
    const status = view.getUint16(offset, true);
    if (status & 0x01) qualityFlags.push("motion flagged");
    if (status & 0x02) qualityFlags.push("cuff fit loose");
    if (status & 0x04) qualityFlags.push("irregular pulse detected");
  }

  return {
    event_id: `ble:${deviceMeta.deviceId}:${measuredAt}`,
    kind: "blood_pressure",
    measured_at: measuredAt,
    unit: "mmHg",
    systolic,
    diastolic,
    quality: qualityFlags.length ? qualityFlags.join(", ") : "ok",
    source: {
      provider: deviceMeta.provider || "winslow_ble_cuff",
      writer: "herald_companion",
      device_model: deviceMeta.model || "BLE GATT 0x1810 Cuff",
      device_id: deviceMeta.deviceId,
      device_type: "blood_pressure_monitor",
    },
  };
}

export function normalizeMobileHubBloodPressure(record, platform) {
  return {
    event_id: `${platform}:${record.uuid}`,
    kind: "blood_pressure",
    measured_at: record.measuredAtIso,
    unit: "mmHg",
    systolic: Number(record.systolicMmHg),
    diastolic: Number(record.diastolicMmHg),
    quality: record.bodyPosition ? `position: ${record.bodyPosition}` : null,
    source: {
      provider: platform === "ios" ? "apple_health" : "health_connect",
      writer: record.sourceBundleId || "mobile_hub",
      device_model: record.deviceModel || null,
      device_id: record.deviceUid || null,
      device_type: "blood_pressure_monitor",
    },
  };
}
