import assert from 'node:assert/strict';
import test from 'node:test';
import {HEALTH_TYPES, pairPhone, startSharing, disconnect} from './flow.mjs';

const origin = 'https://ow.example', clinic = 'https://clinic.example', code = 'ABCD'.repeat(6);
const userId = '85f40b53-a65a-401b-82b7-b751dbe903c4';
function fixture() {
  const calls = [];
  const creds = {userId:null, accessToken:'test-access', refreshToken:'test-refresh'};
  const sdk = {
    getAvailableProviders: () => ['apple','google'].map(id=>({id,isAvailable:true})),
    getStoredCredentials: () => creds,
    signIn: async (id,...rest) => {creds.userId=id;calls.push(['signIn',...rest]);},
    updateTokens: (a,r) => {creds.accessToken=a;creds.refreshToken=r;calls.push(['renew']);},
    setProvider: id => {calls.push(['select',id]);return id==='google';},
    requestAuthorization: async types => {calls.push(['permissions',...types]);return false;},
    startBackgroundSync: async days => {calls.push(['start',days]);return true;},
    stopBackgroundSync: async () => calls.push(['stop']),
    signOut: async () => calls.push(['signOut'])
  };
  return {sdk,calls,creds};
}
const grant = provider => ({origin,userId,provider,accessToken:'test-a',refreshToken:'test-r'});
const ok = value => ({ok:true,status:200,json:async()=>value});

test('pairs through a fixed clinic origin, asks for permission separately, and renews the same account',async()=>{
  const {sdk,calls}=fixture();
  const request = async(url,opts)=>{
    assert.equal(url,clinic+'/api/v1/mobile/exchange');
    assert.equal(JSON.parse(opts.body).provider,'health_connect');
    return ok(grant('health_connect'));
  };
  const input={sdk,origin,clinic,platform:'android',code,request};
  await pairPhone(input);
  assert.deepEqual(calls,[['signIn','test-a','test-r',null],['select','google']]);
  assert.match(await startSharing(sdk,'android'), /available permissions/);
  assert.deepEqual(calls.slice(-2),[['permissions',...HEALTH_TYPES],['start',21]]);
  assert.ok(HEALTH_TYPES.includes('bloodPressureSystolic') && HEALTH_TYPES.includes('bodyMass'));
  await pairPhone(input);
  assert.equal(calls.filter(([k])=>k==='signIn').length,1);
  assert.deepEqual(calls.at(-2),['renew']);
});
test('rejects mismatched user or service and refuses unavailable devices before redeeming',async()=>{
  const {sdk,creds,calls}=fixture();
  const input={sdk,origin,clinic,platform:'ios',code};
  creds.userId='different';
  await assert.rejects(pairPhone({...input,request:async()=>ok(grant('apple'))}),/do not match/);
  creds.userId=null;
  await assert.rejects(pairPhone({...input,request:async()=>ok({...grant('apple'),origin:'https://wrong.example'})}),/do not match/);
  sdk.getAvailableProviders=()=>[];
  await assert.rejects(pairPhone({...input,request:()=>assert.fail()}),/unavailable/);
  assert.deepEqual(calls,[]);
});
test('iOS cannot start sync when the permission dialog failed',async()=>{
  const {sdk,calls}=fixture();
  await assert.rejects(startSharing(sdk,'ios'),/permissions/);
  assert.equal(calls.length,1);
});
test('disconnect stops local sync first, renews an expired access token, and revokes the rotated token',async()=>{
  const {sdk,creds,calls}=fixture();
  creds.userId=userId;
  const paths=[];
  const request=async(url,opts)=>{
    paths.push(url);
    if(paths.length===1) return {ok:false,status:401};
    if(url.endsWith('/refresh')) return ok({access_token:'new-a',refresh_token:'new-r'});
    if(url.endsWith('/revoke')) assert.equal(JSON.parse(opts.body).refresh_token,'new-r');
    return ok({});
  };
  await disconnect(sdk,origin,'ios',request);
  assert.deepEqual(calls,[['stop'],['renew'],['signOut']]);
  assert.equal(paths[0],paths[2]);
  assert.ok(paths[0].endsWith('/connections/apple'));
  assert.ok(paths[3].endsWith('/token/revoke'));
});
test('a service failure keeps credentials available for retry',async()=>{
  const {sdk,creds,calls}=fixture(); creds.userId=userId;
  await assert.rejects(disconnect(sdk,origin,'android',async()=>({ok:false,status:503})),/retry/);
  assert.deepEqual(calls,[['stop']]);
});
test('requests and stores a Companion token for Bluetooth uploads only when storage is supplied',async()=>{
  const {sdk}=fixture();
  const bodies=[];
  const saved=[];
  const request=async(url,opts)=>{bodies.push(JSON.parse(opts.body));return ok({...grant('apple'),companionToken:'herald-device-token'});};
  await pairPhone({sdk,origin,clinic,platform:'ios',code,request});
  assert.equal(bodies[0].include_companion_token,false);
  await pairPhone({sdk,origin,clinic,platform:'ios',code,request,storeCompanionToken:async t=>saved.push(t)});
  assert.equal(bodies[1].include_companion_token,true);
  assert.deepEqual(saved,['herald-device-token']);
  const missing=async()=>ok(grant('apple'));
  await assert.rejects(pairPhone({sdk,origin,clinic,platform:'ios',code,request:missing,storeCompanionToken:async()=>{}}),/device token/);
});
