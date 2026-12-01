"""Avisos gratis en la PC para "Sistema Will" (oro, NASDAQ, Dow). Educativo, no es consejo de inversión.

Cada 2 minutos baja velas de 5 min de futuros desde Yahoo (GC=F oro, NQ=F NASDAQ, YM=F Dow),
revisa las reglas y muestra una notificación de Windows cuando hay setup:
  - NR7 (oro y NASDAQ): al empezar el día NY, si ayer fue NR7 -> niveles para órdenes stop.
  - FVG 15 min (NASDAQ y Dow): patrón entre 08:30 y 12:00 NY -> orden límite (vale 12 velas = 3 h).
  - Cruce EMA 9/21 + EMA 200 en 1 h, solo compras (oro): entrada y aviso de salida.
  - EMA 21/89 + RSI + ATR en 4 h, solo compras (oro): cuando aparece el setup.
  - Noticias: cada día hábil desde las 6:00 NY, las noticias fuertes de EE. UU. del día (Forex Factory).
La cascada de 3 min no va: los datos gratis llegan con ~10 min de demora (3 velas tarde).
Los precios son de futuros: difieren un poco del CFD. Los niveles exactos, en TradingView con Sistema Will.

Uso: py alertas.py          (deja la ventana abierta durante la sesión)
     py alertas.py --prueba (autoprueba + notificación de ejemplo)
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
ESTADO = HERE / "estado_alertas.json"
REGISTRO = HERE / "registro_alertas.txt"
NY = "America/New_York"
MERCADOS = {"GC=F": "Oro", "NQ=F": "NASDAQ", "YM=F": "Dow Jones"}
APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"


# ---------------------------------------------------------------- Telegram
CHAT_FILE = HERE / "telegram_chat.txt"
NUBE = "--nube" in sys.argv  # corriendo en GitHub Actions: solo Telegram, sin Windows
REPO_FILE = HERE / "github_repo.txt"  # "usuario/repo" de los avisos en GitHub (para la señal de vida)
PAUSA_SEG = 600  # GitHub calla si la PC dio señal de vida hace menos de 10 min


def tg_token():
    """Token del bot: variable de usuario TELEGRAM_BOT_TOKEN (nunca se imprime ni se guarda aquí)."""
    t = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not t:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                t = winreg.QueryValueEx(k, "TELEGRAM_BOT_TOKEN")[0]
        except OSError:
            t = None
    return t


def tg_api(metodo, datos=None):
    import urllib.parse
    import urllib.request
    url = f"https://api.telegram.org/bot{tg_token()}/{metodo}"
    body = urllib.parse.urlencode(datos).encode() if datos else None
    with urllib.request.urlopen(url, data=body, timeout=20) as r:
        return json.loads(r.read().decode())


def tg_chat():
    """Id del chat: se toma del último mensaje que el usuario le mandó al bot y se guarda en telegram_chat.txt."""
    if os.environ.get("TELEGRAM_CHAT_ID"):
        return os.environ["TELEGRAM_CHAT_ID"]
    if CHAT_FILE.exists():
        return CHAT_FILE.read_text().strip()
    if not tg_token():
        return None
    res = tg_api("getUpdates").get("result", [])
    chats = [u["message"]["chat"]["id"] for u in res if "message" in u]
    if not chats:
        return None
    CHAT_FILE.write_text(str(chats[-1]))
    return str(chats[-1])


def tg_foto(chat, png, texto):
    """Manda una foto con texto (multipart, sin librerías extra)."""
    import urllib.request
    import uuid
    b = uuid.uuid4().hex
    nl = "\r\n"
    campo = lambda n, v: f'--{b}{nl}Content-Disposition: form-data; name="{n}"{nl}{nl}{v}{nl}'.encode()
    partes = [campo("chat_id", chat), campo("caption", texto[:1000]),
              f'--{b}{nl}Content-Disposition: form-data; name="photo"; filename="grafico.png"{nl}Content-Type: image/png{nl}{nl}'.encode(),
              Path(png).read_bytes(), f"{nl}--{b}--{nl}".encode()]
    req = urllib.request.Request(f"https://api.telegram.org/bot{tg_token()}/sendPhoto", data=b"".join(partes),
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode()).get("ok", False)


def carpetas_fotos():
    """Donde MT5 (programa SistemaWill_Avisos) deja las fotos del gráfico con zonas."""
    base = Path(os.environ.get("APPDATA", "")) / "MetaQuotes" / "Terminal"
    return list(base.glob("*/MQL5/Files/SistemaWill_fotos"))


def enviar_fotos(carpetas=None):
    """Manda a Telegram cada foto que ya tiene su .txt (MT5 lo escribe al final) y borra los dos archivos."""
    chat = None
    for d in carpetas if carpetas is not None else carpetas_fotos():
        for txt in sorted(d.glob("*.txt")):
            png = txt.with_suffix(".png")
            vieja = time.time() - txt.stat().st_mtime > 3600
            if png.exists() and not vieja:
                chat = chat or tg_chat()
                if not chat:
                    return
                try:
                    if not tg_foto(chat, png, txt.read_text(encoding="utf-8", errors="replace")):
                        continue
                except Exception as e:
                    print("Foto a Telegram: no se pudo enviar", type(e).__name__, flush=True)
                    continue  # se reintenta en la próxima vuelta (hasta 1 h)
            txt.unlink(missing_ok=True)
            png.unlink(missing_ok=True)


def tg_enviar(titulo, texto):
    chat = tg_chat()
    if chat:
        tg_api("sendMessage", {"chat_id": chat, "text": f"{titulo}\n{texto}"})
    return bool(chat)


# ---------------------------------------------------------------- notificación
def notificar(titulo, texto):
    linea = f"{datetime.now():%Y-%m-%d %H:%M} | {titulo} | {texto}"
    print(linea, flush=True)
    with open(REGISTRO, "a", encoding="utf-8") as f:
        f.write(linea + "\n")
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$x = $t.GetElementsByTagName('text');"
        "$x.Item(0).AppendChild($t.CreateTextNode($env:AVISO_TITULO)) > $null;"
        "$x.Item(1).AppendChild($t.CreateTextNode($env:AVISO_TEXTO)) > $null;"
        "$n = [Windows.UI.Notifications.ToastNotification]::new($t);"
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{APP_ID}').Show($n)"
    )
    env = dict(os.environ, AVISO_TITULO=titulo, AVISO_TEXTO=texto)  # el texto va por variable, no dentro del comando
    try:
        if not NUBE:
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, timeout=20, capture_output=True)
    except Exception as e:
        print("No se pudo mostrar la notificación:", e)
    try:
        if tg_token() and not tg_enviar(titulo, texto):
            print("Telegram: falta que le escribas 'hola' a tu bot para saber a qué chat mandar.", flush=True)
    except Exception as e:
        print("No se pudo mandar a Telegram:", type(e).__name__, flush=True)  # sin detalles: la URL lleva el token
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        pass


# ---------------------------------------------------------------- datos
def bajar(tk):
    import yfinance as yf
    d = yf.download(tk, interval="5m", period="60d", progress=False, auto_adjust=False)
    d.columns = [c[0] if isinstance(c, tuple) else c for c in d.columns]
    d = d[["Open", "High", "Low", "Close"]].dropna()
    d.index = pd.to_datetime(d.index, utc=True).tz_convert(NY).tz_localize(None)  # hora NY local
    return d


def velas(d5, regla):
    """Velas cerradas por reloj de NY. regla: '15min', '1h', '4h' (1,5,9… h)."""
    if regla == "4h":
        key = (d5.index - pd.Timedelta(hours=1)).floor("4h") + pd.Timedelta(hours=1)
    else:
        key = d5.index.floor(regla)
    g = d5.groupby(key)
    v = pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(),
                      "Low": g["Low"].min(), "Close": g["Close"].last(), "n": g["Open"].size()})
    return v


def cerradas(v, minutos, ahora):
    """Quita la vela que todavía no cerró."""
    return v[v.index + pd.Timedelta(minutes=minutos) <= ahora]


# ---------------------------------------------------------------- reglas (iguales al backtest y a Sistema Will)
def nr7_hoy(d5, hoy):
    """Si el último día completo (días NY 00–24 h con más de 100 velas de 5 min) fue NR7, devuelve (máx, mín)."""
    dias = d5[d5.index.normalize() < hoy].groupby(d5.index[d5.index.normalize() < hoy].normalize())
    r = pd.DataFrame({"hi": dias["High"].max(), "lo": dias["Low"].min(), "n": dias["High"].size()})
    r = r[r.n > 100]
    if len(r) < 7:
        return None
    ult = r.iloc[-7:]
    rangos = ult.hi - ult.lo
    if rangos.iloc[-1] <= rangos.min():
        return float(ult.hi.iloc[-1]), float(ult.lo.iloc[-1])
    return None


def fvg_ultima(v15):
    """FVG en la última vela cerrada de 15 min (vela i), con i empezando entre 08:30 y 12:00 NY."""
    if len(v15) < 24:
        return None
    h, l, o, c = (v15[k].values for k in ("High", "Low", "Open", "Close"))
    t = v15.index[-1]
    mins = t.hour * 60 + t.minute
    if not (510 <= mins < 720):
        return None
    i = len(v15) - 1
    rng = h - l
    prom = rng[i - 22:i - 2].mean()
    if rng[i - 1] < 1.5 * prom:
        return None
    if h[i - 2] < l[i] and c[i - 1] > o[i - 1]:
        lado, e, sl = 1, (h[i - 2] + l[i]) / 2, l[i - 2]
    elif l[i - 2] > h[i] and c[i - 1] < o[i - 1]:
        lado, e, sl = -1, (l[i - 2] + h[i]) / 2, h[i - 2]
    else:
        return None
    if (e - sl) * lado <= 0:
        return None
    return lado, e, sl, e + 2 * (e - sl) * lado


def ema_1h(v1):
    """(evento, precio, sl): 'entrada' si EMA 9 cruza sobre EMA 21 con cierre sobre EMA 200; 'salida' si cruza bajo."""
    c = v1["Close"]
    e9, e21, e200 = (c.ewm(span=s, adjust=False).mean() for s in (9, 21, 200))
    if len(c) < 210:
        return None
    if e9.iloc[-1] > e21.iloc[-1] and e9.iloc[-2] <= e21.iloc[-2] and c.iloc[-1] > e200.iloc[-1]:
        return "entrada", float(c.iloc[-1]), float(v1["Low"].iloc[-11:].min())
    if e9.iloc[-1] < e21.iloc[-1] and e9.iloc[-2] >= e21.iloc[-2]:
        return "salida", float(c.iloc[-1]), None
    return None


def lado_ema(v, n=50):
    """+1 si la última vela cerrada está sobre su EMA n, -1 si está debajo (filtro de la FVG del NASDAQ con velas de 1 h)."""
    c = v["Close"]
    return 1 if c.iloc[-1] > c.ewm(span=n, adjust=False).mean().iloc[-1] else -1


def sobre_ema_diaria(d5, hoy, n=20):
    """¿El cierre de ayer (días NY 00-24 h) está sobre la EMA n de los cierres diarios? (filtro del cruce EMA 1 h del oro)"""
    previo = d5[d5.index.normalize() < hoy]
    c = previo["Close"].groupby(previo.index.normalize()).last()
    return bool(c.iloc[-1] > c.ewm(span=n, adjust=False).mean().iloc[-1])


def ema_4h(v4):
    """Setup EMA 21/89 + RSI 55–75 + ATR sobre su media, en la última vela de 4 h (y no en la anterior)."""
    if len(v4) < 120:
        return None
    c, h, l = v4["Close"], v4["High"], v4["Low"]
    e21, e89 = c.ewm(span=21, adjust=False).mean(), c.ewm(span=89, adjust=False).mean()
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rsi = 100 - 100 / (1 + up / dn)
    tr = np.maximum(h - l, np.maximum((h - c.shift()).abs(), (l - c.shift()).abs()))
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    cond = (atr > atr.rolling(20).mean()) & (e21 > e89) & (rsi > 55) & (rsi < 75)
    if cond.iloc[-1] and not cond.iloc[-2]:
        a = float(atr.iloc[-1])
        return float(c.iloc[-1]), float(c.iloc[-1]) - 2 * a, float(c.iloc[-1]) + 4 * a
    return None


# ---------------------------------------------------------------- ciclo
def f(x):
    return f"{x:,.2f}"


CALENDARIO = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"  # calendario público de Forex Factory


def noticias_dia(eventos, dia):
    """Noticias de alto impacto del dólar en la fecha `dia` (NY): lista de (hora 'HH:MM', título)."""
    out = []
    for ev in eventos:
        if ev.get("country") != "USD" or ev.get("impact") != "High":
            continue
        t = pd.Timestamp(ev["date"]).tz_convert(NY)
        if t.date() == dia:
            out.append((f"{t:%H:%M}", ev["title"]))
    return sorted(out)


def aviso_noticias(estado):
    """Una vez por día hábil, desde las 6:00 NY: noticias fuertes de EE. UU. de hoy (regla de FundingPips)."""
    ahora = pd.Timestamp.now(tz=NY)
    k = f"noticias|{ahora.date()}"
    if k in estado or ahora.dayofweek >= 5 or not (6 <= ahora.hour < 16):
        return
    import urllib.request
    req = urllib.request.Request(CALENDARIO, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        lista = noticias_dia(json.load(r), ahora.date())
    if lista:
        lineas = []
        for hora in sorted({h for h, _ in lista}):
            titulos = ", ".join(ti for h, ti in lista if h == hora)
            t = pd.Timestamp(f"{ahora.date()} {hora}")
            lineas.append(f"{hora} · {titulos} · no operar de {t - pd.Timedelta(minutes=5):%H:%M} a {t + pd.Timedelta(minutes=5):%H:%M}")
        notificar("Noticias fuertes hoy (hora NY)", "\n".join(lineas))
    else:
        notificar("Noticias fuertes hoy", "Hoy no hay noticias fuertes de EE. UU.")
    estado[k] = 1


def revisar(estado):
    try:
        aviso_noticias(estado)
    except Exception as e:
        print("Calendario de noticias: no se pudo leer", type(e).__name__, flush=True)
    ahora = pd.Timestamp.now(tz=NY).tz_localize(None) - pd.Timedelta(minutes=10)  # los datos llegan 10 min tarde
    hoy = ahora.normalize()
    for tk, nombre in MERCADOS.items():
        try:
            d5 = cerradas(bajar(tk), 5, ahora)
        except Exception as e:
            print(f"{nombre}: no se pudieron bajar datos ({e})", flush=True)
            continue
        if len(d5) < 500:
            continue
        # NR7 · oro y NASDAQ · un aviso por día
        if tk in ("GC=F", "NQ=F") and ahora.dayofweek != 6:
            k = f"nr7|{tk}|{hoy.date()}"
            r = nr7_hoy(d5, hoy)
            if r and k not in estado:
                hi, lo = r
                notificar(f"NR7 en {nombre}: hoy hay setup",
                          f"Compra si rompe {f(hi)} (SL {f(lo)}), venta si rompe {f(lo)} (SL {f(hi)}). TP 2R, cierre 16:00 NY. "
                          "Precios de futuros: mira los exactos en TradingView.")
                estado[k] = 1
        # FVG 15 min · NASDAQ y Dow · un aviso por día
        if tk in ("NQ=F", "YM=F"):
            v15 = cerradas(velas(d5, "15min"), 15, ahora)
            k = f"fvg|{tk}|{hoy.date()}"
            r = fvg_ultima(v15)
            if r and k not in estado:
                lado, e, sl, tp = r
                # NASDAQ: las FVG llenadas antes de 9:30 NY perdieron en el backtest (PF 0,76)
                ojo = " NASDAQ: si se llena antes de las 9:30, NO la tomes." if tk == "NQ=F" and v15.index[-1].hour * 60 + v15.index[-1].minute < 570 else ""
                # NASDAQ: solo a favor de la EMA 50 de 1 h (backtest PF 1,26 -> 1,55; las de en contra perdían)
                if tk == "NQ=F" and lado != lado_ema(cerradas(velas(d5, "1h"), 60, ahora)):
                    notificar(f"FVG 15 min en {nombre}: NO TOMAR",
                              f"Hay FVG de {'compra' if lado > 0 else 'venta'}, pero va contra la EMA 50 de 1 h. No pongas la orden.")
                else:
                    notificar(f"FVG 15 min en {nombre}: {'COMPRA' if lado > 0 else 'VENTA'}",
                              f"Orden límite {f(e)}, SL {f(sl)}, TP {f(tp)}. Vale 3 h.{ojo} Si cruza la EMA 50 de 1 h antes de llenarse, cancélala. "
                              "Precios de futuros: revisa Sistema Will.")
                estado[k] = 1
        # Oro: EMA 1 h y EMA 21/89 4 h (solo compras)
        if tk == "GC=F":
            v1 = cerradas(velas(d5, "1h"), 60, ahora)
            r = ema_1h(v1)
            if r:
                k = f"ema1h|{r[0]}|{v1.index[-1]}"
                # solo compras con el oro sobre su EMA 20 diaria (backtest PF 1,84 -> 2,35)
                if r[0] == "entrada" and not sobre_ema_diaria(d5, hoy):
                    estado[k] = 1
                if k not in estado and (r[0] == "entrada" or estado.get("ema1h_abierta")):
                    if r[0] == "entrada":
                        notificar("Oro 1 h: cruce EMA 9/21 · COMPRA",
                                  f"Entrada {f(r[1])}, SL {f(r[2])}. Salir cuando la EMA 9 cruce bajo la EMA 21.")
                        estado["ema1h_abierta"] = 1
                    else:
                        notificar("Oro 1 h: SALIR de la compra", "La EMA 9 cruzó bajo la EMA 21.")
                        estado.pop("ema1h_abierta", None)
                    estado[k] = 1
            v4 = cerradas(velas(d5, "4h"), 240, ahora)
            r = ema_4h(v4)
            k = f"ema4h|{v4.index[-1]}"
            if r and k not in estado:
                notificar("Oro 4 h: EMA 21/89 + RSI · COMPRA", f"Entrada {f(r[0])}, SL {f(r[1])}, TP {f(r[2])}.")
                estado[k] = 1
    return estado


# ---------------------------------------------------------------- autoprueba
def autoprueba():
    idx = pd.date_range("2026-11-02 00:00", periods=288 * 8, freq="5min")
    base = pd.DataFrame({"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0}, index=idx)
    # el 8.º día (9 nov) con rango más chico -> NR7 para el día siguiente
    dia8 = base.index.normalize() == pd.Timestamp("2026-11-09")
    base.loc[dia8, ["High", "Low"]] = [100.5, 99.5]
    assert nr7_hoy(base, pd.Timestamp("2026-11-10")) == (100.5, 99.5)
    otro = base.copy()
    otro.loc[dia8, ["High", "Low"]] = [103.0, 97.0]  # el último día con rango grande -> no es NR7
    assert nr7_hoy(otro, pd.Timestamp("2026-11-10")) is None
    # FVG alcista en la vela de las 09:00 NY
    t15 = pd.date_range("2026-11-10 03:00", periods=25, freq="15min")
    v = pd.DataFrame({"Open": 100.0, "High": 100.2, "Low": 99.8, "Close": 100.0}, index=t15)
    v.iloc[-2] = [100.0, 102.0, 99.9, 101.9]   # vela de desplazamiento (rango 2,1 vs ~0,4)
    v.iloc[-1] = [101.9, 102.5, 100.6, 102.3]  # su mínimo 100,6 > máximo de dos velas antes (100,2)
    r = fvg_ultima(v)
    assert r and r[0] == 1 and abs(r[1] - 100.4) < 1e-9 and abs(r[2] - 99.8) < 1e-9, r
    # filtros: EMA 50 de 1 h y EMA 20 diaria
    sube = pd.DataFrame({"Close": np.linspace(100, 200, 80)}, index=pd.date_range("2026-11-01", periods=80, freq="1h"))
    assert lado_ema(sube) == 1 and lado_ema(sube.iloc[::-1].set_axis(sube.index)) == -1
    d5s = pd.DataFrame({"Close": np.repeat(np.linspace(100, 130, 30), 2)}, index=pd.date_range("2026-10-01", periods=60, freq="12h"))
    assert sobre_ema_diaria(d5s, pd.Timestamp("2026-10-31")) and not sobre_ema_diaria(d5s.iloc[::-1].set_axis(d5s.index), pd.Timestamp("2026-10-31"))
    ev = [{"country": "USD", "impact": "High", "title": "Empleo", "date": "2026-12-04T08:30:00-05:00"},
          {"country": "EUR", "impact": "High", "title": "BCE", "date": "2026-12-04T07:45:00-05:00"},
          {"country": "USD", "impact": "Medium", "title": "Otra", "date": "2026-12-04T10:00:00-05:00"},
          {"country": "USD", "impact": "High", "title": "Ayer", "date": "2026-12-03T14:00:00-05:00"}]
    assert noticias_dia(ev, pd.Timestamp("2026-12-04").date()) == [("08:30", "Empleo")]
    assert pausado(1000, 1000 + 120) and not pausado(1000, 1000 + 900)
    hoy_iso = pd.Timestamp.now(tz=NY).date().isoformat()
    p = podar({f"fvg|NQ=F|{hoy_iso}": 1, "nr7|GC=F|2020-01-01": 1, "ema1h_abierta": 1})
    assert set(p) == {f"fvg|NQ=F|{hoy_iso}", "ema1h_abierta"}, p
    # fotos: una sin .png o vieja se borra sin enviar (no llama a Telegram)
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "1.txt").write_text("sin foto", encoding="utf-8")
        enviar_fotos([d])
        assert not list(d.iterdir())
    print("autoprueba OK")


def podar(estado, dias=7):
    """Quita avisos ya enviados de hace más de `dias` días (para que el estado no crezca sin fin)."""
    import re
    corte = (pd.Timestamp.now(tz=NY).tz_localize(None).normalize() - pd.Timedelta(days=dias)).date().isoformat()
    out = {}
    for k, v in estado.items():
        m = re.search(r"\d{4}-\d{2}-\d{2}", k)
        if not m or m.group(0) >= corte:
            out[k] = v
    return out


def latido(estado):
    """PC -> GitHub: 'estoy prendida' + avisos ya enviados, para que GitHub calle y no repita."""
    if not REPO_FILE.exists():
        return
    import shutil
    repo = REPO_FILE.read_text().strip()
    gh = shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"
    try:
        for nombre, valor in (("PC_LATIDO", str(int(time.time()))), ("ESTADO_PC", json.dumps(estado))):
            subprocess.run([gh, "variable", "set", nombre, "--repo", repo, "--body", valor],
                           timeout=30, capture_output=True, check=True)
        global _HABILITADO
        if _HABILITADO != datetime.now().date():  # GitHub apaga los flujos programados tras 60 días sin cambios
            subprocess.run([gh, "workflow", "enable", "avisos.yml", "--repo", repo], timeout=30, capture_output=True)
            _HABILITADO = datetime.now().date()
    except Exception as e:
        print("Señal de vida a GitHub: no se pudo enviar", type(e).__name__, flush=True)


_HABILITADO = None


def pausado(latido_seg, ahora_seg):
    return ahora_seg - latido_seg < PAUSA_SEG


def nube():
    """Una pasada en GitHub Actions. Calla si la PC está activa; si no, revisa y manda a Telegram."""
    lat = int(os.environ.get("PC_LATIDO") or 0)
    if pausado(lat, time.time()):
        print(f"PC activa (señal hace {int(time.time()) - lat} s): GitHub en pausa.")
        return
    estado = json.loads(ESTADO.read_text(encoding="utf-8")) if ESTADO.exists() else {}
    try:
        estado.update(json.loads(os.environ.get("ESTADO_PC") or "{}"))  # lo que ya avisó la PC no se repite
    except ValueError:
        pass
    estado = podar(revisar(estado))
    ESTADO.write_text(json.dumps(estado), encoding="utf-8")
    print("GitHub revisó y quedó al día.")


def main():
    if "--prueba" in sys.argv:
        autoprueba()
        desde = " (desde GitHub)" if os.environ.get("GITHUB_ACTIONS") else ""
        notificar(f"Sistema Will: prueba{desde}", "Si ves este aviso, las notificaciones funcionan.")
        return
    if NUBE:
        nube()
        return
    print("Avisos de Sistema Will activos. Revisa cada 2 minutos. Cierra esta ventana para detenerlos.", flush=True)
    estado = json.loads(ESTADO.read_text(encoding="utf-8")) if ESTADO.exists() else {}
    while True:
        try:
            estado = podar(revisar(estado))
            ESTADO.write_text(json.dumps(estado), encoding="utf-8")
            latido(estado)
            print(f"{datetime.now():%H:%M} revisado", flush=True)
        except Exception as e:
            print("Error en la revisión:", e, flush=True)
        for _ in range(12):  # 2 minutos, mirando cada 10 s si MT5 dejó una foto
            try:
                enviar_fotos()
            except Exception as e:
                print("Error con las fotos:", e, flush=True)
            time.sleep(10)


if __name__ == "__main__":
    main()
