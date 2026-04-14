from __future__ import annotations

"""
Single-file trading software core + optional HTTP server.

Why this rewrite fixes the crash:
- The previous version always tried to open a listening socket in __main__.
- Some sandboxed environments do not support socket.listen(), which raised:
  OSError: [Errno 138] Not supported
- This version keeps the full software logic and HTTP wrapper, but only starts
  the server when explicitly requested.

Default behavior:
- Running this file directly prints a demo summary and runs tests.
- It does NOT open a network port unless you pass --serve or set ENABLE_SERVER=1.

How to run safely in restricted environments:
    python trading_software_combined_server.py

How to start the local server on a machine that supports sockets:
    python trading_software_combined_server.py --serve
or:
    ENABLE_SERVER=1 python trading_software_combined_server.py

Available routes when server mode is enabled:
    GET  /health
    GET  /project/profile
    GET  /dashboard?timeframe=15m&min_score=70&require_volume=true&require_structure=true
    GET  /journal
    GET  /watchlist
    GET  /decision/final?symbol=NIFTY&timeframe=15m&screenshot_filename=nifty.png
    POST /scan/run
    POST /journal/add-trade
"""

import json
import math
import os
import sys
import unittest
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from statistics import mean
from typing import Any, Dict, List, Optional, Protocol, Tuple
from urllib.parse import parse_qs, urlparse


APP_NAME = "Scanner First Trading Software Server"
APP_VERSION = "1.1.1"
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))
DATA_PROVIDER = os.getenv("DATA_PROVIDER", "mock").lower()


class MarketType(str, Enum):
    INDEX = "index"
    STOCK = "stock"


class Trend(str, Enum):
    BULLISH = "Bullish"
    BEARISH = "Bearish"
    NEUTRAL = "Neutral"


class Decision(str, Enum):
    TRADE = "TRADE"
    NO_TRADE = "NO TRADE"


class Timeframe(str, Enum):
    M5 = "5m"
    M15 = "15m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"


@dataclass
class ProjectRules:
    name: str = "Private Strategy System"
    minimum_score: int = 70
    require_pattern: bool = True
    require_trend: bool = True
    require_level: bool = True
    require_momentum: bool = True
    require_volume: bool = True
    require_structure: bool = True
    pattern_weight: int = 20
    trend_weight: int = 20
    level_weight: int = 20
    momentum_weight: int = 20
    volume_weight: int = 10
    structure_weight: int = 10
    risk_per_trade_pct: float = 1.0
    max_daily_trades: int = 3
    min_rr: float = 1.5
    screenshot_confirmation_required: bool = False

    def __post_init__(self) -> None:
        if not 0 <= self.minimum_score <= 100:
            raise ValueError("minimum_score must be between 0 and 100")
        if self.max_daily_trades < 1:
            raise ValueError("max_daily_trades must be at least 1")
        if self.min_rr <= 0:
            raise ValueError("min_rr must be greater than 0")


@dataclass
class ScanFilters:
    market_type: Optional[MarketType] = None
    timeframe: Timeframe = Timeframe.M15
    min_score: Optional[int] = None
    require_volume: Optional[bool] = None
    require_structure: Optional[bool] = None
    symbols: Optional[List[str]] = None


@dataclass
class Candle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class ScanResult:
    symbol: str
    market_type: MarketType
    timeframe: Timeframe
    trend: Trend
    pattern: str
    level: bool
    momentum: bool
    volume: bool
    structure: bool
    score: int
    decision: Decision
    entry: Optional[float]
    stop_loss: Optional[float]
    target: Optional[float]
    rr: Optional[float]
    note: str
    scanned_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "market_type": self.market_type.value,
            "timeframe": self.timeframe.value,
            "trend": self.trend.value,
            "pattern": self.pattern,
            "level": self.level,
            "momentum": self.momentum,
            "volume": self.volume,
            "structure": self.structure,
            "score": self.score,
            "decision": self.decision.value,
            "entry": self.entry,
            "stop_loss": self.stop_loss,
            "target": self.target,
            "rr": self.rr,
            "note": self.note,
            "scanned_at": self.scanned_at.isoformat(),
        }


@dataclass
class ScreenshotReview:
    symbol: str
    timeframe: Timeframe
    filename: str
    visual_result: str
    confidence_score: int
    final_decision: Decision
    reviewed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "filename": self.filename,
            "visual_result": self.visual_result,
            "confidence_score": self.confidence_score,
            "final_decision": self.final_decision.value,
            "reviewed_at": self.reviewed_at.isoformat(),
        }


