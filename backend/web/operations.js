const $=s=>document.querySelector(s);
async function api(path, body) {
  const response = await fetch('/api/v1/' + path, {
    method: body ? 'POST' : 'GET',
    headers: body ? {'Content-Type': 'application/json'} : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 401) {
    location.assign('/auth/login');
    throw Error('Sign in to continue.');
  }
  const result = await response.json().catch(() => null);
  if (!response.ok || result === null) {
    if (typeof result?.detail === 'string') throw Error(result.detail);
    if (response.status >= 500 || result === null) {
      throw Error('Herald Health is temporarily unavailable. Reload Connections and try again.');
    }
    throw Error('Check the entered patient details.');
  }
  return result;
}
const setNew=()=>{const yes=!$('#patient-select').value;$('#new-patient').hidden=!yes;$('#new-patient').querySelectorAll('input').forEach(i=>{i.required=yes;i.disabled=!yes;});};
$('#patient-select').onchange=setNew;
$('#invite-form').onsubmit=async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;$('#invite-result').hidden=true;$('#invite-status').textContent='Creating private invitation…';try{const f=new FormData(e.currentTarget);const payload=f.get('patient_id')?{patient_id:f.get('patient_id')}:{full_name:f.get('full_name'),age:Number(f.get('age')),phone_e164:f.get('phone_e164')};payload.send_sms=f.get('send_sms')==='on';const r=await api('onboarding/invite',payload);$('#invite-link').value=r.invite_url;$('#invite-result').hidden=false;$('#invite-status').textContent=r.delivery==='queued'?'Invitation queued for SMS. Provider acceptance is tracked under message handoff.':'Private invitation created. Copy and share with the patient.';
 try { showReadiness(await api('operations')); } catch { /* The existing invitation can still be copied. */ }
}catch(e){$('#invite-status').textContent=e.message;}finally{b.disabled=false;}};
$('#copy').onclick=async()=>{try{await navigator.clipboard.writeText($('#invite-link').value);$('#invite-status').textContent='Private link copied.';}catch{$('#invite-link').select();$('#invite-status').textContent='Select and copy the link above.';}};
(async()=>{try{const d=await api('operations');$('#status').textContent=d.auth_mode==='demo'?'Synthetic demo · External delivery is disabled. Use fictional patients only.':'Clinic access is protected by Cognito.';
 showDeviceConnections($('#connections'), d.connections, true, chooseSource);
 renderSourceMonitoring(d.source_monitoring, d.source_monitoring_date);
 const pairs=[['Wearable API',d.wearable_api_configured?'Configured':'Needs connection'],['Patient enrollments',String(d.enrolled_patients)],['Morning clock',d.scheduler_enabled?'Local scheduler enabled':'Local scheduler disabled'],['External messages',d.delivery_enabled?'Enabled':'Disabled']];
 for(const [label,value]of pairs){const block=document.createElement('div');const dt=document.createElement('dt');const dd=document.createElement('dd');dt.textContent=label;dd.textContent=value;block.append(dt,dd);$('#facts').append(block);}
 for(const item of d.schedule){const p=document.createElement('p');p.textContent=item+' · '+d.timezone;$('#schedule').append(p);}
 if(!d.runs.length)$('#runs').textContent='No pipeline runs recorded yet.';
 for(const r of d.runs){const block=document.createElement('div');block.className='run';const title=document.createElement('strong');title.textContent=r.date+' / '+r.phase+' / '+r.status;const p=document.createElement('p');p.textContent=`${r.patients_scored} patients scored · ${r.wearable_patients_synced} wearable syncs · ${r.failures.length} issues`;block.append(title,p);$('#runs').append(block);}
 $('#outbox').textContent=Object.entries(d.outbox).map(([k,v])=>`${k}: ${v}`).join(' · ')||'No messages queued.';
 for(const p of d.patients){const o=document.createElement('option');o.value=p.id;o.textContent=p.name;$('#patient-select').append(o);}
 showReadiness(d);
 $('#create-invite').disabled=false;
 $('#send-sms').disabled=!d.sms_configured;$('#sms-label').textContent=d.sms_configured?'':'(not configured)';
 }catch(e){$('#status').textContent=e.message;}})();

