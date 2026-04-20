"""
╔══════════════════════════════════════════════════════════════════════╗
║       BIST TARAMA WEB UYGULAMASI — 4 Tarama Birleşik               ║
║  💎 VCP + 📦 Build Up + 🛑 Stopping Volume + 🚀 Düşen Trend        ║
║  📊 RSI Tarama + ⚡ Volume Spike + 📱 Telegram                      ║
╚══════════════════════════════════════════════════════════════════════╝
"""

import os, sys, json, time, threading, warnings
from datetime import datetime
from flask import Flask, render_template, request, jsonify, Response, stream_with_context
warnings.filterwarnings('ignore')

app = Flask(__name__)

# ─── Global Durum ────────────────────────────────────────────────────────────
_state = {
    'running': False,
    'scan_type': None,
    'progress': 0,
    'total': 0,
    'current_stock': '',
    'results': [],
    'logs': [],
    'error': None,
    'completed': False,
    'initialized': False,
}
_lock = threading.Lock()

# Kütüphaneler (lazy import)
_libs = {}


def _set(key, val):
    with _lock:
        _state[key] = val


def _push_log(msg):
    ts = datetime.now().strftime('%H:%M:%S')
    entry = f"[{ts}] {msg}"
    with _lock:
        _state['logs'].append(entry)
        if len(_state['logs']) > 2000:
            _state['logs'] = _state['logs'][-1000:]


def _push_result(r):
    with _lock:
        _state['results'].append(r)


def _get_state_snapshot():
    with _lock:
        return {k: v for k, v in _state.items() if k != 'results'}


# ─── Kütüphane Başlatma ──────────────────────────────────────────────────────
def init_libs():
    global _libs
    try:
        _push_log("Kütüphaneler yükleniyor...")
        import subprocess
        pkgs = [
            "git+https://github.com/rongardF/tvdatafeed",
            "tradingview-screener==2.5.0",
            "ta", "numpy", "pandas",
        ]
        for p in pkgs:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", p],
                           capture_output=True)

        import pandas as pd
        import numpy as np
        from tvDatafeed import TvDatafeed, Interval
        from tradingview_screener import get_all_symbols

        _libs['pd'] = pd
        _libs['np'] = np
        _libs['Interval'] = Interval
        _libs['TvDatafeed'] = TvDatafeed

        _push_log("TvDatafeed bağlanıyor...")
        _libs['tv'] = TvDatafeed()
        _push_log("TvDatafeed bağlantısı kuruldu ✓")

        _push_log("BIST hisse listesi alınıyor...")
        symbols = get_all_symbols(market='turkey')
        hisseler = sorted([s.replace('BIST:', '') for s in symbols])
        _libs['hisseler'] = hisseler
        _push_log(f"{len(hisseler)} hisse yüklendi ✓")
        _set('initialized', True)
    except Exception as e:
        _push_log(f"HATA: {e}")
        _set('error', str(e))


def get_interval(key):
    Interval = _libs.get('Interval')
    if Interval is None:
        return None
    mapping = {
        '15m':  Interval.in_15_minute,
        '30m':  Interval.in_30_minute,
        '45m':  Interval.in_45_minute,
        '1h':   Interval.in_1_hour,
        '2h':   Interval.in_2_hour,
        '4h':   Interval.in_4_hour,
        '1d':   Interval.in_daily,
        '1w':   Interval.in_weekly,
        '1M':   Interval.in_monthly,
    }
    return mapping.get(key, Interval.in_daily)


# ════════════════════════════════════════════════════════════════════════════
#  TEKNİK GÖSTERGELER
# ════════════════════════════════════════════════════════════════════════════

