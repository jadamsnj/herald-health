import React, {useEffect, useState} from 'react';
import {Platform, ScrollView, Text, TextInput, Pressable, StyleSheet} from 'react-native';
import SDK, {OWLogLevel} from 'open-wearables';
import {httpsOrigin, pairPhone, startSharing, disconnect} from './flow.mjs';
import {clearCompanionToken, storeCompanionToken} from './companionToken';

const clinic = process.env.EXPO_PUBLIC_WINSLOW_URL;
const origin = process.env.EXPO_PUBLIC_OPEN_WEARABLES_URL;
const platform = Platform.OS;
const hub = platform === 'ios' ? 'Apple Health' : 'Health Connect';

export default function App() {
  const [ready, setReady] = useState(false);
  const [paired, setPaired] = useState(false);
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState('');
  const [message, setMessage] = useState('');
  useEffect(() => {
    let subscription;
    try {
      httpsOrigin(clinic);
      SDK.configure(httpsOrigin(origin));
      SDK.setLogLevel(OWLogLevel.None);
      setPaired(Boolean(SDK.getStoredCredentials().userId));
      setReady(true);
      subscription = SDK.addListener('onAuthError', () => setMessage('Your session needs a new pairing code. Open your clinic invitation to get one.'));
    } catch {
      setMessage('Ask your clinic for a Companion build configured for its wearable service.');
    }
    return () => subscription?.remove();
  }, []);

  async function run(action) {
    setBusy(true);
    try { setMessage(await action()); }
    catch (e) { setMessage(e.message || 'Check the connection and try again.'); }
    finally { setPaired(Boolean(SDK.getStoredCredentials().userId)); setBusy(false); }
  }
  function button(label, action) {
    return <Pressable accessibilityRole="button" accessibilityState={{disabled:busy || !ready}}
      disabled={busy || !ready} style={[styles.button, (busy || !ready) && {opacity:0.5}]}
      onPress={() => run(action)}><Text style={styles.buttonText}>{label}</Text></Pressable>;
  }
  return <ScrollView contentContainerStyle={styles.page} keyboardShouldPersistTaps="handled">
    <Text style={styles.brand}>Herald Health Companion</Text>
    <Text accessibilityRole="header" style={styles.title}>{hub}</Text>
    <Text style={styles.copy}>Enter the code from your private clinic invitation on the phone that holds your health data.</Text>
    <Text style={styles.label}>Clinic pairing code</Text>
    <TextInput value={code} onChangeText={setCode} accessibilityLabel="Clinic pairing code"
      autoCapitalize="characters" autoCorrect={false} maxLength={40} style={styles.input}/>
    {button(paired ? 'Refresh pairing' : 'Pair this phone', async () => {
      await pairPhone({sdk:SDK, platform, code, clinic, origin, storeCompanionToken});
      setCode('');
      return 'Phone paired. Review your health permissions to start sharing.';
    })}
    {paired && <>
      <Text style={styles.copy}>Share selected heart rate and sleep readings from the last 21 days and future syncs. Manage access in your phone’s health settings.</Text>
      {button('Review permissions and sync', () => startSharing(SDK, platform))}
      {button('Disconnect this phone', async () => {
        try { await disconnect(SDK, origin, platform); }
        finally { await clearCompanionToken(); }
        return 'Phone disconnected. Your clinic retains readings already received.';
      })}
    </>}
    <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.copy}>{message}</Text>
  </ScrollView>;
}
const styles = StyleSheet.create({
  page:{paddingHorizontal:24,paddingTop:68,paddingBottom:48,flexGrow:1,backgroundColor:'#f6f5ef'},
  brand:{fontSize:17,fontWeight:'600',color:'#284b49'},title:{fontSize:34,color:'#162e35',marginTop:28},
  copy:{fontSize:17,lineHeight:25,color:'#26434c',marginVertical:14},
  label:{fontSize:15,fontWeight:'600',color:'#162e35',marginTop:12},
  input:{marginVertical:8,padding:14,borderWidth:1,borderColor:'#6a8385',backgroundColor:'white',fontSize:16,color:'#162e35'},
  button:{minHeight:48,justifyContent:'center',backgroundColor:'#214451',marginTop:10,padding:12},
  buttonText:{fontSize:16,fontWeight:'600',color:'white',textAlign:'center'}
});
