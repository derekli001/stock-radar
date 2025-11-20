import streamlit as st
import backtrader as bt
import yfinance as yf
import datetime
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib
import os
import socket

# 設定 Matplotlib 後端
matplotlib.use('Agg')

# --- 全局設定 ---
HISTORY_FILE = 'stock_history.csv'
st.set_page_config(page_title="AI 量化全能數據庫 (Pro)", layout="wide")

# --- 1. 基礎策略類 ---
class BaseStrategy(bt.Strategy):
    def __init__(self):
        self.closed_trades = [] 
        self.temp_buy_price = None
        self.temp_buy_date = None
        self.holding_since = None
        self.holding_price = None
        self.signal_today = "WAIT"
        self.indicator_snapshot = "" # V5.2 新增：用於存儲指標數值文字

    def notify_order(self, order):
        if order.status in [order.Completed]:
            date = self.data.datetime.date(0)
            price = order.executed.price
            
            if order.isbuy():
                self.temp_buy_price = price
                self.temp_buy_date = date
                self.holding_since = date
                self.holding_price = price
            elif order.issell() and self.temp_buy_price is not None:
                profit_pct = (price - self.temp_buy_price) / self.temp_buy_price * 100
                self.closed_trades.append({
                    '買入日期': self.temp_buy_date,
                    '買入價格': self.temp_buy_price,
                    '賣出日期': date,
                    '賣出價格': price,
                    '盈虧幅度': profit_pct
                })
                self.temp_buy_price = None
                self.holding_since = None
                self.holding_price = None

# --- 2. 具體策略 (升級：捕捉指標數值) ---
class DynamicSmaStrategy(BaseStrategy):
    params = (('fast', 10), ('slow', 50))
    def __init__(self):
        super().__init__()
        self.fast_ma = bt.indicators.SMA(self.data.close, period=self.params.fast)
        self.slow_ma = bt.indicators.SMA(self.data.close, period=self.params.slow)
        self.crossover = bt.indicators.CrossOver(self.fast_ma, self.slow_ma)
    def next(self):
        # 捕捉數值
        fast_val = self.fast_ma[0]
        slow_val = self.slow_ma[0]
        diff = fast_val - slow_val
        self.indicator_snapshot = f"快 {fast_val:.2f} / 慢 {slow_val:.2f} (差 {diff:+.2f})"

        if self.crossover > 0: self.signal_today = "BUY"
        elif self.crossover < 0: self.signal_today = "SELL"
        else: self.signal_today = "WAIT"
        
        if not self.position and self.crossover > 0: self.buy()
        elif self.crossover < 0: self.close()

class DynamicEmaStrategy(BaseStrategy):
    params = (('fast', 10), ('slow', 50))
    def __init__(self):
        super().__init__()
        self.fast_ma = bt.indicators.EMA(self.data.close, period=self.params.fast)
        self.slow_ma = bt.indicators.EMA(self.data.close, period=self.params.slow)
        self.crossover = bt.indicators.CrossOver(self.fast_ma, self.slow_ma)
    def next(self):
        fast_val = self.fast_ma[0]
        slow_val = self.slow_ma[0]
        diff = fast_val - slow_val
        self.indicator_snapshot = f"快 {fast_val:.2f} / 慢 {slow_val:.2f} (差 {diff:+.2f})"

        if self.crossover > 0: self.signal_today = "BUY"
        elif self.crossover < 0: self.signal_today = "SELL"
        else: self.signal_today = "WAIT"
        
        if not self.position and self.crossover > 0: self.buy()
        elif self.crossover < 0: self.close()

