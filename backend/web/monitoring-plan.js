const metrics = {
  resting_hr: 'Resting heart rate', hrv: 'Heart rate variability',
  respiratory_rate: 'Respiratory rate', oxygen_saturation: 'Oxygen saturation',
  sleep: 'Sleep duration', steps: 'Steps',
};

export async function showMonitoringPlan(patient, state, { openDialog, dialogBody, request, escapeHtml }) {
  const { signal } = openDialog('Monitoring plan', patient.full_name, '<p role="status">Loading plan…</p>');
  const endpoint = '/api/v1/doctor/patients/' + encodeURIComponent(patient.patient_id) + '/monitoring-plan';
  const reportDate = state.date;
  const describe = plan => plan.metrics.map(key => metrics[key]).join(', ');
  async function load() {
    const data = await request(endpoint + '?as_of=' + encodeURIComponent(reportDate), { signal });
    if (signal.aborted) return;
    const current = data.effective;
    const latest = data.history[0];
    const canEdit = !latest || latest.owner_id === state.config.clinician_id;
    const effectiveDate = latest && latest.effective_date > reportDate ? latest.effective_date : reportDate;
    dialogBody.innerHTML = `<p><strong>Plan on ${escapeHtml(reportDate)}</strong></p>
      <p>${current ? `Revision ${current.revision} · ${current.cadence} review · ${describe(current)} · Owner ${escapeHtml(current.owner_name)}` : 'No plan effective on this date.'}</p>
      <h3>Revision history</h3>
      <ol>${data.history.map(plan => `<li><strong>Revision ${plan.revision}</strong> · Effective ${plan.effective_date} · ${plan.cadence} review
        <br>${describe(plan)}<br>Recorded by ${escapeHtml(plan.owner_name)} on ${escapeHtml(new Date(plan.recorded_at).toLocaleString())}</li>`).join('')}</ol>
      ${canEdit ? `<form class="dialog-form"><h3>${latest ? 'Revise plan' : 'Create plan'}</h3>
        <label class="field">Review cadence<select name="cadence">${['daily', 'weekly', 'monthly'].map(key =>
          `<option value="${key}" ${latest?.cadence === key ? 'selected' : ''}>${key[0].toUpperCase() + key.slice(1)}</option>`).join('')}</select></label>
        <label class="field">Effective date<input type="date" name="effective" required value="${effectiveDate}" min="${latest?.effective_date || ''}"></label>
        <fieldset><legend>Monitored metrics</legend>${Object.entries(metrics).map(([key, label]) =>
          `<div><label><input type="checkbox" name="metric" value="${key}" ${latest?.metrics.includes(key) ? 'checked' : ''}> ${label}</label></div>`).join('')}</fieldset>
        <p>Plan owner · ${escapeHtml(state.config.clinician_name)}</p><p role="alert"></p>
        <button type="submit" class="button action">Save revision</button></form>` : ''}`;
    const form = dialogBody.querySelector('form');
    form?.addEventListener('submit', async event => {
      event.preventDefault();
      const fields = new FormData(form);
      const choices = fields.getAll('metric');
      const alert = form.querySelector('[role=alert]');
      if (!choices.length) { alert.textContent = 'Select at least one metric.'; return; }
      const button = form.querySelector('button');
      button.disabled = true;
      try {
        await request(endpoint, { method: 'POST', signal, body: { expected_revision: latest?.revision || 0,
          cadence: fields.get('cadence'), effective_date: fields.get('effective'), metrics: choices } });
        await load();
      } catch (error) {
        if (!signal.aborted) { alert.textContent = error.message; button.disabled = false; }
      }
    });
  }
  try { await load(); } catch (error) { if (!signal.aborted) dialogBody.textContent = error.message; }
}
