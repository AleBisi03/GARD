#--------------------APERTURA LIBRERIE------------------------------------------------
import os
import datetime as dt
from dotenv import load_dotenv
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import LimitOrderRequest, MarketOrderRequest
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.data.enums import DataFeed
import pandas as pd
from ta.momentum import RSIIndicator
import hashlib
#-------------------------------------------------------------------------------------

#--------------------COLLEGAMENTO AD ALPACA------------------------------------------------
load_dotenv()
API_KEY = os.getenv("ALPACA_API_KEY")
API_SECRET = os.getenv("ALPACA_API_SECRET")
client = TradingClient(API_KEY, API_SECRET, paper=True)

# Client per i dati
data_client = StockHistoricalDataClient(API_KEY, API_SECRET)

# Verifica saldo
account = client.get_account()
print(f"Saldo disponibile: {account.cash}")
#----------------------------------------------------------------------------------------------

#--------------------LETTURA AZIONI------------------------------------------------
file_csv = "azioni.csv"
azioni_df = pd.read_csv(file_csv)  # file CSV nella stessa cartella
print("Colonne trovate nel CSV:", azioni_df.columns.tolist())
stocks = azioni_df["Symbol"].tolist()
file_hash_txt = "hash_azioni.txt"
#----------------------------------------------------------------------------------------------

#------------CONTROLLO ESISTANO TUTTE---------------------------
def CancNonEsistenti(file_csv):
    ticker_validi = []
    azioni_df = pd.read_csv(file_csv)

    for symbol in azioni_df["Symbol"]:
        try:
            data = get_data_alpaca(symbol, days=5)
            if data.empty:
                print(f">>> Ticker non valido o dati insufficienti: {symbol}")
                continue

            close_prices = data['close']
            rsi_series = RSIIndicator(close_prices).rsi()
            if rsi_series.empty:
                print(f">>> RSI non calcolabile per {symbol}")
                continue

            ticker_validi.append(symbol)

        except Exception as e:
            print(f">>> Errore per {symbol}: {e}")

    azioni_df_validi = pd.DataFrame(ticker_validi, columns=["Symbol"])
    azioni_df_validi.to_csv("azioni.csv", index=False)
    print("CSV aggiornato con solo ticker validi.")

    return azioni_df_validi, azioni_df_validi["Symbol"].tolist()