class DynamicRsiStrategy(BaseStrategy):
    params = (('period', 14), ('lower', 30), ('upper', 70))
    def __init__(self):
        super().__init__()
        self.rsi = bt.indicators.RSI(self.data.close, period=self.params.period)
    def next(self):
        rsi_val = self.rsi[0]
        # 顯示當前值與觸發點的距離
        if rsi_val < self.params.lower:
            dist = self.params.lower - rsi_val
            self.indicator_snapshot = f"RSI: {rsi_val:.1f} (已低於買點 {self.params.lower})"
        elif rsi_val > self.params.upper:
            dist = rsi_val - self.params.upper
            self.indicator_snapshot = f"RSI: {rsi_val:.1f} (已高於賣點 {self.params.upper})"
        else:
            self.indicator_snapshot = f"RSI: {rsi_val:.1f} (區間 {self.params.lower}-{self.params.upper})"

        if self.rsi < self.params.lower: self.signal_today = "BUY"
        elif self.rsi > self.params.upper: self.signal_today = "SELL"
        else: self.signal_today = "WAIT"

        if not self.position and self.rsi < self.params.lower: self.buy()
        elif self.rsi > self.params.upper: self.close()

class DynamicMacdStrategy(BaseStrategy):
    params = (('fast', 12), ('slow', 26), ('signal', 9))
    def __init__(self):
        super().__init__()
        self.macd = bt.indicators.MACD(self.data.close, period_me1=self.params.fast, period_me2=self.params.slow, period_signal=self.params.signal)
        self.crossover = bt.indicators.CrossOver(self.macd.macd, self.macd.signal)
    def next(self):
        dif = self.macd.macd[0]
        dea = self.macd.signal[0]
        macd_bar = dif - dea
        self.indicator_snapshot = f"DIF {dif:.2f} / DEA {dea:.2f} (柱 {macd_bar:+.2f})"

        if self.crossover > 0: self.signal_today = "BUY"
        elif self.crossover < 0: self.signal_today = "SELL"
        else: self.signal_today = "WAIT"

        if not self.position and self.crossover > 0: self.buy()
        elif self.crossover < 0: self.close()

# --- 3. 輔助功能 ---
def generate_guide(strat_name, params):
    if isinstance(params, str):
        try: params = eval(params)
        except: pass
    if "SMA" in strat_name:
        return f"【SMA 均線】快{params.get('fast')} / 慢{params.get('slow')}\n口訣：金叉買，死叉賣。"
    elif "EMA" in strat_name:
        return f"【EMA 指數均線】快{params.get('fast')} / 慢{params.get('slow')}\n口訣：金叉買，死叉賣 (反應快)。"
    elif "RSI" in strat_name:
        return f"【RSI 震盪】區間 {params.get('lower')} - {params.get('upper')}\n口訣：跌破{params.get('lower')}買，突破{params.get('upper')}賣。"
    elif "MACD" in strat_name:
        return f"【MACD 動能】{params.get('fast')}-{params.get('slow')}-{params.get('signal')}\n口訣：DIF向上金叉買入。"
    return ""

def load_history():
    if os.path.exists(HISTORY_FILE):
        try: return pd.read_csv(HISTORY_FILE)
        except: return pd.DataFrame()
    return pd.DataFrame()

def save_to_history(new_results):
    old_df = load_history()
    new_df = pd.DataFrame(new_results)
    if not old_df.empty:
        combined = pd.concat([old_df, new_df])
        combined = combined.drop_duplicates(subset=['ticker'], keep='last')
    else:
        combined = new_df
    combined.to_csv(HISTORY_FILE, index=False)
    return combined

@st.cache_data(ttl=3600)
def download_data(ticker):
    end_date = datetime.datetime.now()
    start_date = end_date - datetime.timedelta(days=3*365)
    try:
        df = yf.download(ticker, start=start_date, end=end_date, progress=False, auto_adjust=False)
        if df.empty: return None
        if isinstance(df.columns, pd.MultiIndex): df.columns = df.columns.get_level_values(0)
        if 'Adj Close' in df.columns: df['Close'] = df['Adj Close']
        return df
    except: return None

