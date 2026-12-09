import React, {useEffect, useState} from 'react';
import {Platform, ScrollView, Text, TextInput, Pressable, StyleSheet} from 'react-native';
import SDK, {OWLogLevel} from 'open-wearables';
import {httpsOrigin, pairPhone, startSharing, disconnect} from './flow.mjs';
import {clearCompanionToken, readCompanionToken, storeCompanionToken} from './companionToken';
import {clinicStatus, syncCuff} from './deviceCheck.mjs';
import {syncBleBloodPressureCuff} from './bleSyncService.mjs';
import {getBleManager, requestBleRuntimePermissions} from './blePermissions';
import {deviceLanguage, say} from './strings.mjs';

const clinic = process.env.EXPO_PUBLIC_WINSLOW_URL;
const origin = process.env.EXPO_PUBLIC_OPEN_WEARABLES_URL;
const platform = Platform.OS;
const hub = platform === 'ios' ? 'Apple Health' : 'Health Connect';

export default function App() {
  const [ready, setReady] = useState(false);
  const [paired, setPaired] = useState(false);
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState('');
  const [message, setMessage] = useState([]);
  const [lang, setLang] = useState(deviceLanguage());
  useEffect(() => {
    let subscription;
    try {
      httpsOrigin(clinic);
      SDK.configure(httpsOrigin(origin));
      SDK.setLogLevel(OWLogLevel.None);
      setPaired(Boolean(SDK.getStoredCredentials().userId));
      setReady(true);
      subscription = SDK.addListener('onAuthError', () => setMessage(['Your session needs a new pairing code. Open your clinic invitation to get one.']));
    } catch {
      setMessage(['Ask your clinic for a Companion build configured for its wearable service.']);
    }
    return () => subscription?.remove();
  }, []);

  async function run(action) {
    setBusy(true);
    try { const result = await action(); setMessage(Array.isArray(result) ? result : [result]); }
    catch (e) { setMessage([e.message || 'Check the connection and try again.']); }
    finally { setPaired(Boolean(SDK.getStoredCredentials().userId)); setBusy(false); }
  }
  function button(label, action) {
    return <Pressable accessibilityRole="button" accessibilityState={{disabled:busy || !ready}}
      disabled={busy || !ready} style={[styles.button, (busy || !ready) && {opacity:0.5}]}
      onPress={() => run(action)}><Text style={styles.buttonText}>{say(label, lang)}</Text></Pressable>;
  }
  return <ScrollView contentContainerStyle={styles.page} keyboardShouldPersistTaps="handled">
    <Pressable accessibilityRole="button" onPress={() => setLang(lang === 'es' ? 'en' : 'es')} style={styles.lang}>
      <Text style={styles.langText}>{say('Español', lang)}</Text></Pressable>
    <Text style={styles.brand}>Herald Health Companion</Text>
    <Text accessibilityRole="header" style={styles.title}>{hub}</Text>
    <Text style={styles.copy}>{say('Enter the code from your private clinic invitation on the phone that holds your health data.', lang)}</Text>
    <Text style={styles.label}>{say('Clinic pairing code', lang)}</Text>
    <TextInput value={code} onChangeText={setCode} accessibilityLabel={say('Clinic pairing code', lang)}
      autoCapitalize="characters" autoCorrect={false} maxLength={40} style={styles.input}/>
    {button(paired ? 'Refresh pairing' : 'Pair this phone', async () => {
      await pairPhone({sdk:SDK, platform, code, clinic, origin, storeCompanionToken});
      setCode('');
      return 'Phone paired. Review your health permissions to start sharing.';
    })}
    {paired && <>
      <Text style={styles.copy}>{say('Share selected heart rate and sleep readings from the last 21 days and future syncs. Manage access in your phone’s health settings.', lang)}</Text>
      {button('Review permissions and sync', () => startSharing(SDK, platform))}
      <Text style={styles.copy}>{say('Blood pressure cuff: take a reading, then tap Sync within a minute.', lang)}</Text>
      {button('Sync blood pressure cuff', async () => syncCuff({sync: syncBleBloodPressureCuff, permissions: requestBleRuntimePermissions,
        token: await readCompanionToken(), clinic, manager: getBleManager()}))}
      {button('Check what my clinic received', async () => clinicStatus({clinic, token: await readCompanionToken()}))}
      {button('Disconnect this phone', async () => {
        try { await disconnect(SDK, origin, platform); }
        finally { await clearCompanionToken(); }
        return 'Phone disconnected. Your clinic retains readings already received.';
      })}
    </>}
    <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.copy}>{message.map(m => say(m, lang)).join('\n')}</Text>
  </ScrollView>;
}
const styles = StyleSheet.create({
  page:{paddingHorizontal:24,paddingTop:68,paddingBottom:48,flexGrow:1,backgroundColor:'#f6f5ef'},
  brand:{fontSize:17,fontWeight:'600',color:'#284b49'},title:{fontSize:34,color:'#162e35',marginTop:28},
  copy:{fontSize:17,lineHeight:25,color:'#26434c',marginVertical:14},
  label:{fontSize:15,fontWeight:'600',color:'#162e35',marginTop:12},
  input:{marginVertical:8,padding:14,borderWidth:1,borderColor:'#6a8385',backgroundColor:'white',fontSize:16,color:'#162e35'},
  button:{minHeight:48,justifyContent:'center',backgroundColor:'#214451',marginTop:10,padding:12},
  lang:{position:'absolute',top:24,right:24,minHeight:44,paddingHorizontal:14,justifyContent:'center',borderWidth:1,borderColor:'#214451'},
  langText:{fontSize:16,fontWeight:'600',color:'#214451'},
  buttonText:{fontSize:16,fontWeight:'600',color:'white',textAlign:'center'}
});