def calculate_indicators(data):
    pd = _libs['pd']
    np = _libs['np']
    c = data['Close']
    h = data['High']
    l = data['Low']
    o = data['Open']

    data['EMA8']   = c.ewm(span=8,   adjust=False).mean()
    data['EMA10']  = c.ewm(span=10,  adjust=False).mean()
    data['EMA21']  = c.ewm(span=21,  adjust=False).mean()
    data['EMA50']  = c.ewm(span=50,  adjust=False).mean()
    data['EMA200'] = c.ewm(span=200, adjust=False).mean()
    data['EMA_HIGH'] = h.ewm(span=2, adjust=False).mean()
    data['EMA_LOW']  = l.ewm(span=2, adjust=False).mean()

    delta = c.diff()
    gain  = delta.where(delta > 0, 0).rolling(14).mean()
    loss  = (-delta.where(delta < 0, 0)).rolling(14).mean()
    data['RSI'] = 100 - (100 / (1 + gain / loss))
    data['RSI_SMA'] = data['RSI'].rolling(14).mean()

    exp1 = c.ewm(span=12, adjust=False).mean()
    exp2 = c.ewm(span=26, adjust=False).mean()
    data['MACD']      = exp1 - exp2
    data['Signal']    = data['MACD'].ewm(span=9, adjust=False).mean()
    data['MACD_Hist'] = data['MACD'] - data['Signal']

    tr1 = h - l
    tr2 = abs(h - c.shift(1))
    tr3 = abs(l - c.shift(1))
    tr  = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    data['ATR14']   = tr.rolling(14).mean()
    data['ATR_Pct'] = data['ATR14'] / c * 100

    data['Body']       = abs(c - o)
    data['Body_Pct']   = data['Body'] / (h - l + 1e-9) * 100
    data['Lower_Wick'] = o.where(c >= o, c) - l
    data['Range']      = h - l
    data['Close_Pos']  = (c - l) / (h - l + 1e-9) * 100

    data['BB_Mid']   = c.rolling(20).mean()
    bb_std           = c.rolling(20).std()
    data['BB_Upper'] = data['BB_Mid'] + 2 * bb_std
    data['BB_Lower'] = data['BB_Mid'] - 2 * bb_std
    data['BB_Width'] = (data['BB_Upper'] - data['BB_Lower']) / data['BB_Mid'] * 100

    data['Volume_Avg_10'] = data['Volume'].rolling(10).mean()
    data['Volume_Avg_20'] = data['Volume'].rolling(20).mean()
    data['Volume_Avg_50'] = data['Volume'].rolling(50).mean()
    data['Change_Pct']    = c.pct_change() * 100

    data['High_52w'] = h.rolling(252, min_periods=100).max()
    data['Low_52w']  = l.rolling(252, min_periods=100).min()
    return data


# ════════════════════════════════════════════════════════════════════════════
#  TARAMA 1: VCP + BUILD UP + STOPPING VOLUME
# ════════════════════════════════════════════════════════════════════════════

def find_vcp_contractions(data, lookback=60, min_contractions=3):
    np = _libs['np']
    if len(data) < lookback + 10:
        return None
    window = data.iloc[-(lookback + 2):-1].copy().reset_index(drop=True)
    highs  = window['High'].values
    lows   = window['Low'].values
    n      = len(window)
    pivot_highs = []
    for i in range(3, n - 3):
        if highs[i] == max(highs[i-3:i+4]):
            if pivot_highs and (i - pivot_highs[-1][0]) < 5:
                if highs[i] > pivot_highs[-1][1]:
                    pivot_highs[-1] = (i, highs[i])
            else:
                pivot_highs.append((i, highs[i]))
    if len(pivot_highs) < min_contractions:
        return None
    contractions = []
    for k in range(len(pivot_highs) - 1):
        idx1, h1 = pivot_highs[k]
        idx2, h2 = pivot_highs[k + 1]
        segment_low  = min(lows[idx1:idx2 + 1])
        drawdown_pct = (h1 - segment_low) / h1 * 100
        contractions.append({'pivot_idx': idx1, 'pivot_high': h1, 'segment_low': segment_low,
                              'drawdown_pct': drawdown_pct, 'next_idx': idx2, 'next_high': h2})
    if len(contractions) < min_contractions - 1:
        return None
    best_sequence = []
    for start in range(len(contractions)):
        seq = [contractions[start]]
        for j in range(start + 1, len(contractions)):
            if contractions[j]['drawdown_pct'] < seq[-1]['drawdown_pct'] * 0.85:
                seq.append(contractions[j])
            else:
                break
        if len(seq) >= min_contractions - 1 and len(seq) > len(best_sequence):
            best_sequence = seq
    if len(best_sequence) < min_contractions - 1:
        return None
    last_phase  = best_sequence[-1]
    first_phase = best_sequence[0]
    consol_high = last_phase['next_high']
    consol_low  = last_phase['segment_low']
    return {
        'contractions': best_sequence, 'n_contractions': len(best_sequence),
        'consol_high': consol_high, 'consol_low': consol_low,
        'consol_range': (consol_high - consol_low) / consol_low * 100,
        'first_dd': first_phase['drawdown_pct'], 'last_dd': last_phase['drawdown_pct'],
        'pivot_highs': pivot_highs,
    }


