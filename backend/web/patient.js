const $ = s => document.querySelector(s);
let session;
async function api(path, body) {
  const r = await fetch('/api/v1/' + path, {method: body ? 'POST' : 'GET', credentials:'same-origin', headers: body ? {'Content-Type':'application/json'} : {}, body: body ? JSON.stringify(body) : undefined});
  const data = await r.json().catch(() => null);
  if (!r.ok || data === null) {
    if (typeof data?.detail === 'string') throw new Error(data.detail);
    if (r.status >= 500 || data === null) {
      throw new Error('Herald Health is temporarily unavailable. Please try again.');
    }
    throw new Error('Please check your answers and try again.');
  }
  return data;
}
async function busy(button, target, work) {
  button.disabled = true; target.textContent = '';
  try { await work(); } catch (e) { target.textContent = e.message; }
  finally { button.disabled = false; }
}
async function load() {
  session = await api('patient/session');
  $('#status').textContent = `${session.demo ? 'Synthetic demo · ' : ''}Hello, ${session.first_name}. Your information is shared with ${session.clinic}.`;
  $('#consent').hidden = session.consented; $('#active').hidden = !session.consented;
  $('#consent-text').textContent = session.consent_text;
  $('#today').textContent = session.date;
  $('#already').hidden = !session.checkin_received;
  if (!session.consented) return;
  showDeviceConnections($('#connections'), session.connections, false);
  renderSourceMonitoring(session.source_monitoring, session.source_monitoring_date);
  historyButton(session.connections);
  $('#refresh-link').hidden = !session.wearable_api_configured;
  const container = $('#providers');
  if (!session.wearable_api_configured) {
    container.textContent = 'Your clinic has not connected its wearable service yet. You can still complete a check-in.';
    return;
  }
  container.replaceChildren();
  try {
    const choices = await api('patient/providers');
    container.className = 'provider-buttons';
    if (!choices.length) container.textContent = 'Your clinic has not enabled any cloud-connected devices yet.';
    $('#mobile-note').hidden = choices.some(choice => choice.lane === 'mobile_hub');
    for (const choice of choices) {
      const button = document.createElement('button'); button.type='button'; button.textContent='Connect ' + choice.name;
      button.onclick=()=>busy(button,$('#device-status'),async()=>{
        if (choice.lane === 'mobile_hub') {
          $('#pairing').hidden = true;
          $('#pair-code').value = '';
          const result = await api('patient/mobile-pairing', {provider:choice.id});
          $('#pair-code').value = result.code.match(/.{4}/g).join('-');
          $('#pairing').hidden = false;
          $('#pair-expiry').textContent = 'Expires at ' + new Date(result.expires_at).toLocaleTimeString([], {hour:'numeric', minute:'2-digit'}) + '.';
          $('#pair-code').focus();
          return;
        }
        const result=await api('patient/device-link',{provider:choice.id});
        location.assign(result.authorization_url);
      });container.append(button);
    }
  } catch(e) {container.textContent=e.message;}
}
for (const [key,label,low,high] of [['energy','Energy','Very low','Very high'],['soreness','Soreness','None','Severe'],['stress','Stress','Very low','Very high']]) {
  const field=document.createElement('fieldset');
  field.innerHTML=`<legend>${label}</legend><div class="scale">${[1,2,3,4,5].map(n=>`<label><input type="radio" name="${key}_rating" value="${n}" required aria-label="${label}: ${n} out of 5"><span>${n}</span></label>`).join('')}</div><div class="endpoints"><span>${low}</span><span>${high}</span></div>`;
  $('#ratings').append(field);
}
$('#consent-form').onsubmit=e=>{e.preventDefault();busy(e.submitter,$('#status'),async()=>{await api('patient/consent',{accepted:true,version:session.consent_version});await load();});};
$('#checkin-form').onsubmit=e=>{e.preventDefault();const f=new FormData(e.currentTarget);busy(e.submitter,$('#checkin-status'),async()=>{
  await api('patient/check-in',{energy_rating:Number(f.get('energy_rating')),soreness_rating:Number(f.get('soreness_rating')),stress_rating:Number(f.get('stress_rating')),symptoms:f.getAll('symptoms'),lifestyle_tags:f.getAll('lifestyle_tags'),free_text_note:f.get('free_text_note')||null});
  $('#checkin-status').textContent='Your check-in has been saved for your care team. It is not an emergency message.';$('#already').hidden=false;
});};
$('#revoke').onclick=e=>{if(!confirm('Stop future sharing with this clinic and sign out of this patient session?'))return;busy(e.currentTarget,$('#status'),async()=>{const r=await api('patient/revoke',{});$('#active').hidden=true;$('#pair-code').value='';$('#pairing').hidden=true;$('#status').textContent=r.detail;});};
(async()=>{try{
  const token=new URLSearchParams(location.hash.slice(1)).get('token');
  const returned=new URLSearchParams(location.search).get('status');
  history.replaceState(null,'',location.pathname);
  if(token)await api('onboarding/exchange',{token});
  await load();
  if (returned && session.consented && session.wearable_api_configured) await refreshLink();
}catch(e){$('#status').textContent=e.message;}})();

async function refreshLink() {
  await busy($('#refresh-link'), $('#device-status'), async () => {
    await api("patient/refresh-connections", {});
    await load();
    $('#device-status').textContent = 'Connection status checked.';
  });
}
$('#refresh-link').onclick = refreshLink;

function historyButton(rows) {
  $('#import-history').hidden = !rows.some(row => row.can_import);
}
$('#import-history').onclick = () => busy($('#import-history'), $('#device-status'), async () => {
  const result = await api('patient/import-history', {});
  await load();
  $('#device-status').textContent = result.status === 'complete'
    ? 'Shared readings from ' + result.imported_days + (result.imported_days === 1 ? ' day.' : ' days.')
    : result.status === 'pending' ? 'Your request was saved. Check back after your wearable syncs or try again.'
    : 'No eligible readings were available. Check your device connection.';
});

$('#copy-pairing').onclick = async () => {
  const input = $('#pair-code');
  try {
    await navigator.clipboard.writeText(input.value);
    $('#device-status').textContent = 'Pairing code copied.';
  } catch {
    input.focus();
    input.select();
    $('#device-status').textContent = 'Select and copy the pairing code.';
  }
};
