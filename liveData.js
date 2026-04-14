const FALLBACK = {
  NIFTY: { symbol: 'NIFTY', market: 'Index', timeframe: '15m', price: 22480, trend: 'BULLISH', pattern: 'BREAKOUT', levelAligned: true, momentumAligned: true, volumeAligned: true, structureClean: true, volatilityAcceptable: true, entry: 22480, stopLoss: 22410, target: 22620 },
  BANKNIFTY: { symbol: 'BANKNIFTY', market: 'Index', timeframe: '15m', price: 48620, trend: 'BULLISH', pattern: 'FLAG', levelAligned: true, momentumAligned: true, volumeAligned: false, structureClean: true, volatilityAcceptable: true, entry: 48620, stopLoss: 48480, target: 48980 },
  RELIANCE: { symbol: 'RELIANCE', market: 'Stock', timeframe: '15m', price: 2960, trend: 'BULLISH', pattern: 'PULLBACK', levelAligned: true, momentumAligned: true, volumeAligned: true, structureClean: true, volatilityAcceptable: true, entry: 2960, stopLoss: 2928, target: 3028 },
  HDFCBANK: { symbol: 'HDFCBANK', market: 'Stock', timeframe: '15m', price: 1518, trend: 'BEARISH', pattern: 'BREAKDOWN', levelAligned: true, momentumAligned: true, volumeAligned: true, structureClean: false, volatilityAcceptable: true, entry: 1518, stopLoss: 1532, target: 1490 },
  ICICIBANK: { symbol: 'ICICIBANK', market: 'Stock', timeframe: '15m', price: 1246, trend: 'BULLISH', pattern: 'TRIANGLE_BREAKOUT', levelAligned: true, momentumAligned: false, volumeAligned: true, structureClean: true, volatilityAcceptable: true, entry: 1246, stopLoss: 1228, target: 1278 }
};

function inferPatternFromMove(changePct) {
  if (changePct >= 1.2) return { trend: 'BULLISH', pattern: 'BREAKOUT' };
  if (changePct >= 0.4) return { trend: 'BULLISH', pattern: 'PULLBACK' };
  if (changePct <= -1.2) return { trend: 'BEARISH', pattern: 'BREAKDOWN' };
  if (changePct <= -0.4) return { trend: 'BEARISH', pattern: 'TRIANGLE_BREAKDOWN' };
  return { trend: 'NEUTRAL', pattern: 'RANGE' };
}

export async function fetchLiveSymbol(symbol) {
  const apiKey = process.env.ALPHA_VANTAGE_API_KEY;
  const fallback = FALLBACK[symbol] || {
    symbol,
    market: 'Stock', timeframe: '15m', price: 0,
    trend: 'NEUTRAL', pattern: 'NONE', levelAligned: false, momentumAligned: false,
    volumeAligned: false, structureClean: false, volatilityAcceptable: false,
    entry: 0, stopLoss: 0, target: 0
  };

  if (!apiKey) return { ...fallback, dataSource: 'fallback' };

  try {
    const url = `https://www.alphavantage.co/query?function=GLOBAL_QUOTE&symbol=${encodeURIComponent(symbol)}&apikey=${encodeURIComponent(apiKey)}`;
    const response = await fetch(url);
    const data = await response.json();
    const quote = data['Global Quote'];
    if (!quote || !quote['05. price']) return { ...fallback, dataSource: 'fallback' };

    const price = Number(quote['05. price']);
    const changePct = Number(String(quote['10. change percent'] || '0').replace('%', ''));
    const inferred = inferPatternFromMove(changePct);
    const distance = Math.max(price * 0.006, 1);

    return {
      symbol,
      market: ['NIFTY', 'BANKNIFTY', 'FINNIFTY'].includes(symbol) ? 'Index' : 'Stock',
      timeframe: '15m',
      price,
      trend: inferred.trend,
      pattern: inferred.pattern,
      levelAligned: Math.abs(changePct) >= 0.25,
      momentumAligned: Math.abs(changePct) >= 0.35,
      volumeAligned: Math.abs(changePct) >= 0.5,
      structureClean: Math.abs(changePct) >= 0.4,
      volatilityAcceptable: Math.abs(changePct) <= 3.5,
      entry: price,
      stopLoss: inferred.trend === 'BEARISH' ? price + distance : price - distance,
      target: inferred.trend === 'BEARISH' ? price - distance * 2 : price + distance * 2,
      dataSource: 'alpha_vantage',
    };
  } catch {
    return { ...fallback, dataSource: 'fallback' };
  }
}

export async function fetchUniverse(symbols) {
  const results = [];
  for (const symbol of symbols) {
    results.push(await fetchLiveSymbol(symbol));
  }
  return results;
}