def check_vcp_breakout(data, lookback=60, min_contractions=3):
    if len(data) < 220:
        return None, 0, []
    vcp = find_vcp_contractions(data, lookback=lookback, min_contractions=min_contractions)
    if vcp is None:
        return None, 0, []
    last = data.iloc[-1]
    prev = data.iloc[-2]
    consol_high = vcp['consol_high']
    consol_low  = vcp['consol_low']
    signals, score = [], 0
    if not (prev['Close'] < consol_high and last['Close'] > consol_high):
        return None, 0, []
    kirilim_pct = (last['Close'] - consol_high) / consol_high * 100
    if kirilim_pct > 12:
        return None, 0, []
    score += 40
    signals.append(f"🚀 VCP KIRILIMI! Fiyat: {last['Close']:.2f} | Konsol Üst: {consol_high:.2f} | +%{kirilim_pct:.2f}")
    if last['Close'] > last['EMA200']:
        score += 15
    vol_ratio = last['Volume'] / last['Volume_Avg_20'] if last['Volume_Avg_20'] > 0 else 0
    if vol_ratio >= 2.0:   score += 20
    elif vol_ratio >= 1.5: score += 15
    elif vol_ratio >= 1.0: score += 5
    rsi = last['RSI']
    if 50 <= rsi <= 75:   score += 10
    elif 45 <= rsi < 50:  score += 5
    if last['MACD'] > last['Signal']:
        score += 10
    stop_pct = (last['Close'] - consol_low) / last['Close'] * 100
    signals.append(f"Daralma: {vcp['n_contractions']} | Vol: {vol_ratio:.1f}x | RSI: {rsi:.1f} | Stop: {consol_low:.2f} (%{stop_pct:.1f})")
    if score >= 60:
        return "VCP", score, signals
    return None, score, []


def find_buildup_zone(data, lookback=20):
    np = _libs['np']
    if len(data) < lookback + 10:
        return None
    window = data.iloc[-(lookback + 2):-1].copy().reset_index(drop=True)
    closes = window['Close'].values
    highs  = window['High'].values
    lows   = window['Low'].values
    vols   = window['Volume'].values
    n      = len(window)
    band_high      = max(highs)
    band_low       = min(lows)
    band_range_pct = (band_high - band_low) / band_low * 100
    if band_range_pct > 15:
        return None
    ema21_window = window['EMA21'].values
    ema21_dist   = ((closes[-1] - ema21_window[-1]) / ema21_window[-1] * 100)
    if ema21_dist < -10:
        return None
    half = n // 2
    vol_first_half  = np.mean(vols[:half]) if half > 0 else 1
    vol_last_half   = np.mean(vols[half:]) if half > 0 else 1
    vol_ratio_trend = vol_last_half / vol_first_half if vol_first_half > 0 else 1
    bb_width_now  = window['BB_Width'].iloc[-3:].mean()
    bb_width_prev = window['BB_Width'].iloc[:10].mean()
    bb_squeeze_ratio = bb_width_now / bb_width_prev if bb_width_prev > 0 else 1
    atr_vals = window['ATR_Pct'].values
    atr_now  = np.mean(atr_vals[-5:])
    atr_first = np.mean(atr_vals[:10])
    recent_avg    = np.mean(closes[-5:])
    band_position = (recent_avg - band_low) / (band_high - band_low + 1e-9)
    return {
        'band_high': band_high, 'band_low': band_low,
        'band_range_pct': band_range_pct,
        'vol_declining': vol_last_half < vol_first_half,
        'vol_ratio_trend': vol_ratio_trend,
        'bb_squeeze': bb_width_now < bb_width_prev * 0.8,
        'bb_squeeze_ratio': bb_squeeze_ratio,
        'atr_contracting': atr_now < atr_first * 0.85,
        'leaning_up': band_position > 0.6,
        'band_position': band_position,
        'ema21_dist': ema21_dist,
    }


def check_buildup_breakout(data, lookback=20):
    if len(data) < 60:
        return None, 0, []
    bu = find_buildup_zone(data, lookback=lookback)
    if bu is None:
        return None, 0, []
    last = data.iloc[-1]
    prev = data.iloc[-2]
    band_high = bu['band_high']
    band_low  = bu['band_low']
    signals, score = [], 0
    if not (prev['Close'] <= band_high and last['Close'] > band_high):
        return None, 0, []
    kirilim_pct = (last['Close'] - band_high) / band_high * 100
    if kirilim_pct > 10:
        return None, 0, []
    score += 40
    if last['Close'] > last['EMA200']: score += 7
    if last['Close'] > last['EMA50']:  score += 7
    if bu['vol_declining']:            score += 10
    vol_ratio = last['Volume'] / last['Volume_Avg_20'] if last['Volume_Avg_20'] > 0 else 0
    if vol_ratio >= 2.0:   score += 20
    elif vol_ratio >= 1.3: score += 12
    elif vol_ratio >= 1.0: score += 5
    if bu['bb_squeeze']:      score += 10
    if bu['atr_contracting']: score += 8
    rsi = last['RSI']
    if 45 <= rsi <= 70: score += 10
    if last['MACD'] > last['Signal']: score += 8
    signals.append(f"📦 BUILD UP KIRILIMI! Fiyat: {last['Close']:.2f} | Bant: %{bu['band_range_pct']:.1f}")
    signals.append(f"Vol: {vol_ratio:.1f}x | RSI: {rsi:.1f} | Stop: {band_low:.2f}")
    if score >= 60:
        return "BUILD_UP", score, signals
    return None, score, []


