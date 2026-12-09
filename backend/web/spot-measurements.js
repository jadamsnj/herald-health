function observedTime(value) {
  // Keep the offset supplied by the source even when the browser uses a different zone.
  return value.replace('T', ' ').replace(/\.\d+(?=Z|[+-])/, '')
    .replace(/Z$/, ' UTC').replace(/([+-]\d\d:\d\d)$/, ' UTC$1');
}

export async function showSpotMeasurements(patient, date, { openDialog, dialogBody, request, escapeHtml }) {
  const { signal } = openDialog('Spot measurements', patient.full_name, '<p role="status">Loading measurements…</p>');
  const endpoint = '/api/v1/doctor/patients/' + encodeURIComponent(patient.patient_id) + '/spot-observations';
  const limit = 25;
  let offset = 0;
  dialogBody.innerHTML = `<p class="status-message">Clinic report date · ${escapeHtml(date)}</p>
    <div class="spot-list"></div><p class="status-message" role="status">Loading measurements…</p>
    <button class="button" type="button" hidden>Load more measurements</button>`;
  const list = dialogBody.querySelector('.spot-list');
  const status = dialogBody.querySelector('[role=status]');
  const more = dialogBody.querySelector('button');
  async function load() {
    more.disabled = true;
    status.textContent = 'Loading measurements…';
    try {
      const query = new URLSearchParams({ since: date, as_of: date, limit, offset });
      const { observations, has_more } = await request(endpoint + '?' + query, { signal });
      if (signal.aborted) return;
      for (const row of observations) {
        const pressure = row.kind === 'blood_pressure';
        const value = pressure ? row.systolic + '/' + row.diastolic : row.weight;
        const entries = [
          ['Measured', observedTime(row.measured_at)],
          ['Received', observedTime(row.received_at)],
          ['Origin', row.origin === 'open_wearables' ? 'Open Wearables' : 'Direct submission'],
          ['Provider', row.source.provider],
          ['Recording app', row.source.writer],
          ['Device model', row.source.device_model],
          ['Device type', row.source.device_type],
          ['Source identifier', row.source.device_key],
          ['Reported quality', row.quality || 'Unknown'],
        ];
        const fields = entries.filter(([, content]) => content != null)
          .map(([name, content]) => `<div><dt>${name}</dt><dd>${escapeHtml(content)}</dd></div>`).join('');
        list.insertAdjacentHTML('beforeend', `<article class="spot-reading">
          <h3>${pressure ? 'Blood pressure' : 'Weight'}</h3>
          <p class="spot-value">${escapeHtml(value)} <small>${escapeHtml(row.unit)}</small></p>
          <dl>${fields}</dl></article>`);
      }
      offset += observations.length;
      status.textContent = offset ? '' : 'No spot measurements recorded for this date.';
      more.hidden = !has_more;
      more.textContent = 'Load more measurements';
    } catch (error) {
      if (signal.aborted) return;
      status.textContent = error.message;
      more.textContent = 'Retry loading measurements';
      more.hidden = false;
    } finally {
      more.disabled = false;
    }
  }
  more.onclick = load;
  await load();
}