# --- 4. 核心邏輯 ---
def test_params(strategy_cls, data, is_hk, **kwargs):
    cerebro = bt.Cerebro()
    cerebro.addstrategy(strategy_cls, **kwargs)
    cerebro.adddata(data)
    cerebro.broker.setcash(100000.0)
    cerebro.addsizer(bt.sizers.PercentSizer, percents=95)
    cerebro.broker.setcommission(commission=0.0015 if is_hk else 0.0005)
    
    cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name='sharpe', riskfreerate=0.0, timeframe=bt.TimeFrame.Days, compression=1)
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name='drawdown')
    
    results = cerebro.run()
    strat = results[0]
    
    final_val = cerebro.broker.getvalue()
    roi = (final_val - 100000) / 100000 * 100
    d_sharpe = strat.analyzers.sharpe.get_analysis()['sharperatio']
    a_sharpe = d_sharpe * (252**0.5) if d_sharpe is not None else -99.9
    max_dd = strat.analyzers.drawdown.get_analysis()['max']['drawdown']
    
    trades = strat.closed_trades
    total_trades = len(trades)
    won_trades = len([t for t in trades if t['盈虧幅度'] > 0])
    win_rate = (won_trades / total_trades * 100) if total_trades > 0 else 0.0
    
    return {
        'roi': roi, 'sharpe': a_sharpe, 'max_dd': max_dd, 
        'params': kwargs, 'holding_since': strat.holding_since, 
        'holding_price': strat.holding_price, 'closed_trades': trades,
        'total_trades': total_trades, 'win_rate': win_rate,
        'signal_today': strat.signal_today,
        'indicator_snapshot': strat.indicator_snapshot # 🔥 返回指標快照
    }

def analyze_stock(ticker):
    ticker = ticker.strip().upper()
    is_hk = ticker.endswith('.HK')
    market = "HK" if is_hk else "US"
    df = download_data(ticker)
    if df is None: return None
    
    price_col = 'Close'
    roll_max = df[price_col].cummax()
    bh_max_dd = ((df[price_col] / roll_max) - 1.0).min() * 100
    bh_roi = (df[price_col].iloc[-1] - df[price_col].iloc[0]) / df[price_col].iloc[0] * 100
    last_close = df['Close'].iloc[-1]
    data = bt.feeds.PandasData(dataname=df)
    
    # 回測參數池 (可根據需求微調)
    strategies = [
        (DynamicSmaStrategy, 'SMA', [{'fast': f, 'slow': s} for f in [10, 20] for s in [50, 60]]),
        (DynamicEmaStrategy, 'EMA', [{'fast': f, 'slow': s} for f in [12, 20] for s in [50]]),
        (DynamicRsiStrategy, 'RSI', [{'period': 14, 'lower': l, 'upper': h} for l in [25, 30] for h in [70, 75]]),
        (DynamicMacdStrategy, 'MACD', [{'fast': 12, 'slow': 26, 'signal': 9}])
    ]
    
    best_score = -9999
    winner = None
    for cls, name, param_list in strategies:
        for p in param_list:
            res = test_params(cls, data, is_hk, **p)
            if res['sharpe'] > best_score:
                best_score = res['sharpe']
                winner = res
                winner.update({'name': name, 'cls': cls})
    
    if winner:
        winner['ticker'] = ticker
        winner['market'] = market
        winner['bh_max_dd'] = bh_max_dd
        winner['bh_roi'] = bh_roi
        winner['last_close'] = last_close
        winner['last_update'] = datetime.datetime.now().strftime("%Y-%m-%d")
        if winner['holding_since']:
            unrealized = (last_close - winner['holding_price']) / winner['holding_price'] * 100
            winner['status_display'] = f"🟢 持有 ({unrealized:+.1f}%)"
        else:
            winner['status_display'] = "⚪ 空倉"
        # 清理
        del winner['closed_trades']
        del winner['cls']
        del winner['indicator_snapshot'] # 歷史庫存儲不需要存當天的快照，佔空間且無意義
        return winner
    return None

