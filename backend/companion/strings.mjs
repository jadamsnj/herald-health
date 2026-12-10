// Companion app wording in English and Spanish. flow.mjs keeps English messages (tests match on them);
// the screen shows them through say(), which swaps in the Spanish line when the phone is set to Spanish
// or the patient taps "Español".
const ES = {
  'Blood pressure cuff: take a reading, then tap Sync within a minute.':
    'Tensiómetro: tome una lectura y toque Sincronizar antes de un minuto.',
  'Sync blood pressure cuff':
    'Sincronizar tensiómetro',
  'Check what my clinic received':
    'Ver qué recibió mi clínica',
  'Pair this phone first.':
    'Primero conecte este teléfono.',
  'Sharing is stopped for this account.':
    'Se dejó de compartir datos en esta cuenta.',
  'The clinic has received your health data.':
    'La clínica recibió sus datos de salud.',
  'The clinic has not received health data from this phone yet. Keep the phone unlocked on Wi-Fi and check again in an hour.':
    'La clínica todavía no ha recibido datos de salud de este teléfono. Deje el teléfono desbloqueado y con wifi, y vuelva a revisar en una hora.',
  'The clinic has received your blood pressure readings.':
    'La clínica recibió sus lecturas de presión.',
  'The clinic has no blood pressure readings from you yet.':
    'La clínica todavía no tiene lecturas de presión suyas.',
  'Turn on Bluetooth and allow Herald Health to use it.':
    'Encienda el Bluetooth y permita que Herald Health lo use.',
  'No reading found. Take a reading on the cuff, then tap Sync within a minute.':
    'No se encontró ninguna lectura. Tome una lectura con el tensiómetro y toque Sincronizar antes de un minuto.',
  'Cuff reading sent to your clinic.':
    'La lectura del tensiómetro se envió a su clínica.',
  'No cuff found nearby. Put the cuff in pairing mode, keep it close, and try again.':
    'No se encontró un tensiómetro cerca. Póngalo en modo de emparejamiento, manténgalo cerca e intente de nuevo.',
  'Herald Health Companion': 'Herald Health Companion',
  'Enter the code from your private clinic invitation on the phone that holds your health data.':
    'Escriba el código de su invitación privada de la clínica en el teléfono que guarda sus datos de salud.',
  'Clinic pairing code': 'Código de la clínica',
  'Refresh pairing': 'Volver a conectar',
  'Pair this phone': 'Conectar este teléfono',
  'Phone paired. Review your health permissions to start sharing.':
    'Teléfono conectado. Revise los permisos de salud para empezar a compartir.',
  'Share selected heart rate and sleep readings from the last 21 days and future syncs. Manage access in your phone’s health settings.':
    'Comparta las lecturas de presión, pulso y sueño de los últimos 21 días y las que vengan. Puede cambiar el acceso en la configuración de salud de su teléfono.',
  'Review permissions and sync': 'Revisar permisos y sincronizar',
  'Disconnect this phone': 'Desconectar este teléfono',
  'Phone disconnected. Your clinic retains readings already received.':
    'Teléfono desconectado. Su clínica conserva las lecturas que ya recibió.',
  'Your session needs a new pairing code. Open your clinic invitation to get one.':
    'Necesita un código nuevo. Abra la invitación de su clínica para obtenerlo.',
  'Ask your clinic for a Companion build configured for its wearable service.':
    'Pida a su clínica la versión de Companion configurada para su servicio.',
  'Check the connection and try again.': 'Revise la conexión e intente de nuevo.',
  'Check the account and provider, then request a new pairing code.':
    'Revise la cuenta y el servicio, y pida un código nuevo.',
  'Enter the full pairing code from your clinic invitation.': 'Escriba el código completo de su invitación.',
  'Health Connect is unavailable.': 'Health Connect no está disponible.',
  'Open Apple Health permissions and try again.': 'Abra los permisos de Apple Salud e intente de nuevo.',
  'Select Health Connect in Android settings and try again.':
    'Elija Health Connect en la configuración de Android e intente de nuevo.',
  'Sync could not start. Check health permissions and try again.':
    'No se pudo sincronizar. Revise los permisos de salud e intente de nuevo.',
  'Sync stopped. Pair again to finish disconnecting the device account.':
    'Se detuvo la sincronización. Conecte de nuevo para terminar de desconectar la cuenta.',
  'Sync stopped. Renew your pairing and retry disconnecting. You can also remove health permissions in Settings.':
    'Se detuvo la sincronización. Vuelva a conectar e intente desconectar otra vez. También puede quitar los permisos de salud en Configuración.',
  'Sync stopped. Retry disconnecting to finish revoking the phone session.':
    'Se detuvo la sincronización. Intente desconectar otra vez para terminar.',
  'Sync stopped. The service could not renew the device session.':
    'Se detuvo la sincronización. El servicio no pudo renovar la sesión del teléfono.',
  'The clinic did not issue a device token. Request a new pairing code.':
    'La clínica no envió la clave del teléfono. Pida un código nuevo.',
  'The health service is unavailable on this phone. Check your device settings.':
    'El servicio de salud no está disponible en este teléfono. Revise la configuración.',
  'The pairing details do not match this phone’s clinic.': 'Los datos no coinciden con la clínica de este teléfono.',
  'The wearable service is temporarily unavailable. Try again.':
    'El servicio no está disponible por ahora. Intente de nuevo.',
  'This build needs the clinic’s HTTPS service addresses.': 'Esta versión necesita las direcciones seguras de la clínica.',
  'Sync requested. Your clinic will show the date of the first reading it receives.':
    'Sincronización solicitada. Su clínica verá la fecha de la primera lectura que reciba.',
  'Sync requested for available permissions. Check Health Connect to review what you shared.':
    'Sincronización solicitada con los permisos disponibles. Revise Health Connect para ver qué compartió.',
  'Español': 'English',
};

export function deviceLanguage(locale) {
  try {
    const value = locale || Intl.DateTimeFormat().resolvedOptions().locale || 'en';
    return value.toLowerCase().startsWith('es') ? 'es' : 'en';
  } catch {
    return 'en';
  }
}

export function say(text, lang) {
  if (lang !== 'es' || !text) return text;
  return ES[text] || text;
}

export const SPANISH_LINES = ES;
