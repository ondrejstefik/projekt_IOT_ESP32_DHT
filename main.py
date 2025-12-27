# ==================================================
# ESP32 + DHT22 + WEB (Chart.js in browser) + JSON/CSV + Adafruit IO (MQTT)
# ==================================================
DEV_MODE = False


# Asynchrónne spracovanie úloh (umožňuje neblokujúci beh programu)
import uasyncio as asyncio
# Práca s GPIO pinmi mikrokontroléra (napr. pripojenie senzora)
from machine import Pin
# Knižnica pre senzor teploty a vlhkosti DHT22
from dht import DHT22
# Sieťové funkcie – pripojenie k Wi-Fi, socket komunikácia
import network, socket
# Časové funkcie (oneskorenia, časové značky)
import time
# Synchronizácia času cez NTP server
import ntptime
# MQTT klient – odosielanie dát do cloudu (napr. Adafruit IO)
from umqtt.simple import MQTTClient
# Správa pamäte (uvoľňovanie RAM)
import gc
# Systémové chybové kódy (napr. EAGAIN)
import errno
# Nízkoúrovňové funkcie zariadenia (reset, info o systéme)
import machine

# =========================
# WIFI
# =========================
# Názov Wi-Fi siete (SSID), ku ktorej sa má ESP32 pripojiť
SSID = "DOPLNIŤ MENO WIFI SIETE"

# Heslo k Wi-Fi sieti
PASSWORD = "HESLO SIETE"


# =========================
# TIMEZONE (Bratislava winter = +1)
# =========================
TZ_OFFSET_HOURS = 1

# =========================
# ADAFRUIT IO (MQTT)
# =========================

# Nastavenie prístupu k službe Adafruit IO (MQTT broker)
# Slúži na odosielanie nameraných hodnôt do cloudu
AIO_USERNAME = "toadie2000"
AIO_KEY = "CHYBA TU KLUC k ADAFRUIT"
AIO_SERVER = "io.adafruit.com"

TEMP_FEED = (AIO_USERNAME + "/feeds/teplota").encode()
HUM_FEED  = (AIO_USERNAME + "/feeds/vlhkost").encode()

# =========================
# SENSOR
# =========================
sensor = DHT22(Pin(23))

# =========================
# DATA
# =========================
temperature = 0.0
humidity = 0.0

MAX_HISTORY = 60          # koľko bodov držíme pre graf/tabuľku
SENSOR_PERIOD_S = 5       # meranie každých 5s
MQTT_PERIOD_S = 30        # posielanie na Adafruit každých 30s
WEB_PORT = 8080

temp_history = []
hum_history = []
time_history = []

# =========================
# WIFI CONNECT
# =========================
def wifi_connect():
    # Vytvorenie objektu Wi-Fi rozhrania v režime stanice (STA)
    # STA = zariadenie sa pripája k existujúcej Wi-Fi sieti
    wlan = network.WLAN(network.STA_IF)
    # Aktivovanie Wi-Fi rozhrania
    wlan.active(True)
    # Pokus o pripojenie k zadanej Wi-Fi sieti pomocou SSID a hesla
    wlan.connect(SSID, PASSWORD)
    # Čakanie, kým sa zariadenie úspešne nepripojí
    while not wlan.isconnected():
        time.sleep(1) # cakanie na wifi
    print("WiFi OK:", wlan.ifconfig())
    # Funkcia vráti objekt Wi-Fi pripojenia
    return wlan

# Zavolanie funkcie a uloženie pripojenia do premennej
wlan = None
if not DEV_MODE:
    wlan = wifi_connect()

# =========================
# NTP TIME
# =========================
# Pokus o synchronizáciu času pomocou NTP servera
# NTP (Network Time Protocol) zabezpečuje presný čas zo siete
if not DEV_MODE:
    try:
        ntptime.settime()
    except:
        pass

def now_str():
    # MicroPython používa čas v UTC, preto sa pripočíta časový posun
    # (napr. pre Slovensko v zime +1 hodina)
    # MicroPython ntptime = UTC; pridáme offset
    ts = time.time() + (TZ_OFFSET_HOURS * 3600)
    # Prevod timestampu na štruktúru času (rok, mesiac, deň, hodina, minúta, sekunda)
    t = time.localtime(ts)
    # Formátovanie času do reťazca HH:MM:SS
    return "%02d:%02d:%02d" % (t[3], t[4], t[5])