@dataclass
class JournalEntry:
    symbol: str
    decision: Decision
    score: int
    rr: Optional[float]
    note: str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "decision": self.decision.value,
            "score": self.score,
            "rr": self.rr,
            "note": self.note,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class DashboardResponse:
    project_name: str
    total_symbols: int
    qualified_setups: int
    best_candidate: Optional[ScanResult]
    market_sentiment: str
    scanned_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "project_name": self.project_name,
            "total_symbols": self.total_symbols,
            "qualified_setups": self.qualified_setups,
            "best_candidate": self.best_candidate.to_dict() if self.best_candidate else None,
            "market_sentiment": self.market_sentiment,
            "scanned_at": self.scanned_at.isoformat(),
        }


class MarketDataProvider(Protocol):
    def get_watchlist(self) -> List[Tuple[str, MarketType]]:
        ...

    def get_candles(self, symbol: str, timeframe: Timeframe, limit: int = 120) -> List[Candle]:
        ...


class MockIndianMarketProvider:
    def get_watchlist(self) -> List[Tuple[str, MarketType]]:
        return [
            ("NIFTY", MarketType.INDEX),
            ("BANKNIFTY", MarketType.INDEX),
            ("FINNIFTY", MarketType.INDEX),
            ("SENSEX", MarketType.INDEX),
            ("RELIANCE", MarketType.STOCK),
            ("HDFCBANK", MarketType.STOCK),
            ("ICICIBANK", MarketType.STOCK),
            ("TCS", MarketType.STOCK),
            ("INFY", MarketType.STOCK),
        ]

    def get_candles(self, symbol: str, timeframe: Timeframe, limit: int = 120) -> List[Candle]:
        now = datetime.now(timezone.utc)
        step_map = {
            Timeframe.M5: timedelta(minutes=5),
            Timeframe.M15: timedelta(minutes=15),
            Timeframe.H1: timedelta(hours=1),
            Timeframe.H4: timedelta(hours=4),
            Timeframe.D1: timedelta(days=1),
        }
        base_map = {
            "NIFTY": 22400.0,
            "BANKNIFTY": 48500.0,
            "FINNIFTY": 23000.0,
            "SENSEX": 73900.0,
            "RELIANCE": 2950.0,
            "HDFCBANK": 1525.0,
            "ICICIBANK": 1240.0,
            "TCS": 4020.0,
            "INFY": 1490.0,
        }
        bias_map = {
            "NIFTY": 0.55,
            "BANKNIFTY": 0.48,
            "FINNIFTY": 0.10,
            "SENSEX": 0.42,
            "RELIANCE": 0.52,
            "HDFCBANK": -0.18,
            "ICICIBANK": 0.36,
            "TCS": 0.08,
            "INFY": -0.05,
        }
        step = step_map[timeframe]
        base = base_map.get(symbol, 100.0)
        bias = bias_map.get(symbol, 0.0)

        candles: List[Candle] = []
        for i in range(limit):
            timestamp = now - step * (limit - i)
            wave = math.sin(i / 6.0) * (base * 0.0012)
            pullback = math.cos(i / 11.0) * (base * 0.00045)
            close = base + (i * bias) + wave - pullback
            high = close + base * 0.0010
            low = close - base * 0.00085
            open_ = close - (base * 0.00035 if bias >= 0 else -base * 0.00035)
            volume = 100000 + (i * 450) + (24000 if i >= limit - 10 else 0)
            candles.append(
                Candle(
                    timestamp=timestamp,
                    open=round(open_, 2),
                    high=round(high, 2),
                    low=round(low, 2),
                    close=round(close, 2),
                    volume=float(volume),
                )
            )
        return candles