# --- 5. 快速信號檢測 (V5.2 升級版) ---
def check_signals_for_watchlist(watchlist):
    results = []
    for index, row in watchlist.iterrows():
        ticker = row['ticker']
        strategy_name = row['name']
        params = row['params']
        if isinstance(params, str):
            try: params = eval(params)
            except: continue
        
        if strategy_name == 'SMA': cls = DynamicSmaStrategy
        elif strategy_name == 'EMA': cls = DynamicEmaStrategy
        elif strategy_name == 'RSI': cls = DynamicRsiStrategy
        elif strategy_name == 'MACD': cls = DynamicMacdStrategy
        else: continue
        
        df = download_data(ticker)
        if df is None: continue
        data = bt.feeds.PandasData(dataname=df)
        is_hk = ticker.endswith('.HK')
        res = test_params(cls, data, is_hk, **params)
        
        signal = res['signal_today']
        snapshot = res['indicator_snapshot'] # 🔥 獲取數值快照
        
        last_close = df['Close'].iloc[-1]
        prev_close = df['Close'].iloc[-2]
        change_pct = (last_close - prev_close) / prev_close * 100
        
        sig_icon = "➖"
        if signal == "BUY": sig_icon = "🔥 買入"
        elif signal == "SELL": sig_icon = "⚠️ 賣出"
        elif res['holding_since']: sig_icon = "🟢 持倉"
        else: sig_icon = "⚪ 觀望"

        results.append({
            '代碼': ticker,
            '策略': strategy_name,
            '最新價': f"{last_close:.2f} ({change_pct:+.2f}%)",
            '今日信號': sig_icon,
            '📊 指標現況 & 觸發條件': snapshot, # 🔥 新增詳情列
            'raw_signal': signal
        })
    return pd.DataFrame(results)