def check_stopping_volume(data, vol_mult=2.0, max_body_pct=40.0,
                           min_lower_wick_pct=30.0, min_close_pos=50.0, lookback_trend=20):
    if len(data) < max(50, lookback_trend + 5):
        return None, 0, []
    sv_bar   = data.iloc[-2]
    conf_bar = data.iloc[-1]
    signals, score = [], 0
    vol_avg   = sv_bar['Volume_Avg_20']
    vol_ratio = sv_bar['Volume'] / vol_avg if vol_avg > 0 else 0
    if vol_ratio < vol_mult:
        return None, 0, []
    if sv_bar['Body_Pct'] > max_body_pct:
        return None, 0, []
    total_range = sv_bar['Range']
    if total_range <= 0:
        return None, 0, []
    lower_wick_pct = sv_bar['Lower_Wick'] / total_range * 100
    if lower_wick_pct < min_lower_wick_pct:
        return None, 0, []
    if sv_bar['Close_Pos'] < min_close_pos:
        return None, 0, []
    if conf_bar['Close'] <= sv_bar['Close']:
        return None, 0, []
    if conf_bar['Close'] < conf_bar['Open']:
        return None, 0, []
    trend_window = data.iloc[-(lookback_trend + 2):-2]['Close']
    if len(trend_window) < 5:
        return None, 0, []
    downtrend_pct = (trend_window.iloc[0] - trend_window.min()) / trend_window.iloc[0] * 100
    if downtrend_pct < 5:
        return None, 0, []
    score += 40
    if vol_ratio >= 4.0:   score += 20
    elif vol_ratio >= 3.0: score += 15
    elif vol_ratio >= 2.0: score += 10
    if sv_bar['Body_Pct'] <= 15: score += 15
    elif sv_bar['Body_Pct'] <= 25: score += 10
    else: score += 5
    if lower_wick_pct >= 50: score += 10
    elif lower_wick_pct >= 35: score += 6
    conf_pct = (conf_bar['Close'] - sv_bar['Close']) / sv_bar['Close'] * 100
    if conf_pct >= 2.0: score += 10
    elif conf_pct >= 1.0: score += 5
    rsi_sv = sv_bar['RSI']
    rsi_conf = conf_bar['RSI']
    if rsi_sv < 30 and rsi_conf > rsi_sv: score += 10
    elif rsi_sv < 40 and rsi_conf > rsi_sv: score += 6
    stop_below = sv_bar['Low'] * 0.98
    signals.append(f"🛑 STOPPING VOLUME! Hacim: {vol_ratio:.1f}x | Gövde: %{sv_bar['Body_Pct']:.0f}")
    signals.append(f"Onay: +%{conf_pct:.2f} | RSI: {rsi_sv:.1f}→{rsi_conf:.1f} | Stop: {stop_below:.2f}")
    if score >= 60:
        return "STOPPING_VOL", score, signals
    return None, score, []