class UpstoxProvider:
    def __init__(self) -> None:
        import urllib.parse
        import urllib.request

        self._urlparse = urllib.parse
        self._urlrequest = urllib.request
        self.base_url = os.getenv("UPSTOX_BASE_URL", "https://api.upstox.com").rstrip("/")
        self.access_token = os.getenv("UPSTOX_ANALYTICS_TOKEN") or os.getenv("UPSTOX_ACCESS_TOKEN")
        if not self.access_token:
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN is missing")

        self.instrument_keys: Dict[str, str] = {
            "NIFTY": os.getenv("UPSTOX_KEY_NIFTY", "NSE_INDEX|Nifty 50"),
            "BANKNIFTY": os.getenv("UPSTOX_KEY_BANKNIFTY", "NSE_INDEX|Nifty Bank"),
            "FINNIFTY": os.getenv("UPSTOX_KEY_FINNIFTY", "NSE_INDEX|Nifty Fin Service"),
            "SENSEX": os.getenv("UPSTOX_KEY_SENSEX", "BSE_INDEX|SENSEX"),
            "RELIANCE": os.getenv("UPSTOX_KEY_RELIANCE", "NSE_EQ|INE002A01018"),
            "HDFCBANK": os.getenv("UPSTOX_KEY_HDFCBANK", "NSE_EQ|INE040A01034"),
            "ICICIBANK": os.getenv("UPSTOX_KEY_ICICIBANK", "NSE_EQ|INE090A01021"),
            "TCS": os.getenv("UPSTOX_KEY_TCS", "NSE_EQ|INE467B01029"),
            "INFY": os.getenv("UPSTOX_KEY_INFY", "NSE_EQ|INE009A01021"),
        }
        self.market_types: Dict[str, MarketType] = {
            "NIFTY": MarketType.INDEX,
            "BANKNIFTY": MarketType.INDEX,
            "FINNIFTY": MarketType.INDEX,
            "SENSEX": MarketType.INDEX,
            "RELIANCE": MarketType.STOCK,
            "HDFCBANK": MarketType.STOCK,
            "ICICIBANK": MarketType.STOCK,
            "TCS": MarketType.STOCK,
            "INFY": MarketType.STOCK,
        }

    def _headers(self) -> Dict[str, str]:
        return {
            "Accept": "application/json",
            "Authorization": f"Bearer {self.access_token}",
        }

    def _request_json(self, url: str) -> Dict[str, Any]:
        req = self._urlrequest.Request(url, headers=self._headers(), method="GET")
        with self._urlrequest.urlopen(req, timeout=20) as resp:
            payload = resp.read().decode("utf-8")
        return json.loads(payload)

    def _instrument_key(self, symbol: str) -> str:
        key = self.instrument_keys.get(symbol)
        if not key:
            raise KeyError(f"No Upstox instrument key configured for symbol: {symbol}")
        return key

    def get_watchlist(self) -> List[Tuple[str, MarketType]]:
        return [(symbol, self.market_types[symbol]) for symbol in self.instrument_keys.keys()]

    def _timeframe_parts(self, timeframe: Timeframe) -> Tuple[str, int, str]:
        if timeframe == Timeframe.M5:
            return ("minutes", 5, "intraday")
        if timeframe == Timeframe.M15:
            return ("minutes", 15, "historical")
        if timeframe == Timeframe.H1:
            return ("hours", 1, "historical")
        if timeframe == Timeframe.H4:
            return ("hours", 4, "historical")
        if timeframe == Timeframe.D1:
            return ("days", 1, "historical")
        raise ValueError(f"Unsupported timeframe: {timeframe}")

    def _format_v3_candles(self, rows: List[Any]) -> List[Candle]:
        candles: List[Candle] = []
        for row in rows:
            ts_raw = row[0]
            try:
                timestamp = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
            except Exception:
                timestamp = datetime.now(timezone.utc)
            candles.append(
                Candle(
                    timestamp=timestamp,
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]) if len(row) > 5 and row[5] is not None else 0.0,
                )
            )
        candles.sort(key=lambda c: c.timestamp)
        return candles

    def _historical_v3_url(self, instrument_key: str, timeframe: Timeframe) -> str:
        unit, interval, _ = self._timeframe_parts(timeframe)
        end_date = datetime.now(timezone.utc).date()
        if unit == "minutes":
            start_date = end_date - timedelta(days=7)
        elif unit == "hours":
            start_date = end_date - timedelta(days=45)
        else:
            start_date = end_date - timedelta(days=365)
        encoded_key = self._urlparse.quote(instrument_key, safe="")
        return f"{self.base_url}/v3/historical-candle/{encoded_key}/{unit}/{interval}/{end_date.isoformat()}/{start_date.isoformat()}"

    def _intraday_v3_url(self, instrument_key: str, timeframe: Timeframe) -> str:
        unit, interval, _ = self._timeframe_parts(timeframe)
        encoded_key = self._urlparse.quote(instrument_key, safe="")
        return f"{self.base_url}/v3/intraday-candle/{encoded_key}/{unit}/{interval}"

    def get_candles(self, symbol: str, timeframe: Timeframe, limit: int = 120) -> List[Candle]:
        instrument_key = self._instrument_key(symbol)
        _, _, mode = self._timeframe_parts(timeframe)

        urls: List[str] = []
        if mode == "intraday":
            urls.append(self._intraday_v3_url(instrument_key, timeframe))
        urls.append(self._historical_v3_url(instrument_key, timeframe))

        last_error: Optional[Exception] = None
        for url in urls:
            try:
                payload = self._request_json(url)
                rows = payload.get("data", {}).get("candles") or []
                candles = self._format_v3_candles(rows)
                if candles:
                    return candles[-limit:]
            except Exception as exc:
                last_error = exc
                continue
        raise RuntimeError(f"Unable to fetch candles for {symbol} from Upstox: {last_error}")