async function chooseSource(button, row) {
  button.disabled = true;
  try {
    const result = await api('operations/preferred-provider', {patient_id: row.patient_id, provider: row.provider});
    const updated = await api('operations');
    showDeviceConnections($('#connections'), updated.connections, true, chooseSource);
    renderSourceMonitoring(updated.source_monitoring, updated.source_monitoring_date);
    showReadiness(updated);
    $('#preference-result').textContent = row.patient + ' · ' + result.provider + ' will be preferred for readings dated ' + result.effective + ' onward.';
  } catch (error) {
    $('#preference-result').textContent = error.message;
  } finally {
    button.disabled = false;
  }
}


function showReadiness(data) {
  const steps = {
    reconnect: ['Reconnect device', 'Ask the patient to reopen their provider connection.'],
    reading_delayed: ['Reading delayed', 'Check the device or source sync with the patient.'],
    awaiting_reading: ['Waiting for first reading', 'Confirm the device has synced after wear.'],
    link_in_progress: ['Provider sign-in started', 'Ask the patient to finish sign-in.'],
    choose_device: ['Device not linked', 'Ask the patient to choose a device in their portal.'],
    awaiting_consent: ['Invitation outstanding', 'Follow up on the existing invitation.'],
    invite_needed: ['Needs invitation', 'Create a private invitation.'],
    sharing_stopped: ['Sharing stopped', 'Confirm the patient wants to resume before inviting again.'],
    readings_current: ['Recent readings', 'Review in morning rounds.'],
  };
  const filter = $('#readiness-filter');
  $('#readiness-date').textContent = 'Readings through ' + data.readiness_date + ' · Clinic local date';
  filter.disabled = false;
  const ordered = data.readiness.slice().sort((a, b) =>
    Object.keys(steps).indexOf(a.status) - Object.keys(steps).indexOf(b.status)
      || a.patient.localeCompare(b.patient));
  function render() {
    const rows = ordered.filter(row => filter.value === 'all' || row.status === filter.value ||
      (filter.value === 'follow_up' && !['readings_current', 'sharing_stopped'].includes(row.status)));
    const table = $('#readiness-table');
    const body = $('#readiness-rows');
    const fragment = document.createDocumentFragment();
    for (const row of rows) {
      const line = document.createElement('tr');
      const name = document.createElement('th');
      name.scope = 'row';
      name.textContent = row.patient;
      const state = document.createElement('td');
      const [label, instruction] = steps[row.status];
      state.textContent = label;
      if (row.latest_chart_day) {
        const day = document.createElement('small');
        day.textContent = 'Latest in chart · ' + row.latest_chart_day;
        state.append(day);
      }
      const action = document.createElement('td');
      action.textContent = instruction;
      if (row.status === 'invite_needed') {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'secondary';
        button.textContent = 'Select patient';
        button.setAttribute('aria-label', 'Select ' + row.patient + ' for an invitation');
        button.onclick = () => {
          const select = $('#patient-select');
          let option = [...select.options].find(item => item.value === row.patient_id);
          if (!option) {
            option = new Option(row.patient, row.patient_id);
            select.add(option);
          }
          select.value = row.patient_id;
          setNew();
          select.focus();
        };
        action.append(button);
      }
      line.append(name, state, action);
      fragment.append(line);
    }
    body.replaceChildren(fragment);
    table.hidden = !rows.length;
    $('#readiness-count').textContent = rows.length
      ? rows.length + ' of ' + ordered.length + ' patients'
      : 'No patients match this view.';
  }
  filter.onchange = render;
  render();
}
