// What the clinic has actually received from this phone, and the Bluetooth cuff sync, as plain sentences.
// A permission or a pairing on the phone is not proof of delivery; these read it back from the clinic.
import {httpsOrigin} from './flow.mjs';

export async function clinicStatus({clinic, token, request = fetch}) {
  if (!token) return ['Pair this phone first.'];
  const response = await request(httpsOrigin(clinic) + '/api/v1/mobile/status', {
    redirect: 'error', headers: {Authorization: 'Bearer ' + token}});
  if (response.status === 401) return ['Your session needs a new pairing code. Open your clinic invitation to get one.'];
  if (response.status === 410) return ['Sharing is stopped for this account.'];
  if (!response.ok) throw Error('Check the connection and try again.');
  const s = await response.json();
  return [
    s.health_data_received_at ? 'The clinic has received your health data.'
      : 'The clinic has not received health data from this phone yet. Keep the phone unlocked on Wi-Fi and check again in an hour.',
    s.blood_pressure_received_at ? 'The clinic has received your blood pressure readings.'
      : 'The clinic has no blood pressure readings from you yet.',
  ];
}

export async function syncCuff({sync, permissions, token, clinic, manager}) {
  if (!token) return ['Pair this phone first.'];
  if (!(await permissions())) return ['Turn on Bluetooth and allow Herald Health to use it.'];
  try {
    const result = await sync({bleManager: manager, apiBaseUrl: httpsOrigin(clinic), mobileToken: token});
    if (!result.syncedCount) return ['No reading found. Take a reading on the cuff, then tap Sync within a minute.'];
    return ['Cuff reading sent to your clinic.'];
  } catch (error) {
    if (error?.status === 401) return ['Your session needs a new pairing code. Open your clinic invitation to get one.'];
    if (error?.status === 410) return ['Sharing is stopped for this account.'];
    if (/timeout|not found|scan/i.test(String(error?.message))) {
      return ['No cuff found nearby. Put the cuff in pairing mode, keep it close, and try again.'];
    }
    throw Error('Check the connection and try again.');
  }
}