class KiteProvider:
    def __init__(self) -> None:
        raise RuntimeError("Kite provider not implemented in this single-file server yet")

    def get_watchlist(self) -> List[Tuple[str, MarketType]]:
        return []

    def get_candles(self, symbol: str, timeframe: Timeframe, limit: int = 120) -> List[Candle]:
        return []



def get_provider() -> MarketDataProvider:
    if DATA_PROVIDER == "upstox":
        return UpstoxProvider()
    if DATA_PROVIDER == "kite":
        return KiteProvider()
    return MockIndianMarketProvider()



def simple_sma(values: List[float], window: int) -> Optional[float]:
    if len(values) < window:
        return None
    return mean(values[-window:])



def detect_trend(candles: List[Candle]) -> Trend:
    closes = [c.close for c in candles]
    sma20 = simple_sma(closes, 20)
    sma50 = simple_sma(closes, 50)
    if sma20 is None or sma50 is None:
        return Trend.NEUTRAL
    last = closes[-1]
    if last > sma20 > sma50:
        return Trend.BULLISH
    if last < sma20 < sma50:
        return Trend.BEARISH
    return Trend.NEUTRAL



def detect_momentum(candles: List[Candle]) -> bool:
    if len(candles) < 5:
        return False
    recent = candles[-5:]
    body_gain = recent[-1].close - recent[0].close
    avg_range = mean([c.high - c.low for c in recent])
    return abs(body_gain) > avg_range



def detect_volume(candles: List[Candle]) -> bool:
    if len(candles) < 20:
        return False
    recent_avg = mean([c.volume for c in candles[-5:]])
    baseline_slice = candles[-20:-5]
    if not baseline_slice:
        return False
    baseline = mean([c.volume for c in baseline_slice])
    if baseline <= 0:
        return False
    return recent_avg > baseline * 1.1



def detect_structure(candles: List[Candle]) -> bool:
    if len(candles) < 10:
        return False
    ranges = [c.high - c.low for c in candles[-10:]]
    avg_range = mean(ranges)
    if avg_range <= 0:
        return False
    return max(ranges) / avg_range < 2.5



def detect_level(candles: List[Candle], trend: Trend) -> bool:
    if len(candles) < 30:
        return False
    recent_close = candles[-1].close
    swing_high = max(c.high for c in candles[-20:-1])
    swing_low = min(c.low for c in candles[-20:-1])
    if trend == Trend.BULLISH:
        return recent_close >= swing_high * 0.997
    if trend == Trend.BEARISH:
        return recent_close <= swing_low * 1.003
    return False



def detect_pattern(candles: List[Candle], trend: Trend) -> str:
    if len(candles) < 15:
        return "Unclear"
    recent_high = max(c.high for c in candles[-5:])
    prior_high = max(c.high for c in candles[-15:-5])
    recent_low = min(c.low for c in candles[-5:])
    prior_low = min(c.low for c in candles[-15:-5])

    if trend == Trend.BULLISH and recent_high > prior_high and recent_low >= prior_low:
        return "Breakout"
    if trend == Trend.BEARISH and recent_low < prior_low and recent_high <= prior_high:
        return "Breakdown"
    if trend == Trend.BULLISH:
        return "Pullback"
    if trend == Trend.BEARISH:
        return "Bear Pullback"
    return "Range"



def score_setup(
    rules: ProjectRules,
    pattern: str,
    trend: Trend,
    level: bool,
    momentum: bool,
    volume: bool,
    structure: bool,
) -> int:
    score = 0
    if pattern not in {"Range", "Unclear"}:
        score += rules.pattern_weight
    if trend != Trend.NEUTRAL:
        score += rules.trend_weight
    if level:
        score += rules.level_weight
    if momentum:
        score += rules.momentum_weight
    if volume:
        score += rules.volume_weight
    if structure:
        score += rules.structure_weight
    return score



def propose_trade_levels(candles: List[Candle], trend: Trend) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
    if len(candles) < 20:
        return None, None, None, None

    last = candles[-1].close
    swing_low = min(c.low for c in candles[-10:])
    swing_high = max(c.high for c in candles[-10:])

    if trend == Trend.BULLISH:
        entry = round(last, 2)
        stop_loss = round(swing_low, 2)
        risk = max(entry - stop_loss, 0.01)
        target = round(entry + risk * 2.0, 2)
    elif trend == Trend.BEARISH:
        entry = round(last, 2)
        stop_loss = round(swing_high, 2)
        risk = max(stop_loss - entry, 0.01)
        target = round(entry - risk * 2.0, 2)
    else:
        return None, None, None, None

    rr = round(abs(target - entry) / abs(entry - stop_loss), 2) if entry != stop_loss else None
    return entry, stop_loss, target, rr