def run_vcp_scan(params):
    tv       = _libs['tv']
    pd       = _libs['pd']
    hisseler = _libs['hisseler']
    interval = get_interval(params.get('interval', '1d'))
    vcp_lb   = int(params.get('vcp_lookback', 60))
    vcp_mc   = int(params.get('vcp_min_contractions', 3))
    bu_lb    = int(params.get('bu_lookback', 20))
    sv_vm    = float(params.get('sv_vol_mult', 2.0))
    sv_lb    = int(params.get('sv_trend_lb', 20))
    scan_vcp = params.get('scan_vcp', True)
    scan_bu  = params.get('scan_bu', True)
    scan_sv  = params.get('scan_sv', True)

    _set('total', len(hisseler))
    _set('progress', 0)

    for i, hisse in enumerate(hisseler):
        if not _state['running']:
            break
        _set('progress', i + 1)
        _set('current_stock', hisse)
        try:
            data = tv.get_hist(symbol=hisse, exchange='BIST', interval=interval, n_bars=600)
            if data is None or len(data) < 120:
                continue
            data.rename(columns={'open':'Open','high':'High','low':'Low','close':'Close','volume':'Volume'}, inplace=True)
            data = data.reset_index()
            data = calculate_indicators(data)
            last = data.iloc[-1]

            if scan_vcp:
                res, sc, sg = check_vcp_breakout(data, lookback=vcp_lb, min_contractions=vcp_mc)
                if res:
                    vol_ratio = last['Volume'] / last['Volume_Avg_20'] if last['Volume_Avg_20'] > 0 else 0
                    _push_result({'hisse': hisse, 'desen': 'VCP', 'skor': sc,
                                  'fiyat': round(float(last['Close']), 4),
                                  'degisim': round(float(last['Change_Pct']), 2),
                                  'rsi': round(float(last['RSI']), 1),
                                  'hacim_x': round(float(vol_ratio), 1),
                                  'sinyal': ' | '.join(sg[:2])})
                    _push_log(f"💎 {hisse} — VCP KIRILIMI — SKOR: {sc}")

            if scan_bu:
                res, sc, sg = check_buildup_breakout(data, lookback=bu_lb)
                if res:
                    vol_ratio = last['Volume'] / last['Volume_Avg_20'] if last['Volume_Avg_20'] > 0 else 0
                    _push_result({'hisse': hisse, 'desen': 'BUILD UP', 'skor': sc,
                                  'fiyat': round(float(last['Close']), 4),
                                  'degisim': round(float(last['Change_Pct']), 2),
                                  'rsi': round(float(last['RSI']), 1),
                                  'hacim_x': round(float(vol_ratio), 1),
                                  'sinyal': ' | '.join(sg[:2])})
                    _push_log(f"📦 {hisse} — BUILD UP — SKOR: {sc}")

            if scan_sv:
                res, sc, sg = check_stopping_volume(data, vol_mult=sv_vm, lookback_trend=sv_lb)
                if res:
                    _push_result({'hisse': hisse, 'desen': 'STOP VOL', 'skor': sc,
                                  'fiyat': round(float(last['Close']), 4),
                                  'degisim': round(float(last['Change_Pct']), 2),
                                  'rsi': round(float(last['RSI']), 1),
                                  'hacim_x': '-',
                                  'sinyal': ' | '.join(sg[:2])})
                    _push_log(f"🛑 {hisse} — STOPPING VOLUME — SKOR: {sc}")

        except Exception:
            pass

    _set('completed', True)
    _set('running', False)
    _push_log(f"✅ VCP/BuildUp/StopVol taraması tamamlandı. {len(_state['results'])} sinyal bulundu.")


# ════════════════════════════════════════════════════════════════════════════
#  TARAMA 2: DÜŞEN TREND KIRILIMI
# ════════════════════════════════════════════════════════════════════════════

def find_downtrend_line(highs, lows, mx=300):
    np = _libs['np']
    n   = len(highs)
    gap = 2
    if mx > n - gap:
        mx = n - gap - 1
    INF  = 1e15
    NINF = 0.0

    h1, th1 = NINF, 0
    l1, tl1 = INF,  0
    for i in range(mx + gap, gap - 1, -1):
        idx = n - 1 - i
        if idx < 0 or idx >= n:
            continue
        if highs[idx] > h1:
            h1, th1 = highs[idx], i
        if lows[idx] < l1:
            l1, tl1 = lows[idx], i

    h2, th2 = NINF, 0
    l2, tl2 = INF,  0
    half_th1 = th1 / 2
    half_tl1 = tl1 / 2
    for i in range(mx + gap, gap - 1, -1):
        idx = n - 1 - i
        if idx < 0 or idx >= n:
            continue
        if i < min(tl1, half_th1):
            if highs[idx] > h2:
                h2, th2 = highs[idx], i
        if i < min(th1, half_tl1):
            if lows[idx] < l2:
                l2, tl2 = lows[idx], i

    fallback_near = round(mx / 2.9338)
    if th2 <= gap:
        h2, th2 = NINF, 0
        for i in range(gap, fallback_near + gap):
            idx = n - 1 - i
            if 0 <= idx < n and highs[idx] > h2:
                h2, th2 = highs[idx], i
    if tl2 <= gap:
        l2, tl2 = INF, 0
        for i in range(gap, fallback_near + gap):
            idx = n - 1 - i
            if 0 <= idx < n and lows[idx] < l2:
                l2, tl2 = lows[idx], i

    return {'h1': h1, 'th1': th1, 'h2': h2, 'th2': th2, 'l1': l1, 'tl1': tl1, 'l2': l2, 'tl2': tl2}


def get_trendline_level(p1, p2, t1, t2, logarithmic=True):
    np = _libs['np']
    if t1 == t2 or p1 <= 0 or p2 <= 0:
        return p1
    if logarithmic:
        t = t1 - t2
        slope = (np.log10(p1) - np.log10(p2)) / (0 - t)
        y = slope * t1 + np.log10(p1)
        return 10 ** y
    else:
        slope = (p2 - p1) / (t1 - t2)
        return slope * 0 + p1


