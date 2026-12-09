// These groups describe review work on the selected date. The backend supplies clinical tiers.
export function isFlagged(patient) {
  return ['ACTION_REQUIRED', 'WATCH_LIST'].includes(patient.tier);
}

export function isPending(patient) {
  return isFlagged(patient) && patient.call_status !== 'COMPLETED';
}

export function hasDataGap(patient) {
  return ['MISSING_SYNC', 'INSUFFICIENT_DATA', 'UNSCORED'].includes(patient.tier);
}

export function inQueue(patient, filter) {
  if (filter === 'all') return true;
  if (filter === 'outreach') return isPending(patient);
  if (filter === 'gaps') return hasDataGap(patient);
  return patient.tier === filter;
}

// Retain the calendar positions of null readings and start a new path after a gap.
export function trendGeometry(values, width, height, baseline) {
  const series = values ?? [];
  const available = series.filter(Number.isFinite);
  if (!available.length) return null;
  const range = Number.isFinite(baseline) ? [...available, baseline] : available;
  const low = Math.min(...range);
  const high = Math.max(...range);
  const y = (v) => high === low ? height / 2 : height - 5 - (v - low) * (height - 10) / (high - low);
  const groups = [];
  let group;
  series.forEach((v, i) => {
    if (!Number.isFinite(v)) {
      group = null;
      return;
    }
    if (!group) {
      group = [];
      groups.push(group);
    }
    const x = series.length === 1 ? width / 2 : 4 + i * (width - 8) / (series.length - 1);
    group.push([x, y(v)]);
  });
  return {groups, high, low, count: available.length, baselineY: Number.isFinite(baseline) ? y(baseline) : null};
}