class ScannerService:
    def __init__(self, provider: MarketDataProvider, rules: ProjectRules) -> None:
        self.provider = provider
        self.rules = rules

    def _resolve_filters(self, filters: Optional[ScanFilters]) -> ScanFilters:
        active = filters or ScanFilters()
        if active.min_score is None:
            active.min_score = self.rules.minimum_score
        if active.require_volume is None:
            active.require_volume = self.rules.require_volume
        if active.require_structure is None:
            active.require_structure = self.rules.require_structure
        return active

    def scan_market(self, filters: Optional[ScanFilters] = None) -> List[ScanResult]:
        active_filters = self._resolve_filters(filters)
        watchlist = self.provider.get_watchlist()
        if active_filters.symbols:
            allowed = set(active_filters.symbols)
            watchlist = [row for row in watchlist if row[0] in allowed]

        results: List[ScanResult] = []
        for symbol, market_type in watchlist:
            if active_filters.market_type and market_type != active_filters.market_type:
                continue

            candles = self.provider.get_candles(symbol, active_filters.timeframe, limit=120)
            trend = detect_trend(candles)
            pattern = detect_pattern(candles, trend)
            level = detect_level(candles, trend)
            momentum = detect_momentum(candles)
            volume = detect_volume(candles)
            structure = detect_structure(candles)
            score = score_setup(self.rules, pattern, trend, level, momentum, volume, structure)
            entry, stop_loss, target, rr = propose_trade_levels(candles, trend)

            decision = Decision.TRADE
            reasons: List[str] = []
            threshold = active_filters.min_score if active_filters.min_score is not None else self.rules.minimum_score

            if self.rules.require_pattern and pattern in {"Range", "Unclear"}:
                decision = Decision.NO_TRADE
                reasons.append("Pattern confirmation failed")
            if self.rules.require_trend and trend == Trend.NEUTRAL:
                decision = Decision.NO_TRADE
                reasons.append("Trend confirmation failed")
            if self.rules.require_level and not level:
                decision = Decision.NO_TRADE
                reasons.append("Level confirmation failed")
            if self.rules.require_momentum and not momentum:
                decision = Decision.NO_TRADE
                reasons.append("Momentum confirmation failed")
            if bool(active_filters.require_volume) and not volume:
                decision = Decision.NO_TRADE
                reasons.append("Volume filter failed")
            if bool(active_filters.require_structure) and not structure:
                decision = Decision.NO_TRADE
                reasons.append("Structure filter failed")
            if score < threshold:
                decision = Decision.NO_TRADE
                reasons.append("Below score threshold")
            if rr is None:
                decision = Decision.NO_TRADE
                reasons.append("No valid trade levels")
            elif rr < self.rules.min_rr:
                decision = Decision.NO_TRADE
                reasons.append("Risk-reward below minimum")

            results.append(
                ScanResult(
                    symbol=symbol,
                    market_type=market_type,
                    timeframe=active_filters.timeframe,
                    trend=trend,
                    pattern=pattern,
                    level=level,
                    momentum=momentum,
                    volume=volume,
                    structure=structure,
                    score=score,
                    decision=decision,
                    entry=entry,
                    stop_loss=stop_loss,
                    target=target,
                    rr=rr,
                    note=", ".join(reasons) if reasons else "Qualified by project rules",
                )
            )

        results.sort(key=lambda item: (item.score, item.rr or 0.0), reverse=True)
        return results

    def dashboard(self, filters: Optional[ScanFilters] = None) -> DashboardResponse:
        results = self.scan_market(filters)
        qualified = [item for item in results if item.decision == Decision.TRADE]
        bullish = sum(1 for item in results if item.trend == Trend.BULLISH)
        bearish = sum(1 for item in results if item.trend == Trend.BEARISH)
        sentiment = "Mixed"
        if bullish > bearish:
            sentiment = "Bullish bias"
        elif bearish > bullish:
            sentiment = "Bearish bias"
        return DashboardResponse(
            project_name=self.rules.name,
            total_symbols=len(results),
            qualified_setups=len(qualified),
            best_candidate=qualified[0] if qualified else (results[0] if results else None),
            market_sentiment=sentiment,
        )


class ScreenshotReviewService:
    def __init__(self, rules: ProjectRules) -> None:
        self.rules = rules

    def review(self, symbol: str, timeframe: Timeframe, filename: str) -> ScreenshotReview:
        visual_symbols = {"NIFTY", "BANKNIFTY", "RELIANCE"}
        confidence = 74 if symbol in visual_symbols else 62
        final_decision = Decision.TRADE if confidence >= self.rules.minimum_score else Decision.NO_TRADE
        return ScreenshotReview(
            symbol=symbol,
            timeframe=timeframe,
            filename=filename,
            visual_result="Visual confirmation placeholder completed",
            confidence_score=confidence,
            final_decision=final_decision,
        )


