import {
  normalizeMobileHubBloodPressure,
  parseBleBloodPressurePacket,
} from "./bleVitalsParser.mjs";

export const GATT_UUIDS = {
  BP_SERVICE: "00001810-0000-1000-8000-00805f9b34fb",
  BP_MEASUREMENT_CHAR: "00002a35-0000-1000-8000-00805f9b34fb",
  DEVICE_INFO_SERVICE: "0000180a-0000-1000-8000-00805f9b34fb",
  MODEL_NUMBER_CHAR: "00002a24-0000-1000-8000-00805f9b34fb",
  SERIAL_NUMBER_CHAR: "00002a25-0000-1000-8000-00805f9b34fb",
  FIRMWARE_REV_CHAR: "00002a26-0000-1000-8000-00805f9b34fb",
  BATTERY_SERVICE: "0000180f-0000-1000-8000-00805f9b34fb",
  BATTERY_LEVEL_CHAR: "00002a19-0000-1000-8000-00805f9b34fb",
  WINSLOW_BAND_SERVICE: "a7c80001-5b3e-4c9a-9d12-8e4f0000b100",
  WINSLOW_BAND_DAILY_CHAR: "a7c80002-5b3e-4c9a-9d12-8e4f0000b100",
};

const B64_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

export function base64ToBytes(base64) {
  const clean = String(base64 || "").replace(/[\r\n\s]/g, "");
  if (!clean) return new Uint8Array(0);
  if (clean.length % 4 !== 0) {
    throw new Error("Malformed Base64 characteristic length.");
  }
  let padding = 0;
  if (clean.endsWith("==")) padding = 2;
  else if (clean.endsWith("=")) padding = 1;

  const outLen = (clean.length * 3) / 4 - padding;
  const out = new Uint8Array(outLen);
  let byteIdx = 0;

  for (let i = 0; i < clean.length; i += 4) {
    const c0 = B64_ALPHABET.indexOf(clean[i]);
    const c1 = B64_ALPHABET.indexOf(clean[i + 1]);
    const c2 = clean[i + 2] === "=" ? 0 : B64_ALPHABET.indexOf(clean[i + 2]);
    const c3 = clean[i + 3] === "=" ? 0 : B64_ALPHABET.indexOf(clean[i + 3]);
    if (c0 < 0 || c1 < 0 || c2 < 0 || c3 < 0) {
      throw new Error("Invalid character in Base64 BLE payload.");
    }
    const triple = (c0 << 18) | (c1 << 12) | (c2 << 6) | c3;
    if (byteIdx < outLen) out[byteIdx++] = (triple >> 16) & 0xff;
    if (byteIdx < outLen) out[byteIdx++] = (triple >> 8) & 0xff;
    if (byteIdx < outLen) out[byteIdx++] = triple & 0xff;
  }
  return out;
}

function bytesToUtf8(bytes) {
  return new TextDecoder("utf-8").decode(bytes).replace(/\0+$/g, "").trim();
}

export class CompanionApiError extends Error {
  constructor(status, message) {
    super(message);
    this.name = "CompanionApiError";
    this.status = status;
    this.consentRevoked = status === 401 || status === 410;
    this.isConflict = status === 409;
  }
}