def check_downtrend_breakout(data, mx=300, logarithmic=True):
    if len(data) < mx + 10:
        return None, 0, []
    highs = data['EMA_HIGH'].values
    lows  = data['EMA_LOW'].values
    pivots = find_downtrend_line(highs, lows, mx=mx)
    res_level = get_trendline_level(pivots['h1'], pivots['h2'], pivots['th1'], pivots['th2'], logarithmic)
    if res_level <= 0:
        return None, 0, []
    if not (pivots['h1'] > pivots['h2'] and pivots['h2'] > 0):
        return None, 0, []

    highs_prev = data['EMA_HIGH'].values[:-1]
    lows_prev  = data['EMA_LOW'].values[:-1]
    pivots_prev = find_downtrend_line(highs_prev, lows_prev, mx=mx)
    res_prev = get_trendline_level(pivots_prev['h1'], pivots_prev['h2'],
                                    pivots_prev['th1'], pivots_prev['th2'], logarithmic)

    last = data.iloc[-1]
    prev = data.iloc[-2]
    prev_below = prev['Close'] < res_prev if res_prev > 0 else True
    curr_above = last['Close'] > res_level
    if not (prev_below and curr_above):
        return None, 0, []

    score = 40
    signals = []
    kirilim_pct = ((last['Close'] - res_level) / res_level) * 100
    signals.append(f"🚀 DÜŞEN TREND KIRILDI! Fiyat: {last['Close']:.2f} | Trend: {res_level:.2f} | +%{kirilim_pct:.2f}")

    vol_ratio = last['Volume'] / last['Volume_Avg_20'] if last['Volume_Avg_20'] > 0 else 0
    if vol_ratio >= 1.2: score += 20
    elif vol_ratio >= 0.8: score += 10
    if last['MACD'] > last['Signal']: score += 15
    elif last['MACD_Hist'] > prev['MACD_Hist']: score += 8
    if 30 < last['RSI'] < 70: score += 10
    elif last['RSI'] >= 70: score -= 5
    if last['EMA8'] > last['EMA21']: score += 10
    if last['EMA21'] > last['EMA50']: score += 5
    egim = ((pivots['h2'] - pivots['h1']) / pivots['h1']) * 100 if pivots['h1'] > 0 else 0
    signals.append(f"Vol: {vol_ratio:.1f}x | RSI: {last['RSI']:.1f} | Eğim: %{egim:.1f}")

    if score >= 55:
        return "DÜŞEN_TREND", score, signals
    return None, score, []


def run_downtrend_scan(params):
    tv       = _libs['tv']
    hisseler = _libs['hisseler']
    interval = get_interval(params.get('interval', '1d'))
    mx       = int(params.get('mx', 300))
    log_mode = params.get('logarithmic', True)

    _set('total', len(hisseler))
    _set('progress', 0)

    for i, hisse in enumerate(hisseler):
        if not _state['running']:
            break
        _set('progress', i + 1)
        _set('current_stock', hisse)
        try:
            data = tv.get_hist(symbol=hisse, exchange='BIST', interval=interval, n_bars=500)
            if data is None or len(data) < 100:
                continue
            data.rename(columns={'open':'Open','high':'High','low':'Low','close':'Close','volume':'Volume'}, inplace=True)
            data = data.reset_index()
            data = calculate_indicators(data)
            last = data.iloc[-1]
            res, sc, sg = check_downtrend_breakout(data, mx=mx, logarithmic=log_mode)
            if res:
                vol_ratio = last['Volume'] / last['Volume_Avg_20'] if last['Volume_Avg_20'] > 0 else 0
                _push_result({'hisse': hisse, 'desen': 'DTK', 'skor': sc,
                              'fiyat': round(float(last['Close']), 4),
                              'degisim': round(float(last['Change_Pct']), 2),
                              'rsi': round(float(last['RSI']), 1),
                              'hacim_x': round(float(vol_ratio), 1),
                              'sinyal': ' | '.join(sg[:2])})
                _push_log(f"🚀 {hisse} — DÜŞEN TREND KIRILIMI — SKOR: {sc}")
        except Exception:
            pass

    _set('completed', True)
    _set('running', False)
    _push_log(f"✅ Düşen Trend taraması tamamlandı. {len(_state['results'])} sinyal bulundu.")


# ════════════════════════════════════════════════════════════════════════════
#  TARAMA 3: RSI TARAMA
# ════════════════════════════════════════════════════════════════════════════