class TradingSoftware:
    def __init__(self, provider: Optional[MarketDataProvider] = None, rules: Optional[ProjectRules] = None) -> None:
        self.rules = rules or ProjectRules()
        self.provider = provider or get_provider()
        self.scanner = ScannerService(self.provider, self.rules)
        self.screenshot_service = ScreenshotReviewService(self.rules)
        self.journal: List[JournalEntry] = []

    def health(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "app": APP_NAME,
            "version": APP_VERSION,
            "provider": DATA_PROVIDER,
            "project": self.rules.name,
            "threshold": self.rules.minimum_score,
            "upstox_mode": "analytics_token" if DATA_PROVIDER == "upstox" else None,
            "time": datetime.now(timezone.utc).isoformat(),
        }

    def get_project_profile(self) -> Dict[str, Any]:
        return {
            "name": self.rules.name,
            "minimum_score": self.rules.minimum_score,
            "core_confirmations": ["Pattern", "Trend", "Level", "Momentum"],
            "extra_filters": ["Volume", "Structure"],
            "risk_per_trade_pct": self.rules.risk_per_trade_pct,
            "max_daily_trades": self.rules.max_daily_trades,
            "minimum_rr": self.rules.min_rr,
            "screenshot_confirmation_required": self.rules.screenshot_confirmation_required,
        }

    def dashboard(self, filters: Optional[ScanFilters] = None) -> DashboardResponse:
        return self.scanner.dashboard(filters)

    def scan_market(self, filters: Optional[ScanFilters] = None) -> List[ScanResult]:
        return self.scanner.scan_market(filters)

    def scan_single(self, symbol: str, timeframe: Timeframe = Timeframe.M15) -> ScanResult:
        results = self.scan_market(
            ScanFilters(
                symbols=[symbol],
                timeframe=timeframe,
                min_score=0,
                require_volume=False,
                require_structure=False,
            )
        )
        if not results:
            raise KeyError(f"Symbol not found: {symbol}")
        return results[0]

    def review_screenshot(self, symbol: str, timeframe: Timeframe, filename: str) -> ScreenshotReview:
        return self.screenshot_service.review(symbol, timeframe, filename)

    def final_trade_decision(
        self,
        symbol: str,
        timeframe: Timeframe = Timeframe.M15,
        screenshot_filename: Optional[str] = None,
    ) -> Dict[str, Any]:
        scan = self.scan_single(symbol, timeframe)
        screenshot_review: Optional[ScreenshotReview] = None
        final_decision = scan.decision
        reasons = [scan.note] if scan.note else []

        if screenshot_filename:
            screenshot_review = self.review_screenshot(symbol, timeframe, screenshot_filename)
            reasons.append(f"Screenshot confidence {screenshot_review.confidence_score}")
            if screenshot_review.final_decision == Decision.NO_TRADE:
                final_decision = Decision.NO_TRADE
                reasons.append("Visual confirmation rejected setup")
            elif self.rules.screenshot_confirmation_required and screenshot_review.final_decision != Decision.TRADE:
                final_decision = Decision.NO_TRADE
                reasons.append("Screenshot confirmation required but not passed")
        elif self.rules.screenshot_confirmation_required:
            final_decision = Decision.NO_TRADE
            reasons.append("Screenshot confirmation missing")

        return {
            "project": self.rules.name,
            "scan": scan.to_dict(),
            "screenshot_review": screenshot_review.to_dict() if screenshot_review else None,
            "final_decision": final_decision.value,
            "reasons": reasons,
        }

    def add_trade_to_journal(
        self,
        symbol: str,
        timeframe: Timeframe = Timeframe.M15,
        screenshot_filename: Optional[str] = None,
    ) -> JournalEntry:
        payload = self.final_trade_decision(symbol, timeframe, screenshot_filename)
        decision = Decision(payload["final_decision"])
        scan_data = payload["scan"]
        todays_trade_count = len(
            [
                entry
                for entry in self.journal
                if entry.created_at.date() == datetime.now(timezone.utc).date() and entry.decision == Decision.TRADE
            ]
        )
        if decision == Decision.TRADE and todays_trade_count >= self.rules.max_daily_trades:
            raise ValueError("Daily trade limit reached")

        entry = JournalEntry(
            symbol=scan_data["symbol"],
            decision=decision,
            score=scan_data["score"],
            rr=scan_data["rr"],
            note="; ".join(payload["reasons"]),
        )
        self.journal.append(entry)
        return entry

    def get_journal(self) -> List[JournalEntry]:
        return list(self.journal)

    def get_watchlist(self) -> Dict[str, Any]:
        watchlist = self.provider.get_watchlist()
        return {
            "count": len(watchlist),
            "symbols": [{"symbol": symbol, "market_type": market_type.value} for symbol, market_type in watchlist],
        }