# --- 6. 網頁主程式 ---
def main():
    st.title("🏦 AI 量化數據庫 (Pro V5.2)")
    
    tab1, tab2, tab3, tab4 = st.tabs(["📡 每日信號雷達 (含數值)", "🚀 新增掃描", "📚 歷史總庫 & 筆記", "📅 代碼清單"])
    
    # --- Tab 1: 每日信號雷達 ---
    with tab1:
        st.markdown("#### ⚡ 實時信號與指標詳情")
        history_df = load_history()
        if history_df.empty:
            st.warning("數據庫為空，請先到「新增掃描」加入股票。")
        else:
            all_tickers = history_df['ticker'].tolist()
            selected = st.multiselect("選擇監控股票", all_tickers, default=all_tickers)
            
            if st.button("🔄 立即分析今日盤勢", type="primary", use_container_width=True):
                with st.spinner("正在計算指標數值..."):
                    target_rows = history_df[history_df['ticker'].isin(selected)]
                    signal_df = check_signals_for_watchlist(target_rows)
                    
                    if not signal_df.empty:
                        # 排序：買賣信號優先
                        signal_df['sort_key'] = signal_df['raw_signal'].map({'BUY': 0, 'SELL': 1, 'WAIT': 2})
                        signal_df = signal_df.sort_values('sort_key').drop(columns=['sort_key', 'raw_signal'])
                        
                        st.dataframe(
                            signal_df, 
                            use_container_width=True, 
                            hide_index=True,
                            column_config={
                                "今日信號": st.column_config.TextColumn("信號", help="🔥=買入, ⚠️=賣出"),
                                "📊 指標現況 & 觸發條件": st.column_config.TextColumn("指標詳情 (操作依據)", width="large")
                            }
                        )
                        
                        try:
                            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                            s.connect(("8.8.8.8", 80))
                            ip = s.getsockname()[0]
                            s.close()
                            st.caption(f"📱 手機監控網址: http://{ip}:8501")
                        except: pass
                    else:
                        st.info("無法獲取數據。")

    # --- Tab 2: 新增掃描 ---
    with tab2:
        st.markdown("#### 批量回測新股票")
        tickers_input = st.text_area("輸入代碼 (逗號分隔)", height=100, placeholder="AAPL, 0700.HK")
        run_btn = st.button("🚀 執行回測並存檔", use_container_width=True)
        force_rerun = st.checkbox("強制重測已存在的股票")
        
        if run_btn:
            input_list = [t.strip() for t in tickers_input.replace('\n', ',').split(',') if t.strip()]
            input_list = list(set(input_list))
            history_df = load_history()
            
            to_run = []
            for t in input_list:
                if not history_df.empty and t in history_df['ticker'].values and not force_rerun:
                    continue
                to_run.append(t)
            
            if to_run:
                my_bar = st.progress(0)
                results = []
                for i, ticker in enumerate(to_run):
                    res = analyze_stock(ticker)
                    if res: results.append(res)
                    my_bar.progress((i + 1) / len(to_run))
                
                if results:
                    save_to_history(results)
                    st.success(f"已存入 {len(results)} 筆新數據！")
            else:
                st.info("所有股票都已在數據庫中。")

    # --- Tab 3: 歷史總庫 ---
    with tab3:
        df_hist = load_history()
        if df_hist.empty:
            st.info("數據庫為空。")
        else:
            st.markdown("#### 🔍 全局數據對比")
            col_f1, col_f2 = st.columns(2)
            with col_f1:
                mkt_filter = st.multiselect("市場篩選", ["US", "HK"], default=["US", "HK"])
            with col_f2:
                sort_by = st.selectbox("排序", ["sharpe", "roi", "win_rate"], index=0)
            
            df_view = df_hist[df_hist['market'].isin(mkt_filter)].copy()
            df_view = df_view.sort_values(by=sort_by, ascending=False).reset_index(drop=True)
            
            st.dataframe(
                df_view[['ticker', 'market', 'name', 'sharpe', 'roi', 'bh_roi', 'total_trades', 'win_rate', 'max_dd', 'status_display']],
                use_container_width=True,
                column_config={
                    "sharpe": st.column_config.NumberColumn("夏普", format="%.2f"),
                    "roi": st.column_config.NumberColumn("策略回報", format="%.2f%%"),
                    "bh_roi": st.column_config.NumberColumn("B&H回報", format="%.2f%%"),
                    "win_rate": st.column_config.NumberColumn("勝率", format="%.1f%%")
                }
            )
            
            st.divider()
            st.subheader("📝 策略筆記生成器")
            all_tickers_hist = df_view['ticker'].tolist()
            selected_notes = st.multiselect("勾選股票生成筆記", all_tickers_hist)
            
            if selected_notes:
                note_text = ""
                for t in selected_notes:
                    row = df_view[df_view['ticker'] == t].iloc[0]
                    guide = generate_guide(row['name'], row['params'])
                    note_text += f"=== {t} ===\n策略：{row['name']} | 夏普：{row['sharpe']:.2f}\n{guide}\n\n"
                st.text_area("📋 複製內容：", value=note_text, height=200)

    # --- Tab 4: 代碼清單 ---
    with tab4:
        st.markdown("### 📋 批量回測代碼清單")
        st.info("直接複製下方代碼塊，貼到「新增掃描」分頁即可。")
        
        st.markdown("**1. 🤖 AI 與半導體 (強勢股)**")
        st.code("NVDA, AMD, AVGO, TSM, MU, QCOM, AMAT, LRCX, ARM, INTC, TXN, ADI, MRVL, SMCI")
        
        st.markdown("**2. ☁️ 大型科技與軟體 (SaaS)**")
        st.code("MSFT, AAPL, GOOGL, AMZN, META, CRM, ADBE, ORCL, NOW, IBM, INTU, SNOW, PLTR, UBER")
        
        st.markdown("**3. 🏦 金融巨頭**")
        st.code("JPM, BAC, V, MA, WFC, C, GS, MS, AXP, BLK, SCHW, USB, PYPL, COF")
        
        st.markdown("**4. 🛒 消費與零售 (防禦)**")
        st.code("WMT, COST, HD, PG, KO, PEP, MCD, SBUX, NKE, DIS, TGT, LOW, CL, PM")
        
        st.markdown("**5. 💊 醫療與製藥**")
        st.code("LLY, NVO, JNJ, UNH, ABBV, MRK, PFE, AMGN, BMY, GILD, TMO, DHR, CVS, ISRG")
        
        st.markdown("**6. 🎢 高波動概念**")
        st.code("TSLA, COIN, MSTR, MARA, RIOT, HOOD, SQ, DKNG, RBLX, U, NET, CVNA, AFRM, SOFI")
        
        st.markdown("**7. 🇭🇰 港股精選**")
        st.code("0700.HK, 9988.HK, 3690.HK, 0005.HK, 1299.HK, 0939.HK, 0941.HK, 0388.HK, 2318.HK, 2015.HK, 1810.HK, 1211.HK")

if __name__ == "__main__":
    main()