# =========================
# SENSOR TASK
# =========================
async def read_sensor():
    global temperature, humidity
    # Nekonečný cyklus – senzor sa číta nepretržite
    while True:
        try:
            # Spustenie merania na senzore
            sensor.measure()
            # Získanie nameraných hodnôt
            t = sensor.temperature()
            h = sensor.humidity()

            # OCHRANA PROTI NEPLATNÝM HODNOTÁM
            # Ak senzor vráti None, vyvolá sa výnimka
            if t is None or h is None:
                raise ValueError("None value")
            # Kontrola rozsahu hodnôt (fyzikálne limity senzora)
            if t < -40 or t > 80 or h < 0 or h > 100:
                raise ValueError("Invalid range")
            
            # Uloženie validných hodnôt do globálnych premenných
            temperature = float(t)
            humidity = float(h)
            
            # Získanie aktuálneho času vo formáte HH:MM:SS
            ts = now_str()
            
            # Výpis do konzoly (debug)
            print("DHT OK:", temperature, humidity)
            
            # Uloženie hodnôt do histórie pre graf
            temp_history.append(temperature)
            hum_history.append(humidity)
            time_history.append(ts)

            # Obmedzenie veľkosti histórie (FIFO)
            if len(temp_history) > MAX_HISTORY:
                temp_history.pop(0)
                hum_history.pop(0)
                time_history.pop(0)
            
            # Pravidelné čistenie pamäte (prevencia zaplnenia RAM)
            if len(temp_history) % 10 == 0:
                gc.collect()

        except Exception as e:
            # Zachytenie chýb pri čítaní senzora
            print("DHT ERROR:", e)
            
         # Pauza medzi meraniami (asynchrónna – neblokuje program)
        await asyncio.sleep(SENSOR_PERIOD_S)


# =========================
# MQTT (Adafruit IO)
# =========================
mqtt = None

def mqtt_connect():
     
    global mqtt
    try:
        # Vytvorenie MQTT klienta
        mqtt = MQTTClient(
            client_id="esp32-dht22",# Identifikátor klienta
            server=AIO_SERVER,# Adresa MQTT servera
            user=AIO_USERNAME,# Používateľské meno
            password=AIO_KEY,# API kľúč
            keepalive=60 # Udržiavací interval spojenia
        )
        # Pripojenie k MQTT brokeru
        mqtt.connect()
        print("MQTT OK")
        return True
    except Exception as e:
        # Ak sa nepodarí pripojenie, vypíše sa chyba
        print("MQTT connect fail:", e)
        mqtt = None
        return False



async def mqtt_task():
    global mqtt

    while True:
        # Ak MQTT nie je pripojené, pokús sa o nové pripojenie
        if mqtt is None:
            mqtt_connect()

        if mqtt is not None:
            try:
                # Odoslanie údajov do jednotlivých MQTT feedov
                mqtt.publish(TEMP_FEED, "%.2f" % temperature)
                mqtt.publish(HUM_FEED, "%.2f" % humidity)
            except Exception as e:
                # Ak dôjde k chybe počas odosielania,
                # spojenie sa zruší a pokúsi sa obnoviť
                print("MQTT publish fail:", e)
                try:
                    mqtt.disconnect()
                except:
                    pass
                mqtt = None
                
        # Čakanie pred ďalším odoslaním dát
        await asyncio.sleep(MQTT_PERIOD_S)



# =========================
# BUILD JSON / CSV
# =========================
def make_json():
    
    # Počet uložených meraní
    n = len(temp_history)
    
    # Výsledný JSON sa skladá postupne do zoznamu reťazcov
    # (je to efektívnejšie než spájať reťazce pomocou +)
    parts = []
    
    # Časová os (x)
    parts.append('{"x":[')
    for i in range(n):
        if i: parts.append(',')
        parts.append('"%s"' % time_history[i])
        
    # Hodnoty teploty (t)
    parts.append('],"t":[')
    for i in range(n):
        if i: parts.append(',')
        parts.append("%.2f" % temp_history[i])
    
    # Hodnoty vlhkosti (h)
    parts.append('],"h":[')
    for i in range(n):
        if i: parts.append(',')
        parts.append("%.2f" % hum_history[i])
    
    # Ukončenie JSON objektu
    parts.append("]}")
    
    # Spojenie všetkých častí do jedného reťazca
    return "".join(parts)

def make_csv():
    # Hlavička CSV súboru
    out = ["time,temperature,humidity"]
    
    n = len(temp_history)
    
    # Postupné pridávanie riadkov s dátami
    for i in range(n):
        out.append("%s,%.2f,%.2f" % (
            time_history[i],
            temp_history[i],
            hum_history[i]
        ))
        
    # Spojenie riadkov do jedného textu
    return "\r\n".join(out)