def run_rsi_scan(params):
    tv       = _libs['tv']
    hisseler = _libs['hisseler']
    interval = get_interval(params.get('interval', '1d'))
    rsi_min  = float(params.get('rsi_min', 30))
    rsi_max  = float(params.get('rsi_max', 50))
    n_bars   = {'15m':100,'30m':100,'45m':100,'1h':100,'2h':200,'4h':200,'1d':400,'1w':150,'1M':55}.get(
        params.get('interval','1d'), 400)

    _set('total', len(hisseler))
    _set('progress', 0)

    for i, hisse in enumerate(hisseler):
        if not _state['running']:
            break
        _set('progress', i + 1)
        _set('current_stock', hisse)
        try:
            df = tv.get_hist(hisse, exchange='BIST', interval=interval, n_bars=n_bars)
            if df is None or len(df) < 14:
                continue
            df.rename(columns={'open':'Open','high':'High','low':'Low','close':'Close','volume':'Volume'}, inplace=True)
            df = df.reset_index()
            df = calculate_indicators(df)

            son_rsi  = float(df['RSI'].iloc[-1])
            prev_rsi = float(df['RSI'].iloc[-2])
            son_sma  = float(df['RSI_SMA'].iloc[-1])
            prev_sma = float(df['RSI_SMA'].iloc[-2])

            if not (rsi_min <= son_rsi <= rsi_max):
                continue

            if son_rsi > son_sma:
                if prev_rsi < prev_sma:
                    durum = "SMA'yı Yukarı Kesti ✅"
                else:
                    durum = "SMA Üstünde ↑"
            else:
                continue  # Sadece SMA üstü veya kesen

            last = df.iloc[-1]
            vol_ratio = last['Volume'] / last['Volume_Avg_20'] if last['Volume_Avg_20'] > 0 else 0
            _push_result({'hisse': hisse, 'desen': 'RSI', 'skor': round(son_rsi, 1),
                          'fiyat': round(float(last['Close']), 4),
                          'degisim': round(float(last['Change_Pct']), 2),
                          'rsi': round(son_rsi, 1),
                          'hacim_x': round(float(vol_ratio), 1),
                          'sinyal': f"RSI: {son_rsi:.1f} | {durum}"})
            _push_log(f"📊 {hisse} — RSI {son_rsi:.1f} | {durum}")
        except Exception:
            pass

    _set('completed', True)
    _set('running', False)
    _push_log(f"✅ RSI taraması tamamlandı. {len(_state['results'])} sinyal bulundu.")


# ════════════════════════════════════════════════════════════════════════════
#  TARAMA 4: VOLUME SPIKE
# ════════════════════════════════════════════════════════════════════════════

def advanced_volume_analysis(data, spike_threshold=2.5, min_score=75):
    last = data.iloc[-1]
    prev = data.iloc[-2]
    prev2 = data.iloc[-3]
    score  = 0
    details = []

    vol_spike = last['Volume'] > (last['Volume_Avg_20'] * spike_threshold)
    if not vol_spike:
        return None, 0, []
    score += 20
    if last['Volume'] > prev['Volume'] > prev2['Volume']:
        score += 5

    if not (last['Close'] > prev['Close']):
        return None, 0, []
    score += 10
    candle_range = last['High'] - last['Low']
    close_pos = (last['Close'] - last['Low']) / candle_range if candle_range > 0 else 0
    if close_pos > 0.75:
        score += 5

    if last['EMA8'] > last['EMA21']:  score += 10
    if last['EMA21'] > last['EMA50']: score += 5
    if last['Close'] > last['EMA8'] and last['Close'] > last['EMA21']:
        score += 5

    rsi = last['RSI']
    if 40 <= rsi <= 70: score += 10
    elif 30 <= rsi < 40: score += 5

    if last['MACD'] > 0 and last['MACD'] > last['Signal']: score += 10
    elif last['MACD'] > last['Signal']: score += 5

    if last['Volume'] > last['Volume_Avg_50'] * 2: score += 10
    if last['Close'] > prev['Close'] > prev2['Close']: score += 5

    vol_ratio = last['Volume'] / last['Volume_Avg_20'] if last['Volume_Avg_20'] > 0 else 0
    details.append(f"Hacim: {vol_ratio:.1f}x | RSI: {rsi:.1f} | Kapanış Pos: %{close_pos*100:.0f}")

    if score >= min_score:
        return 'VOLUME_SPIKE', score, details
    return None, score, []