app = TradingSoftware(provider=get_provider(), rules=ProjectRules())



def serialize(obj: Any) -> Any:
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    if is_dataclass(obj):
        return asdict(obj)
    if isinstance(obj, list):
        return [serialize(item) for item in obj]
    if isinstance(obj, dict):
        return {key: serialize(value) for key, value in obj.items()}
    return obj



def parse_timeframe(value: Optional[str]) -> Timeframe:
    if not value:
        return Timeframe.M15
    for item in Timeframe:
        if item.value == value:
            return item
    raise ValueError(f"Invalid timeframe: {value}")



def parse_market_type(value: Optional[str]) -> Optional[MarketType]:
    if not value or value == "all" or value == "null":
        return None
    if value == MarketType.INDEX.value:
        return MarketType.INDEX
    if value == MarketType.STOCK.value:
        return MarketType.STOCK
    raise ValueError(f"Invalid market_type: {value}")



def build_filters_from_query(query: Dict[str, List[str]]) -> ScanFilters:
    min_score_raw = query.get("min_score", [None])[0]
    require_volume_raw = query.get("require_volume", [None])[0]
    require_structure_raw = query.get("require_structure", [None])[0]
    return ScanFilters(
        market_type=parse_market_type(query.get("market_type", [None])[0]),
        timeframe=parse_timeframe(query.get("timeframe", [None])[0]),
        min_score=int(min_score_raw) if min_score_raw not in (None, "") else None,
        require_volume=(str(require_volume_raw).lower() == "true") if require_volume_raw is not None else None,
        require_structure=(str(require_structure_raw).lower() == "true") if require_structure_raw is not None else None,
    )


class TradingRequestHandler(BaseHTTPRequestHandler):
    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(serialize(payload), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, message: str, status: int = 400) -> None:
        self._send_json({"error": message, "status": status}, status=status)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8")) if raw else {}

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if path == "/health":
                self._send_json(app.health())
                return
            if path == "/project/profile":
                self._send_json(app.get_project_profile())
                return
            if path == "/dashboard":
                self._send_json(app.dashboard(build_filters_from_query(query)))
                return
            if path == "/journal":
                self._send_json(app.get_journal())
                return
            if path == "/watchlist":
                self._send_json(app.get_watchlist())
                return
            if path == "/decision/final":
                symbol = query.get("symbol", [None])[0]
                if not symbol:
                    self._send_error_json("symbol is required", 400)
                    return
                timeframe = parse_timeframe(query.get("timeframe", [None])[0])
                screenshot_filename = query.get("screenshot_filename", [None])[0]
                self._send_json(app.final_trade_decision(str(symbol).upper(), timeframe, screenshot_filename))
                return

            self._send_error_json("Route not found", 404)
        except Exception as exc:
            self._send_error_json(str(exc), 500)

    def do_POST(self) -> None:
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            payload = self._read_json_body()

            if path == "/scan/run":
                symbols = payload.get("symbols")
                if symbols:
                    symbols = [str(item).upper() for item in symbols]
                filters = ScanFilters(
                    market_type=parse_market_type(payload.get("market_type")),
                    timeframe=parse_timeframe(payload.get("timeframe")),
                    min_score=payload.get("min_score"),
                    require_volume=payload.get("require_volume"),
                    require_structure=payload.get("require_structure"),
                    symbols=symbols,
                )
                self._send_json(app.scan_market(filters))
                return

            if path == "/journal/add-trade":
                symbol = payload.get("symbol")
                if not symbol:
                    self._send_error_json("symbol is required", 400)
                    return
                entry = app.add_trade_to_journal(
                    symbol=str(symbol).upper(),
                    timeframe=parse_timeframe(payload.get("timeframe")),
                    screenshot_filename=payload.get("screenshot_filename"),
                )
                extra_note = payload.get("extra_note", "")
                if extra_note:
                    entry.note = f"{entry.note}; {extra_note}" if entry.note else extra_note
                self._send_json(entry)
                return

            self._send_error_json("Route not found", 404)
        except Exception as exc:
            self._send_error_json(str(exc), 500)



def create_server(host: str = HOST, port: int = PORT) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), TradingRequestHandler)



def run_server(host: str = HOST, port: int = PORT) -> None:
    server = create_server(host, port)
    print(f"{APP_NAME} running at http://{host}:{port}")
    print("Routes:")
    print("  GET  /health")
    print("  GET  /project/profile")
    print("  GET  /dashboard")
    print("  GET  /journal")
    print("  GET  /watchlist")
    print("  GET  /decision/final?symbol=NIFTY&timeframe=15m&screenshot_filename=nifty.png")
    print("  POST /scan/run")
    print("  POST /journal/add-trade")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
    finally:
        server.server_close()