# =========================
# HTTP HELPERS
# =========================
def get_path(req):
    # "GET /path HTTP/1.1"
    try:
        # Rozdelenie HTTP správy – prvý riadok obsahuje metódu a cestu
        first = req.split("\r\n", 1)[0]
        # first: "GET /... HTTP/1.1"
        # Rozdelenie prvého riadku podľa medzier
        # napr.: ["GET", "/data.json", "HTTP/1.1"]
        parts = first.split(" ")
        # Ak existuje aspoň druhý prvok, ide o cestu
        if len(parts) >= 2:
            return parts[1]
    except:
        # Ak nastane chyba (napr. poškodená požiadavka),
        # vráti sa koreňová cesta
        pass
    return "/"

def send_text(conn, status, ctype, body):
    # Zostavenie HTTP hlavičky
    hdr = (
        "HTTP/1.1 " + status + "\r\n"
        "Content-Type: " + ctype + "\r\n"
        "Connection: close\r\n"
        "Cache-Control: no-store\r\n"
        "\r\n"
    )
    # chunk send
    # Odoslanie HTTP hlavičky
    conn.send(hdr)
    # Odoslanie obsahu po menších blokoch (šetrenie pamäte)
    for i in range(0, len(body), 768):
        conn.send(body[i:i+768])
        
        # Poznámka:
        # V MicroPythone nie je možné použiť await priamo tu,
        # ale malé bloky znižujú riziko zahltenia pamäte.

# =========================
# HTML (Chart.js in browser)
# =========================
def make_index_html(ip):
    # Chart.js cez CDN (klient musí mať internet)
    # Graf sa obnoví každých 5s cez /data.json
      # HTML dokument je vytvorený ako jeden reťazec
    # Kvôli úspore pamäte a jednoduchosti sa nepoužíva externý HTML súbor
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>ESP32 DHT22</title>"
        "<script src='https://cdn.jsdelivr.net/npm/chart.js'></script>"
        "<style>"
        "body{font-family:system-ui,Segoe UI,Arial;margin:16px;max-width:980px}"
        ".row{display:flex;gap:12px;flex-wrap:wrap;align-items:center}"
        ".card{padding:12px 14px;border:1px solid #ddd;border-radius:12px}"
        "canvas{max-width:980px}"
        "a{color:#0b57d0;text-decoration:none}"
        "</style></head><body>"
        "<h2>ESP32 DHT22</h2>"
        "<div class='row'>"
        "<div class='card'><b>Teplota:</b> <span id='t'>-</span> °C</div>"
        "<div class='card'><b>Vlhkosť:</b> <span id='h'>-</span> %</div>"
        "<div class='card'><a href='/data.csv'>Stiahnuť CSV</a></div>"
        "<div class='card'>⚡ <a target='_blank' href='https://io.adafruit.com/toadie2000/dashboards/power-of-esp32'>Adafruit Dashboard</a></div>"
        "<div class='card'>JSON: <code>http://" + ip + ":" + str(WEB_PORT) + "/data.json</code></div>"
        "</div>"
        "<p></p>"
        "<canvas id='c' height='120'></canvas>"
        "<script>"
        # JavaScript časť – načítanie dát a vykreslenie grafu
        "let chart=null;"
        "async function load(){"
        "  const r=await fetch('/data.json',{cache:'no-store'});"
        "  const d=await r.json();"
        "  const x=d.x||[]; const t=d.t||[]; const h=d.h||[];"
        # Aktualizácia textových hodnôt
        "  if(t.length){document.getElementById('t').textContent=t[t.length-1].toFixed(1);}" 
        "  if(h.length){document.getElementById('h').textContent=h[h.length-1].toFixed(1);}"
        # Vykreslenie grafu pomocou Chart.js
        "  const ctx=document.getElementById('c').getContext('2d');"
        "  if(!chart){"
        "    chart=new Chart(ctx,{type:'line',data:{labels:x,datasets:["
        "      {label:'Teplota (°C)',data:t,tension:0.25,pointRadius:2},"
        "      {label:'Vlhkosť (%)',data:h,tension:0.25,pointRadius:2}"
        "    ]},options:{responsive:true,interaction:{mode:'index',intersect:false},plugins:{legend:{display:true}},scales:{y:{beginAtZero:false}}}});"
        "  }else{"
        "    chart.data.labels=x;"
        "    chart.data.datasets[0].data=t;"
        "    chart.data.datasets[1].data=h;"
        "    chart.update('none');"
        "  }"
        "}"
        # Automatická aktualizácia každých 5 sekúnd
        "load(); setInterval(load,5000);"
        "</script>"
        "</body></html>"
    ).encode()