async function postCompanionJson(apiBaseUrl, path, mobileToken, body, fetchImpl = fetch) {
  const url = `${apiBaseUrl.replace(/\/+$/, "")}${path}`;
  const response = await fetchImpl(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${mobileToken}`,
    },
    body: JSON.stringify(body),
  });

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const detail = (payload && (payload.detail || payload.message)) || `HTTP ${response.status}`;
    throw new CompanionApiError(response.status, detail);
  }
  return payload;
}

export function decodeWinslowBandSummaryPacket(bytes, deviceMeta = {}) {
  const u8 = bytes instanceof Uint8Array ? bytes : Uint8Array.from(bytes);
  if (u8.byteLength === 0) {
    throw new Error("Empty Winslow Band summary payload.");
  }

  if (u8[0] === 0x7b) {
    const parsed = JSON.parse(bytesToUtf8(u8));
    return {
      hardware_serial: deviceMeta.serialNumber || parsed.hardware_serial,
      firmware_version: deviceMeta.firmwareVersion || parsed.firmware_version || "1.0.0",
      battery_pct: deviceMeta.batteryPct ?? parsed.battery_pct ?? null,
      ...parsed,
    };
  }

  if (u8.byteLength < 27) {
    throw new Error(`Winslow Band binary summary requires 27 bytes; received ${u8.byteLength}.`);
  }

  const view = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  const year = view.getUint16(0, true);
  const month = String(view.getUint8(2)).padStart(2, "0");
  const day = String(view.getUint8(3)).padStart(2, "0");
  const contactMins = view.getUint16(4, true);

  const u16Opt = (offset, scale = 1) => {
    const raw = view.getUint16(offset, true);
    return raw === 0xffff ? null : Number((raw / scale).toFixed(scale === 1 ? 0 : 1));
  };
  const i16Opt = (offset, scale = 100) => {
    const raw = view.getInt16(offset, true);
    return raw === 0x7fff ? null : Number((raw / scale).toFixed(2));
  };

  const sleepEff = view.getUint8(20);
  const stepsRaw = view.getUint32(21, true);

  return {
    summary_date: `${year}-${month}-${day}`,
    hardware_serial: deviceMeta.serialNumber || deviceMeta.deviceId || "WB1-UNKNOWN",
    firmware_version: deviceMeta.firmwareVersion || "1.0.0",
    verified_skin_contact_hours: Number(Math.min(24, contactMins / 60).toFixed(2)),
    battery_pct: deviceMeta.batteryPct ?? null,
    rhr_bpm: u16Opt(6, 10),
    hrv_rmssd_ms: u16Opt(8, 10),
    resp_rate_brpm: u16Opt(10, 10),
    spo2_mean_pct: u16Opt(12, 10),
    spo2_min_pct: u16Opt(14, 10),
    skin_temp_delta_c: i16Opt(16, 100),
    total_sleep_minutes: u16Opt(18, 1),
    sleep_efficiency_pct: sleepEff === 0xff ? null : sleepEff,
    steps: stepsRaw === 0xffffffff ? null : stepsRaw,
    active_strain_score: u16Opt(25, 10),
  };
}

async function ensureBluetoothPoweredOn(bleManager, timeoutMs = 5000) {
  const current = await bleManager.state();
  if (current === "PoweredOn") return;

  await new Promise((resolve, reject) => {
    let sub = null;
    const timer = setTimeout(() => {
      sub?.remove?.();
      reject(new Error(`Bluetooth is not powered on (current state: ${current}).`));
    }, timeoutMs);

    sub = bleManager.onStateChange((nextState) => {
      if (nextState === "PoweredOn") {
        clearTimeout(timer);
        sub?.remove?.();
        resolve();
      }
    }, true);
  });
}

async function findOrConnectDevice(bleManager, serviceUuid, { knownDeviceId, scanTimeoutMs = 10000 } = {}) {
  await ensureBluetoothPoweredOn(bleManager);

  if (knownDeviceId) {
    return bleManager.connectToDevice(knownDeviceId, { autoConnect: false, requestMTU: 185 });
  }

  const matchedDevice = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      bleManager.stopDeviceScan();
      reject(new Error(`Timed out scanning for BLE service ${serviceUuid}.`));
    }, scanTimeoutMs);

    bleManager.startDeviceScan([serviceUuid], { allowDuplicates: false }, (error, device) => {
      if (error) {
        clearTimeout(timer);
        bleManager.stopDeviceScan();
        reject(error);
        return;
      }
      if (device) {
        clearTimeout(timer);
        bleManager.stopDeviceScan();
        resolve(device);
      }
    });
  });

  return bleManager.connectToDevice(matchedDevice.id, { autoConnect: false, requestMTU: 185 });
}

async function readOptionalCharString(bleManager, deviceId, serviceUuid, charUuid) {
  try {
    const char = await bleManager.readCharacteristicForDevice(deviceId, serviceUuid, charUuid);
    if (!char?.value) return null;
    return bytesToUtf8(base64ToBytes(char.value)) || null;
  } catch {
    return null;
  }
}

async function readOptionalBatteryPct(bleManager, deviceId) {
  try {
    const char = await bleManager.readCharacteristicForDevice(
      deviceId,
      GATT_UUIDS.BATTERY_SERVICE,
      GATT_UUIDS.BATTERY_LEVEL_CHAR
    );
    if (!char?.value) return null;
    const bytes = base64ToBytes(char.value);
    return bytes.byteLength > 0 ? Math.min(100, bytes[0]) : null;
  } catch {
    return null;
  }
}

export async function syncBleBloodPressureCuff({
  bleManager,
  apiBaseUrl,
  mobileToken,
  knownDeviceId = null,
  scanTimeoutMs = 10000,
  idleTimeoutMs = 2500,
  maxReadings = 10,
  fetchImpl = fetch,
  nowIsoFn = () => new Date().toISOString(),
}) {
  const device = await findOrConnectDevice(bleManager, GATT_UUIDS.BP_SERVICE, {
    knownDeviceId,
    scanTimeoutMs,
  });

  let monitorSub = null;
  const rawPackets = [];

  try {
    await bleManager.discoverAllServicesAndCharacteristicsForDevice(device.id);
    const model =
      (await readOptionalCharString(
        bleManager,
        device.id,
        GATT_UUIDS.DEVICE_INFO_SERVICE,
        GATT_UUIDS.MODEL_NUMBER_CHAR
      )) ||
      device.name ||
      "BLE GATT 0x1810 Cuff";
    const serial =
      (await readOptionalCharString(
        bleManager,
        device.id,
        GATT_UUIDS.DEVICE_INFO_SERVICE,
        GATT_UUIDS.SERIAL_NUMBER_CHAR
      )) || device.id;

    await new Promise((resolve, reject) => {
      let idleTimer = setTimeout(resolve, idleTimeoutMs);
      const resetIdle = () => {
        clearTimeout(idleTimer);
        if (rawPackets.length >= maxReadings) {
          resolve();
        } else {
          idleTimer = setTimeout(resolve, idleTimeoutMs);
        }
      };

      monitorSub = bleManager.monitorCharacteristicForDevice(
        device.id,
        GATT_UUIDS.BP_SERVICE,
        GATT_UUIDS.BP_MEASUREMENT_CHAR,
        (error, characteristic) => {
          if (error) {
            clearTimeout(idleTimer);
            reject(error);
            return;
          }
          if (characteristic?.value) {
            rawPackets.push(base64ToBytes(characteristic.value));
            resetIdle();
          }
        }
      );
    });

    const results = [];
    for (const pktBytes of rawPackets) {
      const obs = parseBleBloodPressurePacket(
        pktBytes,
        { deviceId: serial, model, provider: "winslow_ble_cuff" },
        nowIsoFn()
      );
      const apiRes = await postCompanionJson(
        apiBaseUrl,
        "/api/v1/mobile/spot-observations",
        mobileToken,
        obs,
        fetchImpl
      );
      results.push({ observation: obs, status: apiRes.status });
    }

    return { deviceId: device.id, syncedCount: results.length, results };
  } finally {
    monitorSub?.remove?.();
    try {
      await bleManager.cancelDeviceConnection(device.id);
    } catch {
      // Ignore disconnect errors on teardown
    }
  }
}

export async function syncWinslowBandDailySummary({
  bleManager,
  apiBaseUrl,
  mobileToken,
  knownDeviceId = null,
  scanTimeoutMs = 10000,
  fetchImpl = fetch,
}) {
  const device = await findOrConnectDevice(bleManager, GATT_UUIDS.WINSLOW_BAND_SERVICE, {
    knownDeviceId,
    scanTimeoutMs,
  });

  try {
    await bleManager.discoverAllServicesAndCharacteristicsForDevice(device.id);

    const [serialNumber, firmwareVersion, batteryPct, summaryChar] = await Promise.all([
      readOptionalCharString(
        bleManager,
        device.id,
        GATT_UUIDS.DEVICE_INFO_SERVICE,
        GATT_UUIDS.SERIAL_NUMBER_CHAR
      ),
      readOptionalCharString(
        bleManager,
        device.id,
        GATT_UUIDS.DEVICE_INFO_SERVICE,
        GATT_UUIDS.FIRMWARE_REV_CHAR
      ),
      readOptionalBatteryPct(bleManager, device.id),
      bleManager.readCharacteristicForDevice(
        device.id,
        GATT_UUIDS.WINSLOW_BAND_SERVICE,
        GATT_UUIDS.WINSLOW_BAND_DAILY_CHAR
      ),
    ]);

    if (!summaryChar?.value) {
      throw new Error("Winslow Band returned an empty daily summary characteristic.");
    }

    const summaryPayload = decodeWinslowBandSummaryPacket(base64ToBytes(summaryChar.value), {
      deviceId: device.id,
      serialNumber: serialNumber || device.id,
      firmwareVersion: firmwareVersion || "1.0.0",
      batteryPct,
    });

    const apiResponse = await postCompanionJson(
      apiBaseUrl,
      "/api/v1/mobile/band/daily-summary",
      mobileToken,
      summaryPayload,
      fetchImpl
    );

    return {
      deviceId: device.id,
      summary: summaryPayload,
      response: apiResponse,
    };
  } finally {
    try {
      await bleManager.cancelDeviceConnection(device.id);
    } catch {
      // Ignore disconnect errors on teardown
    }
  }
}

export async function uploadMobileHubBloodPressureBatch({
  records,
  platform,
  apiBaseUrl,
  mobileToken,
  fetchImpl = fetch,
}) {
  const uploaded = [];
  for (const raw of records) {
    const obs = normalizeMobileHubBloodPressure(raw, platform);
    const res = await postCompanionJson(
      apiBaseUrl,
      "/api/v1/mobile/spot-observations",
      mobileToken,
      obs,
      fetchImpl
    );
    uploaded.push({ eventId: obs.event_id, status: res.status });
  }
  return uploaded;
}