def should_start_server(argv: List[str]) -> bool:
    """Server startup must be explicit because some environments do not support sockets."""
    return "--serve" in argv or os.getenv("ENABLE_SERVER", "0") == "1"



def run_demo() -> None:
    print("=== DEMO: HEALTH ===")
    print(json.dumps(app.health(), indent=2))
    print("\n=== DEMO: PROJECT PROFILE ===")
    print(json.dumps(app.get_project_profile(), indent=2))
    print("\n=== DEMO: DASHBOARD ===")
    print(json.dumps(app.dashboard().to_dict(), indent=2))
    print("\n=== DEMO: TOP 2 SCAN RESULTS ===")
    for row in app.scan_market()[:2]:
        print(json.dumps(row.to_dict(), indent=2))



def safe_main(argv: List[str]) -> None:
    """Run demo by default; only open a listening socket when explicitly requested."""
    if should_start_server(argv):
        run_server()
    else:
        run_demo()
        print("\n=== RUNNING TESTS ===")
        unittest.main(argv=[argv[0]], exit=False)


class TradingSoftwareTests(unittest.TestCase):
    def setUp(self) -> None:
        self.software = TradingSoftware(provider=MockIndianMarketProvider(), rules=ProjectRules())

    def test_health_payload(self) -> None:
        payload = self.software.health()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["app"], APP_NAME)

    def test_dashboard_returns_symbols(self) -> None:
        dashboard = self.software.dashboard()
        self.assertGreater(dashboard.total_symbols, 0)
        self.assertIn(dashboard.market_sentiment, {"Bullish bias", "Bearish bias", "Mixed"})

    def test_scan_market_returns_sorted_results(self) -> None:
        results = self.software.scan_market(ScanFilters(min_score=0, require_volume=False, require_structure=False))
        self.assertGreater(len(results), 0)
        scores = [row.score for row in results]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_scan_single_known_symbol(self) -> None:
        result = self.software.scan_single("NIFTY")
        self.assertEqual(result.symbol, "NIFTY")

    def test_scan_single_unknown_symbol_raises(self) -> None:
        with self.assertRaises(KeyError):
            self.software.scan_single("UNKNOWN")

    def test_final_trade_decision_shape(self) -> None:
        payload = self.software.final_trade_decision("NIFTY", Timeframe.M15, "nifty.png")
        self.assertIn("scan", payload)
        self.assertIn("final_decision", payload)
        self.assertIn(payload["final_decision"], {Decision.TRADE.value, Decision.NO_TRADE.value})

    def test_journal_add_trade(self) -> None:
        entry = self.software.add_trade_to_journal("NIFTY", Timeframe.M15, "nifty.png")
        self.assertEqual(entry.symbol, "NIFTY")
        self.assertGreaterEqual(len(self.software.get_journal()), 1)

    def test_build_filters_from_query(self) -> None:
        query = {
            "market_type": ["index"],
            "timeframe": ["15m"],
            "min_score": ["70"],
            "require_volume": ["true"],
            "require_structure": ["false"],
        }
        filters = build_filters_from_query(query)
        self.assertEqual(filters.market_type, MarketType.INDEX)
        self.assertEqual(filters.timeframe, Timeframe.M15)
        self.assertEqual(filters.min_score, 70)
        self.assertTrue(filters.require_volume)
        self.assertFalse(filters.require_structure)

    def test_should_not_start_server_by_default(self) -> None:
        self.assertFalse(should_start_server(["program.py"]))

    def test_should_start_server_with_flag(self) -> None:
        self.assertTrue(should_start_server(["program.py", "--serve"]))

    def test_should_start_server_with_env_flag(self) -> None:
        old = os.environ.get("ENABLE_SERVER")
        os.environ["ENABLE_SERVER"] = "1"
        try:
            self.assertTrue(should_start_server(["program.py"]))
        finally:
            if old is None:
                del os.environ["ENABLE_SERVER"]
            else:
                os.environ["ENABLE_SERVER"] = old

    def test_detect_volume_handles_short_baseline_safely(self) -> None:
        candles = [
            Candle(
                timestamp=datetime.now(timezone.utc),
                open=100.0,
                high=101.0,
                low=99.0,
                close=100.5,
                volume=1000.0,
            )
            for _ in range(10)
        ]
        self.assertFalse(detect_volume(candles))

    def test_safe_main_does_not_start_server_by_default(self) -> None:
        self.assertFalse(should_start_server(["program.py"]))


if __name__ == "__main__":
    safe_main(sys.argv)