# Funzione hash
def calcola_hash(file_path):
    with open(file_path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()

#--------------------FUNZIONE DATI ALPACA-----------------------
def get_data_alpaca(symbol, days=30):
    """Scarica dati daily di un titolo da Alpaca"""
    end = dt.datetime.now()
    start = end - dt.timedelta(days=days)

    request_params = StockBarsRequest(
        symbol_or_symbols=symbol,
        timeframe=TimeFrame.Day,
        start=start,
        end=end,
        feed=DataFeed.IEX 
    )

    bars = data_client.get_stock_bars(request_params).df

    if isinstance(bars.index, pd.MultiIndex):
        bars = bars.xs(symbol, level=0)

    return bars
#---------------------------------------------------------------

# Calcola hash attuale del CSV
hash_attuale = calcola_hash(file_csv)

if os.path.exists(file_hash_txt):
    with open(file_hash_txt, "r") as f:
        hash_vecchio = f.read().strip()
else:
    hash_vecchio = None

if hash_vecchio != hash_attuale:
    print("CSV modificato → rifare la verifica ticker")
    azioni_df, stocks = CancNonEsistenti(file_csv)
else:
    print("CSV non modificato → salto la verifica ticker")

with open(file_hash_txt, "w") as f:
    f.write(hash_attuale)

#--------------------PARAMETRI TRADING------------------------------------------------
RSI_BUY_THRESHOLD = 40
RSI_SELL_THRESHOLD = 70
QTY = 1
AVAILABLE_CASH = float(account.cash)
PERIODO_BREAKOUT = 10
LIQUIDITA_EXTRA = 0.2
#----------------------------------------------------------------------------------------------

#--------------------ANALISI E COMPRA------------------------------------------------
buy_list = []
analisi = []

def calcola_gain_loss(data):
    returns = data['close'].pct_change().dropna()
    guadagni = returns[returns > 0]
    perdita = returns[returns < 0]

    gain_mean = guadagni.mean() if not guadagni.empty else 0
    loss_mean = perdita.mean() if not perdita.empty else 0

    return round(gain_mean * 100, 2), round(loss_mean * 100, 2)

for symbol in stocks:
    data = get_data_alpaca(symbol, days=30)
    if data.empty:
        print(f">>> Nessun dato valido per {symbol}")
        continue

    close_prices = data['close']
    volume_series = data['volume']

    rsi_series = RSIIndicator(close_prices).rsi()
    last_rsi = rsi_series.iloc[-1]
    last_close = close_prices.iloc[-1]

    breakout = last_close > close_prices[-PERIODO_BREAKOUT:].max()
    volume_ok = volume_series.iloc[-1] > volume_series[-PERIODO_BREAKOUT:].mean()

    gain_mean, loss_mean = calcola_gain_loss(data)

    buy_signal = (last_rsi < RSI_BUY_THRESHOLD) or (breakout and volume_ok)

    print(f"{symbol}: Ultimo prezzo {last_close:.2f}, RSI {last_rsi:.2f}, "
          f"Breakout {breakout}, Volume OK {volume_ok}")

    if buy_signal:
        print(f">>> {symbol} consigliata per acquisto!")
        buy_list.append((symbol, last_close))

    analisi.append({
        "Symbol": symbol,
        "Ultimo Prezzo": round(last_close, 2),
        "RSI": round(last_rsi, 2),
        "Breakout": breakout,
        "Volume OK": volume_ok,
        "Guadagno medio %": gain_mean,
        "Perdita media %": loss_mean
    })

df_analisi = pd.DataFrame(analisi)
df_analisi.to_excel("analisi_output.xlsx", index=False)
print("Risultati salvati in analisi_output.xlsx")

print(f"-------------------Elenco posizioni da aprire-----------------------")
print(buy_list)
print(f"-----------------------------------------------------------------")

# Esecuzione ordini con LIMIT
for symbol, last_close in buy_list:
    limit_price = round(last_close * 1.01, 2)  # max 1% sopra l’ultimo prezzo
    QTY = round((AVAILABLE_CASH * 0.1) / last_close)
    order = LimitOrderRequest(
        symbol=symbol,
        qty = QTY,
        side="buy",
        limit_price=limit_price,
        time_in_force="gtc"
    )
    client.submit_order(order)
    print(f"Ordine LIMIT inviato per {symbol} a max {limit_price}")
#----------------------------------------------------------------------------------------------

#--------------------GESTIONE POSIZIONI / VENDITA-----------------------------------------
positions = client.get_all_positions()

if len(positions) > 0:
    total_value = sum([float(p.market_value) for p in positions])
    necessita_liquidita = (AVAILABLE_CASH / total_value) < LIQUIDITA_EXTRA
else:
    necessita_liquidita = False

for position in positions:
    data = get_data_alpaca(position.symbol, days=30)
    last_close = data['close'].iloc[-1]
    rsi_series = RSIIndicator(data['close']).rsi()
    last_rsi = rsi_series.iloc[-1]
    unrealized_pl = float(position.unrealized_pl)

    sell_signal = (last_rsi > RSI_SELL_THRESHOLD)
    sell_for_liquidita = necessita_liquidita and (unrealized_pl > 0)

    if sell_signal or sell_for_liquidita:
        order = MarketOrderRequest(
            symbol=position.symbol,
            qty=position.qty,
            side="sell",
            time_in_force="gtc"
        )
        client.submit_order(order)
        print(f">>> Ordine di vendita inviato per {position.symbol}")

    print(f"Simbolo: {position.symbol}")
    print(f"Quantità: {position.qty}")
    print(f"Prezzo medio di acquisto: {position.avg_entry_price}")
    print(f"Prezzo attuale: {last_close}")
    print(f"Valore di mercato: {position.market_value}")
    print(f"Guadagno / Perdita non realizzato: {position.unrealized_pl}")
    print("-" * 30)

input("premi invio per proseguire")