def run_volume_scan(params):
    tv           = _libs['tv']
    hisseler     = _libs['hisseler']
    interval     = get_interval(params.get('interval', '4h'))
    min_score    = int(params.get('min_score', 75))
    spike_thr    = float(params.get('spike_threshold', 2.5))

    # Telegram
    bot_token  = params.get('bot_token', '')
    chat_id    = params.get('chat_id', '')

    _set('total', len(hisseler))
    _set('progress', 0)

    for i, hisse in enumerate(hisseler):
        if not _state['running']:
            break
        _set('progress', i + 1)
        _set('current_stock', hisse)
        try:
            data = tv.get_hist(symbol=hisse, exchange='BIST', interval=interval, n_bars=500)
            if data is None or len(data) < 50:
                continue
            data.rename(columns={'open':'Open','high':'High','low':'Low','close':'Close','volume':'Volume'}, inplace=True)
            data = data.reset_index()
            data = calculate_indicators(data)
            last = data.iloc[-1]

            res, sc, dets = advanced_volume_analysis(data, spike_threshold=spike_thr, min_score=min_score)
            if res:
                vol_ratio = last['Volume'] / last['Volume_Avg_20'] if last['Volume_Avg_20'] > 0 else 0
                stop_loss = float(last['EMA10'])
                _push_result({'hisse': hisse, 'desen': 'VOL SPIKE', 'skor': sc,
                              'fiyat': round(float(last['Close']), 4),
                              'degisim': round(float(last['Change_Pct']), 2),
                              'rsi': round(float(last['RSI']), 1),
                              'hacim_x': round(float(vol_ratio), 1),
                              'sinyal': ' | '.join(dets[:2]),
                              'stop': round(stop_loss, 4)})
                _push_log(f"⚡ {hisse} — VOLUME SPIKE — SKOR: {sc}")

                # Telegram gönder
                if bot_token and chat_id:
                    try:
                        import requests as req
                        msg = (f"⚡ <b>VOLUME SPIKE!</b>\n"
                               f"📊 <b>{hisse}</b> | Skor: {sc}/100\n"
                               f"💰 Fiyat: {last['Close']:.4f} TL\n"
                               f"🛑 Stop (EMA10): {stop_loss:.4f} TL\n"
                               f"{' | '.join(dets[:2])}")
                        req.post(f"https://api.telegram.org/bot{bot_token}/sendMessage",
                                 json={'chat_id': chat_id, 'text': msg, 'parse_mode': 'HTML'},
                                 timeout=5)
                    except Exception:
                        pass
        except Exception:
            pass

    _set('completed', True)
    _set('running', False)
    _push_log(f"✅ Volume Spike taraması tamamlandı. {len(_state['results'])} sinyal bulundu.")


# ════════════════════════════════════════════════════════════════════════════
#  FLASK ROUTES
# ════════════════════════════════════════════════════════════════════════════

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/init', methods=['POST'])
def api_init():
    if not _state['initialized'] and not _state['running']:
        threading.Thread(target=init_libs, daemon=True).start()
        return jsonify({'status': 'initializing'})
    if _state['initialized']:
        return jsonify({'status': 'ready', 'hisse_count': len(_libs.get('hisseler', []))})
    return jsonify({'status': 'initializing'})


@app.route('/api/status')
def api_status():
    return jsonify({
        'initialized': _state['initialized'],
        'running': _state['running'],
        'hisse_count': len(_libs.get('hisseler', [])),
    })


@app.route('/api/scan', methods=['POST'])
def api_scan():
    if not _state['initialized']:
        return jsonify({'error': 'Sistem henüz hazır değil. Lütfen bekleyin.'}), 400
    if _state['running']:
        return jsonify({'error': 'Tarama zaten devam ediyor.'}), 400

    params = request.json or {}
    scan_type = params.get('type', 'vcp')

    scan_map = {
        'vcp':     run_vcp_scan,
        'dtk':     run_downtrend_scan,
        'rsi':     run_rsi_scan,
        'volume':  run_volume_scan,
    }
    scan_fn = scan_map.get(scan_type)
    if not scan_fn:
        return jsonify({'error': 'Geçersiz tarama tipi.'}), 400

    with _lock:
        _state['running']   = True
        _state['completed'] = False
        _state['results']   = []
        _state['logs']      = []
        _state['error']     = None
        _state['progress']  = 0
        _state['scan_type'] = scan_type

    threading.Thread(target=scan_fn, args=(params,), daemon=True).start()
    return jsonify({'status': 'started', 'type': scan_type})


@app.route('/api/stream')
def api_stream():
    def generate():
        last_log_idx = 0
        while True:
            with _lock:
                data = {
                    'running':       _state['running'],
                    'completed':     _state['completed'],
                    'progress':      _state['progress'],
                    'total':         _state['total'],
                    'current_stock': _state['current_stock'],
                    'error':         _state['error'],
                    'results_count': len(_state['results']),
                    'new_logs':      _state['logs'][last_log_idx:],
                }
                last_log_idx = len(_state['logs'])
            yield f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
            time.sleep(0.4)
    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'}
    )


@app.route('/api/results')
def api_results():
    with _lock:
        results = sorted(_state['results'], key=lambda x: x.get('skor', 0), reverse=True)
    return jsonify(results)


@app.route('/api/stop', methods=['POST'])
def api_stop():
    _set('running', False)
    return jsonify({'status': 'stopping'})


if __name__ == '__main__':
    print("=" * 60)
    print("  BIST TARAMA SİSTEMİ — Web Arayüzü")
    print("  http://localhost:5000 adresini açın")
    print("=" * 60)
    app.run(debug=False, threaded=True, host='0.0.0.0', port=5000)
