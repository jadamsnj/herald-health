// Model labor capacity using practice-entered assumptions. No patient data enters this calculation.
export function capacityScenario({annualCost, hourlyValue, hoursPerWeek, weeks}) {
  const entries = [annualCost, hourlyValue, hoursPerWeek, weeks];
  if (entries.some(value => value === '' || !Number.isFinite(Number(value)))) return null;
  const [cost, hourly, hours, workingWeeks] = entries.map(Number);
  if (cost <= 0 || hourly <= 0 || hours < 0 || hours > 168 || workingWeeks <= 0 || workingWeeks > 52) return null;
  const annualValue = hourly * hours * workingWeeks;
  const net = annualValue - cost;
  return {annualValue, net, roi: 100 * net / cost, breakEven: cost / (hourly * workingWeeks)};
}

export function activityPanel(series, total, metric, formatDay) {
  const wearable = metric === 'transmissions';
  const current = series.at(-1)?.[metric] ?? 0;
  const percent = total ? Math.round(100 * current / total) : null;
  const tabs = [['transmissions','Wearables'],['checkins','Check-ins']].map(([key,label]) =>
    `<button type="button" data-activity="${key}" aria-pressed="${key === metric}">${label}</button>`).join('');
  const bars = series.map((row, i) => {
    const count = row[metric];
    const date = formatDay(row.day, true);
    const height = total ? 100 * count / total : 0;
    return `<li class="bar-day ${i === series.length - 1 ? 'current' : ''}" aria-label="${date}, ${count} of ${total} patients">
      <div class="bar-track" aria-hidden="true"><div style="height:${height}%"><b>${count}</b></div></div>
      <span aria-hidden="true">${date}</span></li>`;
  }).join('');
  return `<section class="coverage" aria-label="Monitoring coverage">
    <div class="coverage-top"><h2>Monitoring coverage</h2><div class="metric-switch" aria-label="Coverage measure">${tabs}</div></div>
    <div class="coverage-body"><div class="coverage-reading">
      <div class="coverage-value">${percent ?? '—'}${percent === null ? '' : '<small>%</small>'}</div>
      <p><b>${current} of ${total}</b> active patients<br>${wearable ? 'with 4+ hours of wear' : 'submitted a check-in'}</p>
    </div><div class="coverage-graph"><ol aria-label="Daily counts for the current roster">${bars}</ol></div></div>
    <div class="coverage-foot"><span><i></i>${wearable ? 'Wearable transmissions' : 'Patient check-ins'}</span><span>7 days through ${series.length ? formatDay(series.at(-1).day,true) : '—'}</span></div>
  </section>`;
}
