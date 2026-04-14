export function deriveSide(row) {
  if (['BREAKOUT', 'PULLBACK', 'FLAG', 'TRIANGLE_BREAKOUT'].includes(row.pattern)) {
    return row.trend === 'BULLISH' ? 'LONG' : 'NONE';
  }
  if (['BREAKDOWN', 'TRIANGLE_BREAKDOWN'].includes(row.pattern)) {
    return row.trend === 'BEARISH' ? 'SHORT' : 'NONE';
  }
  return 'NONE';
}

export function calcRR(entry, stopLoss, target) {
  if (!entry || !stopLoss || !target || entry === stopLoss) return null;
  return Math.abs(target - entry) / Math.abs(entry - stopLoss);
}

export function scoreSetup(row, visual) {
  const pattern = row.pattern !== 'RANGE' && row.pattern !== 'NONE' ? 18 : 0;
  const trend = row.trend !== 'NEUTRAL' ? 18 : 0;
  const level = row.levelAligned ? 14 : 0;
  const momentum = row.momentumAligned ? 14 : 0;
  const volume = row.volumeAligned ? 10 : 0;
  const structure = row.structureClean ? 10 : 0;
  const visualScore =
    visual.screenshotProvided &&
    visual.chartReadable &&
    visual.candlesClean &&
    visual.zoneRespected &&
    visual.invalidationClear
      ? 10
      : 0;
  const volatility = row.volatilityAcceptable ? 6 : 0;

  return {
    pattern,
    trend,
    level,
    momentum,
    volume,
    structure,
    visual: visualScore,
    volatility,
    total: pattern + trend + level + momentum + volume + structure + visualScore + volatility,
  };
}

export function evaluateTrade(row, visual, risk) {
  const side = deriveSide(row);
  const rr = calcRR(row.entry, row.stopLoss, row.target);
  const breakdown = scoreSetup(row, visual);
  const reasons = [];
  const warnings = [];
  let blocked = false;

  if (side === 'NONE') {
    blocked = true;
    reasons.push('No valid directional setup.');
  }
  if (!row.levelAligned) {
    blocked = true;
    reasons.push('Key level is not aligned.');
  }
  if (!row.momentumAligned) {
    blocked = true;
    reasons.push('Momentum confirmation is missing.');
  }
  if (!row.structureClean) {
    blocked = true;
    reasons.push('Market structure is not clean.');
  }
  if (!row.volatilityAcceptable) {
    blocked = true;
    reasons.push('Volatility conditions are not acceptable.');
  }
  if (!visual.screenshotProvided) {
    blocked = true;
    reasons.push('Screenshot confirmation is required.');
  }
  if (visual.screenshotProvided && !visual.chartReadable) {
    blocked = true;
    reasons.push('Screenshot is not readable.');
  }
  if (visual.screenshotProvided && !visual.zoneRespected) {
    blocked = true;
    reasons.push('Zone alignment failed on visual confirmation.');
  }
  if (visual.screenshotProvided && !visual.invalidationClear) {
    blocked = true;
    reasons.push('Invalidation point is not clear.');
  }
  if (rr == null) {
    blocked = true;
    reasons.push('Risk-reward could not be calculated.');
  } else if (rr < risk.minRR) {
    blocked = true;
    reasons.push(`Risk-reward is too low (${rr.toFixed(2)} < ${risk.minRR}).`);
  }
  if (!row.volumeAligned) {
    warnings.push('Volume confirmation is missing.');
  }
  if (breakdown.total < risk.minScoreForTrade) {
    reasons.push(`Score is below threshold (${breakdown.total} < ${risk.minScoreForTrade}).`);
  }

  const decision = !blocked && breakdown.total >= risk.minScoreForTrade ? 'TRADE' : 'NO TRADE';
  if (decision === 'TRADE') reasons.push('All hard gates passed and score is above threshold.');

  return { decision, score: breakdown.total, side: decision === 'TRADE' ? side : 'NONE', rr, reasons, warnings, breakdown };
}
