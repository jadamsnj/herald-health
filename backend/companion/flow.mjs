export function httpsOrigin(value) {
  const url = new URL(value);
  if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash || url.pathname !== '/') {
    throw Error('This build needs the clinic’s HTTPS service addresses.');
  }
  return url.origin;
}

// storeCompanionToken (optional) keeps the Herald bearer token used for Bluetooth cuff and band uploads.
// Pass a function backed by the platform keychain (for example expo-secure-store); never AsyncStorage.
export async function pairPhone({sdk, platform, code, clinic, origin, request = fetch, storeCompanionToken = null}) {
  const key = code.replace(/[\s-]/g, '').toUpperCase();
  if (!/^[0-9A-F]{24}$/.test(key)) throw Error('Enter the full pairing code from your clinic invitation.');
  const provider = platform === 'ios' ? 'apple' : 'health_connect';
  const nativeProvider = platform === 'ios' ? 'apple' : 'google';
  if (!sdk.getAvailableProviders().some(row => row.id === nativeProvider && row.isAvailable)) {
    throw Error('The health service is unavailable on this phone. Check your device settings.');
  }
  const current = sdk.getStoredCredentials().userId;
  const response = await request(httpsOrigin(clinic) + '/api/v1/mobile/exchange', {
    method: 'POST', redirect: 'error', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({provider, code:key, current_user:current || null, include_companion_token: Boolean(storeCompanionToken)})
  });
  if (!response.ok) {
    if (response.status === 502) throw Error('The wearable service is temporarily unavailable. Try again.');
    throw Error('Check the account and provider, then request a new pairing code.');
  }
  const tokens = await response.json();
  if (tokens.origin !== httpsOrigin(origin) || tokens.provider !== provider || !tokens.userId ||
      !tokens.accessToken || !tokens.refreshToken || (current && current !== tokens.userId)) {
    throw Error('The pairing details do not match this phone’s clinic.');
  }
  if (current) await sdk.updateTokens(tokens.accessToken, tokens.refreshToken);
  else await sdk.signIn(tokens.userId, tokens.accessToken, tokens.refreshToken, null);
  if (platform === 'android' && !sdk.setProvider('google')) throw Error('Select Health Connect in Android settings and try again.');
  if (storeCompanionToken) {
    if (!tokens.companionToken) throw Error('The clinic did not issue a device token. Request a new pairing code.');
    await storeCompanionToken(tokens.companionToken);
  }
}

// Blood pressure and weight come first for the primary-care follow-up pathway; recovery metrics feed the 21-day baseline.
export const HEALTH_TYPES = [
  'bloodPressureSystolic', 'bloodPressureDiastolic', 'bloodPressure', 'bodyMass',
  'restingHeartRate', 'heartRateVariabilitySDNN', 'heartRate', 'oxygenSaturation', 'respiratoryRate', 'sleep',
];

export async function startSharing(sdk, platform) {
  if (platform === 'android' && !sdk.setProvider('google')) throw Error('Health Connect is unavailable.');
  const granted = await sdk.requestAuthorization(HEALTH_TYPES);
  if (!granted && platform === 'ios') throw Error('Open Apple Health permissions and try again.');
  if (!await sdk.startBackgroundSync(21)) throw Error('Sync could not start. Check health permissions and try again.');
  return granted ? 'Sync requested. Your clinic will show the date of the first reading it receives.'
                 : 'Sync requested for available permissions. Check Health Connect to review what you shared.';
}

export async function disconnect(sdk, origin, platform, request = fetch) {
  await sdk.stopBackgroundSync();
  const saved = sdk.getStoredCredentials();
  if (!saved.userId || !saved.accessToken) throw Error('Sync stopped. Pair again to finish disconnecting the device account.');
  const base = httpsOrigin(origin);
  const provider = platform === 'ios' ? 'apple' : 'health_connect';
  const remove = access => request(base + '/api/v1/users/' + encodeURIComponent(saved.userId) + '/connections/' + provider,
    {method:'DELETE', redirect:'error', headers:{Authorization:'Bearer ' + access}});
  const tokenRequest = (action, token) => request(base + '/api/v1/token/' + action, {
    method:'POST', redirect:'error', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({refresh_token:token})
  });
  let refresh = saved.refreshToken;
  let res = await remove(saved.accessToken);
  if (res.status === 401 && refresh) {
    const rotated = await tokenRequest('refresh', refresh);
    if (rotated.ok) {
      const fresh = await rotated.json();
      if (!fresh.access_token || !fresh.refresh_token) throw Error('Sync stopped. The service could not renew the device session.');
      refresh = fresh.refresh_token;
      sdk.updateTokens(fresh.access_token, refresh);
      res = await remove(fresh.access_token);
    }
  }
  if (!res.ok && res.status !== 404) throw Error('Sync stopped. Renew your pairing and retry disconnecting. You can also remove health permissions in Settings.');
  if (refresh) {
    const revoked = await tokenRequest('revoke', refresh);
    if (!revoked.ok && revoked.status !== 404) throw Error('Sync stopped. Retry disconnecting to finish revoking the phone session.');
  }
  await sdk.signOut();
}
