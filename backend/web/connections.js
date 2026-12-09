function showDeviceConnections(container, rows, showPatient, selectSource) {
  container.replaceChildren();
  if (!rows.length) {
    container.textContent = showPatient ? 'No patient device connections recorded yet.' : 'No device connection recorded yet.';
    return;
  }
  for (const row of rows) {
    const item = document.createElement('div');
    item.className = 'run';
    const title = document.createElement('strong');
    const provider = row.provider.charAt(0).toUpperCase() + row.provider.slice(1);
    title.textContent = showPatient ? row.patient + ' · ' + provider : provider;
    const state = document.createElement('p');
    state.textContent = row.status + (row.preferred_tomorrow ? ' · Preferred for tomorrow’s rounds' : '');
    item.append(title, state);
    if (row.latest_day) {
      const date = document.createElement('small');
      date.textContent = 'Latest reading · ' + row.latest_day;
      item.append(date);
    }
    if (row.checked_at) {
      const checked = document.createElement('p');
      checked.className = 'subtle';
      checked.textContent = 'Access checked ' + new Date(row.checked_at).toLocaleString();
      item.append(checked);
    }
    if (selectSource && rows.some(other => other.patient_id === row.patient_id && other.provider !== row.provider && other.can_import) && row.can_import && !row.preferred_tomorrow) {
      const action = document.createElement('button');
      action.type = 'button';
      action.className = 'secondary';
      action.textContent = 'Prefer ' + provider + ' from tomorrow';
      action.onclick = () => selectSource(action, row);
      item.append(action);
    }
    container.append(item);
  }
}

const connectionLabels = {
  active: 'Connected', pending: 'Sign-in pending', expired: 'Reconnect required',
  revoked: 'Disconnected', sharing_stopped: 'Sharing stopped', unknown: 'Unknown',
};

const freshnessLabels = {
  current: 'Recent measurement',
  delayed: 'Measurement delayed · latest reading is older than yesterday',
  awaiting_reading: 'Awaiting first dated reading',
  future_date: 'Future-dated measurement',
};

const syncLabels = {
  current: 'Recent', delayed: 'Delayed · last provider sync is older than yesterday',
  future_date: 'Check future sync date', unknown: 'Unknown',
};

function sourceNode(tag, content, className) {
  const node = document.createElement(tag);
  node.textContent = content;
  if (className) node.className = className;
  return node;
}

function sourceTime(value) {
  return value ? new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium', timeStyle: 'long', timeZone: 'UTC',
  }).format(new Date(value)) : 'Unknown';
}

function renderSourceMonitoring(rows, asOf) {
  const list = document.querySelector('#source-monitoring');
  const filter = document.querySelector('#source-patient');
  document.querySelector('#source-date').textContent = 'Measurement freshness through ' + asOf + ' · Clinic local date';
  function render() {
    list.replaceChildren();
    const selected = rows.filter(row => !filter?.value || row.patient_id === filter.value);
    if (!selected.length) {
      list.textContent = 'No device sources recorded.';
      return;
    }
    for (const row of selected) {
      const card = document.createElement('article');
      card.className = 'source-card';
      const names = { whoop: 'WHOOP', garmin: 'Garmin', apple: 'Apple Health', health_connect: 'Health Connect' };
      const provider = names[row.provider] || row.provider;
      const title = [filter && row.patient, provider, row.device_model || row.writer || row.device_key].filter(Boolean).join(' · ');
      card.append(sourceNode('h3', title), sourceNode('p', freshnessLabels[row.freshness] || 'Measurement date unknown'));
      if (row.future_measurement_day) {
        card.append(sourceNode('p', 'Check measurement date · source reported ' + row.future_measurement_day, 'warning'));
      }
      const details = document.createElement('details');
      details.append(sourceNode('summary', 'Source details'));
      const facts = document.createElement('dl');
      facts.className = 'source-facts';
      for (const [name, value] of [
        ['Measurement date', row.measurement_day || 'Unknown'],
        ['Last imported', sourceTime(row.received_at)],
        ['Provider sync status', syncLabels[row.provider_sync_freshness] || 'Unknown'],
        ['Provider last synced', sourceTime(row.provider_last_synced_at)],
        ['Data source', row.origin === 'open_wearables' ? 'Open Wearables' : 'Direct'],
        ['Provider access', connectionLabels[row.connection_status] || 'Unknown'],
        ['Access checked', sourceTime(row.connection_checked_at)],
        ['Recording app', row.writer], ['Device type', row.device_type], ['Source identifier', row.device_key],
        ['Battery', row.battery_percent == null ? 'Unknown' : row.battery_percent + '%'],
        ['Wear time', row.wear_time_hours == null ? 'Unknown' : row.wear_time_hours + ' hours'],
        ['Device availability', row.device_available == null ? 'Unknown' : (row.device_available ? 'Available' : 'Unavailable')],
      ]) {
        if (value == null || value === '') continue;
        const pair = document.createElement('div');
        pair.append(sourceNode('dt', name), sourceNode('dd', value));
        facts.append(pair);
      }
      details.append(facts);
      card.append(details);
      list.append(card);
    }
  }
  if (filter) {
    const previous = filter.value;
    const patients = new Map(rows.map(row => [row.patient_id, row.patient]));
    filter.replaceChildren(new Option('All patients', ''));
    for (const [id, name] of patients) filter.add(new Option(name, id));
    if (patients.has(previous)) filter.value = previous;
    filter.onchange = render;
  }
  render();
}