# =========================
# WEB SERVER (STABLE)
# =========================
async def web_server():
     # Získanie adresy a portu, na ktorom bude server počúvať
    addr = socket.getaddrinfo("0.0.0.0", WEB_PORT)[0][-1]
     # Vytvorenie TCP socketu
    s = socket.socket()
     # Naviazanie socketu na IP adresu a port
    s.bind(addr)
    # Povolenie prijímania pripojení (1 = jedno súčasné spojenie)
    s.listen(1)
    # Nezablokujúci režim – dôležité pre spoluprácu s asyncio
    s.setblocking(False)
    
    # Výpis adresy servera pre používateľa
    ip = "DEV"
    if wlan:
    	ip = wlan.ifconfig()[0]
    print("Web:", "http://%s:%d" % (ip, WEB_PORT))
    
    # Hlavná slučka webového servera
    while True:
        conn = None

        # accept (ignore EAGAIN) Pokus o prijatie nového spojenia
        try:
            try:
                conn, _ = s.accept()
                conn.settimeout(3)
            except OSError as e:
                # Ak zatiaľ nikto nepristupuje, pokračujeme ďalej
                if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    await asyncio.sleep(0.05)
                    continue
                await asyncio.sleep(0.05)
                continue
            
            # Prijatie HTTP požiadavky
            reqb = conn.recv(1024)
            if not reqb:
                try: conn.close()
                except: pass
                continue
            
            # Dekódovanie požiadavky do textovej formy
            req = reqb.decode("utf-8", "ignore")
            # Zistenie požadovanej cesty (URL)
            path = get_path(req)
            
            # Spracovanie požiadaviek podľa URL
            if path == "/data.json":
                gc.collect()
                body = make_json().encode()
                send_text(conn, "200 OK", "application/json; charset=utf-8", body)

            elif path == "/data.csv":
                gc.collect()
                body = make_csv().encode()
                send_text(conn, "200 OK", "text/csv; charset=utf-8", body)

            else:
                gc.collect()
                body = make_index_html(ip)
                send_text(conn, "200 OK", "text/html; charset=utf-8", body)

        except Exception:
            # Zachytenie nečakanej chyby, aby server nespadol
            pass
        finally:
            # Uzatvorenie spojenia
            try:
                if conn:
                    conn.close()
            except:
                pass
        
        # Krátka pauza pre uvoľnenie CPU
        await asyncio.sleep(0.02)

# =========================
# WATCHDOG
# =========================

# Dĺžka intervalu watchdogu v hodinách
WATCHDOG_HOURS = 24
# Prevod hodín na milisekundy
WATCHDOG_MS = WATCHDOG_HOURS * 3600 * 1000

async def watchdog_task():
    # Uloženie času spustenia watchdogu
    start = time.ticks_ms()
    while True:
        # Kontrola, či uplynul definovaný časový interval
        if time.ticks_diff(time.ticks_ms(), start) >= WATCHDOG_MS:
            print("WATCHDOG: reset")
            # Krátka pauza pred reštartom (umožní výpis do konzoly
            await asyncio.sleep(1)
            # Reštart mikrokontroléra
            machine.reset()
        # Kontrola prebieha každú minútu
        await asyncio.sleep(60)



# =========================
# MAIN
# =========================
async def main():
    # Spustenie asynchrónnej úlohy pre čítanie senzora DHT
    asyncio.create_task(read_sensor())
    # Spustenie webového servera
    asyncio.create_task(web_server())
    # Spustenie MQTT komunikácie (odosielanie dát do cloudu)
    if not DEV_MODE:
        asyncio.create_task(mqtt_task())
    # Spustenie watchdog mechanizmu (automatický reset pri zlyhaní)
    asyncio.create_task(watchdog_task())
    
    # Nekonečný cyklus udržiavajúci beh programu
    while True:
        await asyncio.sleep(1)

if DEV_MODE:
    print("DEV MODE – program sa nespúšťa")
else:
    asyncio.run(main())


#Tento príkaz:asyncio.run(main())
#inicializuje asynchrónny event loop,
#spustí funkciu main(),=
#zabezpečí riadenie všetkých úloh.

