"""
puente_iolink.py - Intermediario en Python entre un sensor IO-Link ifm y la
página del extractor. Sensor actual: transmisor de presión ifm PN7160.
(Antes se usó de forma provisional el sensor de temperatura TN2531.)

Qué hace, cada segundo:
  1. Lee el valor del sensor (de la "fuente" que elijas) con su unidad (bar, °C...).
  2. Lo manda al servidor de la página (POST /api/iolink).
  3. El servidor lo guarda en MySQL y la página lo muestra en la sección
     "Sensor IO-Link" de la pestaña Inicio.

Solo usa librerías que ya vienen con Python (no hay que instalar nada con pip).

FUENTES DISPONIBLES
  lrdevice  (la que se usa con el maestro USB E30390) Le pide el dato a LR DEVICE,
            que debe estar instalado y abierto. LR DEVICE es una aplicación web
            local (http://localhost:45234/lrd/); este programa le hace las mismas
            peticiones que hace su propia pantalla ("Tablero de mandos").
            LR DEVICE ya entrega el valor convertido y con su unidad, así que
            sirve igual para el PN7160 (presión) que para el TN2531 (temperatura).
            Ojo: no es una interfaz oficial de ifm, una actualización de
            LR DEVICE podría cambiarla.
  simulado  Inventa una presión realista. Sirve para probar la sección de la
            página sin el sensor conectado.
  iotcore   Lee un TN2531 a través de un maestro IO-Link ifm con Ethernet
            (familia AL13xx, "ifm IoT Core"). Solo sabe decodificar el TN2531.

USO (en la carpeta python):
  py puente_iolink.py                       (LR DEVICE, sensor PN7160)
  py puente_iolink.py --fuente simulado
  py puente_iolink.py --sensor TN2531       (si vuelven a conectar el TN2531)
"""

import argparse
import json
import math
import random
import re
import sys
import time
import urllib.error
import urllib.request


# --------------------------------------------------------------------------
# Decodificar el dato de proceso del TN2531 (solo para la fuente iotcore)
# --------------------------------------------------------------------------
def decodificar_tn2531(hex_valor):
    """Convierte el dato de proceso del TN2531 (16 bits, en hexadecimal) en °C.

    Según el manual de ifm, la temperatura va en los bits 2 a 15 (con signo)
    en décimas de grado, y los bits 0 y 1 llevan el estado de las salidas.
    Ejemplo del manual: "03C9" -> 0b0000001111001001 -> bits 2..15 = 242 -> 24.2 °C
    """
    crudo = int(hex_valor, 16) & 0xFFFF
    if crudo & 0x8000:                 # número negativo (complemento a 2)
        crudo -= 0x10000
    temperatura = (crudo >> 2) * 0.1   # el corrimiento conserva el signo
    salida1 = crudo & 0x01              # bit 0: salida de conmutación
    return round(temperatura, 1), salida1


# --------------------------------------------------------------------------
# Fuentes de datos. Cada una devuelve {valor, unidad, crudo, salida1, puerto}
# --------------------------------------------------------------------------
class FuenteSimulada:
    """Presión inventada que sube y baja suavemente (para pruebas)."""

    nombre = "simulado"

    def __init__(self):
        self.inicio = time.time()

    def leer(self):
        t = time.time() - self.inicio
        bar = 5 + 3 * math.sin(t / 60) + random.uniform(-0.05, 0.05)
        return {"valor": round(bar, 2), "unidad": "bar", "crudo": None, "salida1": None, "puerto": None}


class FuenteIotCore:
    """Lee un TN2531 de un maestro IO-Link ifm con Ethernet (ifm IoT Core)."""

    nombre = "iotcore"

    def __init__(self, ip, puerto):
        self.url = f"http://{ip}/"
        self.puerto = puerto
        self.cid = 0

    def leer(self):
        self.cid += 1
        pedido = {
            "code": "request",
            "cid": self.cid,
            "adr": f"/iolinkmaster/port[{self.puerto}]/iolinkdevice/pdin/getdata",
        }
        resp = enviar_json(self.url, pedido, timeout=2)
        if resp.get("code") != 200:
            raise RuntimeError(f"el maestro respondió código {resp.get('code')}")
        hex_valor = resp["data"]["value"]
        temperatura, salida1 = decodificar_tn2531(hex_valor)
        return {"valor": temperatura, "unidad": "°C", "crudo": hex_valor, "salida1": salida1, "puerto": self.puerto}


class FuenteLRDevice:
    """Lee el sensor conectado al maestro USB (E30390) a través de LR DEVICE.

    La pantalla de LR DEVICE es una aplicación web (GWT) que habla con su
    servidor local con "GWT-RPC". Aquí se hacen las mismas llamadas:
      1. installDevicesConnected         -> conecta los equipos del USB
      2. setCurrentActiveDevices("COM")  -> elige el sensor del USB
      3. getLastProcessDataOfCurrentDevice("COM") cada segundo -> último dato
      4. extendSensorKeepAliveAgentService -> mantiene viva la lectura
    Si alguien abre o recarga LR DEVICE en el navegador, LR DEVICE desconecta el
    equipo; este programa lo detecta y lo vuelve a conectar solo.
    """

    nombre = "lrdevice"
    # Identificadores de la versión de LR DEVICE instalada (build 192).
    # Si LR DEVICE se actualiza y cambian, el programa lo avisa.
    PERMUTACION = "B9250AF99A2D2ACCC5E6EF5D7008AC17"
    POLITICA_IBACKEND = "08C07BEFB8B8A194E94231034C97679A"
    IBACKEND = "com.ifm.datalink.linerecorder.webapplication.shared.IBackend"
    MAX_EDAD_S = 15            # un dato más viejo que esto se considera "sin lectura"
    ESPERA_S = 10              # tras conectar, LR DEVICE tarda unos segundos en tener datos

    def __init__(self, sensor, puerto_lr=45234, id_equipo="COM", idioma="es"):
        self.sensor = sensor
        self.base = f"http://localhost:{puerto_lr}/lrd/linerecorder_webapplication/"
        self.id_equipo = id_equipo
        self.idioma = idioma
        self.conectado = False
        self.conectado_desde = 0.0
        self.ultimo_keepalive = 0.0

    # ---- GWT-RPC ----
    def _llamar(self, metodo, args=()):
        """args: lista de valores str o bool. Devuelve la respuesta ya convertida."""
        tabla = [self.base, self.POLITICA_IBACKEND, self.IBACKEND, metodo]

        def idx(cadena):
            if cadena not in tabla:
                tabla.append(cadena)
            return str(tabla.index(cadena) + 1)

        fichas = ["1", "2", "3", "4", str(len(args))]
        fichas += [idx("Z") if isinstance(a, bool) else idx("java.lang.String/2004016611") for a in args]
        for a in args:
            if isinstance(a, bool):
                fichas.append("1" if a else "0")
            elif a is None:
                fichas.append("0")
            else:
                fichas.append(idx(a))
        cuerpo = "|".join(["7", "0", str(len(tabla))] + tabla + fichas) + "|"
        pedido = urllib.request.Request(self.base + "service", data=cuerpo.encode("utf-8"), method="POST")
        pedido.add_header("Content-Type", "text/x-gwt-rpc; charset=utf-8")
        pedido.add_header("X-GWT-Module-Base", self.base)
        pedido.add_header("X-GWT-Permutation", self.PERMUTACION)
        try:
            with urllib.request.urlopen(pedido, timeout=4) as r:
                texto = r.read().decode("utf-8")
        except urllib.error.URLError as e:
            raise RuntimeError(f"LR DEVICE no responde en {self.base} ({getattr(e, 'reason', e)}). "
                               "¿Está abierto LR DEVICE?") from None
        return leer_respuesta_gwt(texto)

    def _conectar(self):
        resp = self._llamar("installDevicesConnected", [self.idioma, True])
        nombres = [str(x) for x in resp["cadenas"]]
        if not any(self.sensor in n for n in nombres):
            vistos = [n for n in nombres if re.fullmatch(r"[A-Z]{2}\d{4}", n)]
            extra = f" (LR DEVICE ve: {', '.join(vistos)})" if vistos else ""
            print(f"  Aviso: LR DEVICE no reporta un {self.sensor} en el USB{extra}; se lee de todos modos.")
        self._llamar("setCurrentActiveDevices", [self.id_equipo])
        self.conectado = True
        self.conectado_desde = time.time()
        print("  Conectado al sensor a través de LR DEVICE (esperando su primer dato...).")

    def _reconectar_si_tarda(self, motivo):
        """Solo vuelve a conectar si ya pasó la espera; si no, se sigue esperando
        (reconectar cada segundo reiniciaría la lectura y nunca llegaría el dato)."""
        if time.time() - self.conectado_desde > self.ESPERA_S:
            self.conectado = False
        raise RuntimeError(motivo)

    def leer(self):
        if not self.conectado:
            self._conectar()
        if time.time() - self.ultimo_keepalive > 2:
            self._llamar("extendSensorKeepAliveAgentService")
            self.ultimo_keepalive = time.time()
        try:
            resp = self._llamar("getLastProcessDataOfCurrentDevice", [self.id_equipo])
            valor, unidad, ts_ms = valor_de_respuesta(resp)
        except Exception as e:
            # Si LR DEVICE desconectó el equipo (p. ej. alguien recargó su página),
            # se vuelve a conectar (después de la espera).
            self._reconectar_si_tarda(str(e))
        if valor is None:
            self._reconectar_si_tarda("LR DEVICE todavía no tiene lectura del sensor")
        if ts_ms and time.time() * 1000 - ts_ms > self.MAX_EDAD_S * 1000:
            self._reconectar_si_tarda("el último dato de LR DEVICE es viejo (¿está conectado el sensor?)")
        return {"valor": round(valor, 3), "unidad": unidad, "crudo": None, "salida1": None, "puerto": None}


UNIDADES_CONOCIDAS = {"bar", "mbar", "psi", "MPa", "kPa", "Pa", "inHg", "°C", "°F", "K", "%"}

_B64_GWT = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789$_"


def _long_gwt(texto):
    """GWT manda los números 'long' (como las fechas en ms) en base 64."""
    valor = 0
    for c in texto:
        valor = valor * 64 + _B64_GWT.index(c)
    return valor


def leer_respuesta_gwt(texto):
    """Convierte la respuesta GWT-RPC ('//OK[...]') en {fichas, cadenas}."""
    if texto.startswith("//EX"):
        if "IncompatibleRemoteService" in texto:
            raise RuntimeError("LR DEVICE se actualizó y cambió su forma de comunicarse; "
                               "hay que actualizar POLITICA_IBACKEND en puente_iolink.py")
        m = re.search(r'Exception/\d+","(\d+)"', texto)
        raise RuntimeError("LR DEVICE respondió con un error" + (f" (código {m.group(1)})" if m else ""))
    if not texto.startswith("//OK"):
        raise RuntimeError("respuesta inesperada de LR DEVICE")
    cuerpo = texto[4:]
    cuerpo = re.sub(r"'([^'\\]*)'", r'"\1"', cuerpo)       # 'abc' -> "abc"
    cuerpo = cuerpo.replace("\\x", "\\u00")                  # \x27 -> '
    datos = json.loads(cuerpo)
    return {"fichas": datos[:-3], "cadenas": datos[-3]}


def valor_de_respuesta(resp):
    """Busca en la respuesta de getLastProcessDataOfCurrentDevice el valor medido.

    Cada dato viene así (en el orden del texto): unidad, fecha, tipo Date, x,
    VALOR, tipo Double. Las salidas de conmutación vienen con unidad vacía (""),
    así que se toma el dato que trae una unidad (bar, psi, °C...), dando
    preferencia a las unidades conocidas.
    Devuelve (valor, unidad, fecha_en_ms) o (None, None, None).
    """
    cad, fic = resp["cadenas"], resp["fichas"]
    try:
        i_double = cad.index("java.lang.Double/858496421") + 1
        i_fecha = cad.index("java.util.Date/3385151746") + 1
    except ValueError:
        return None, None, None
    # Las unidades son las cadenas que no son nombres de clases Java
    unidades = {i + 1: c for i, c in enumerate(cad) if "/" not in c and not c.startswith("java.") and c.strip()}
    encontrados = []
    for p in range(len(fic) - 5):
        if (fic[p] in unidades and isinstance(fic[p + 1], str) and fic[p + 2] == i_fecha
                and fic[p + 5] == i_double and isinstance(fic[p + 4], (int, float))):
            encontrados.append((float(fic[p + 4]), unidades[fic[p]], _long_gwt(fic[p + 1])))
    if not encontrados:
        return None, None, None
    conocidas = [e for e in encontrados if e[1] in UNIDADES_CONOCIDAS]
    return (conocidas or encontrados)[0]


# --------------------------------------------------------------------------
# Comunicación HTTP
# --------------------------------------------------------------------------
def enviar_json(url, datos, timeout=3, cabeceras=None):
    cuerpo = json.dumps(datos).encode("utf-8")
    pedido = urllib.request.Request(url, data=cuerpo, method="POST")
    pedido.add_header("Content-Type", "application/json")
    for k, v in (cabeceras or {}).items():
        pedido.add_header(k, v)
    with urllib.request.urlopen(pedido, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def main():
    p = argparse.ArgumentParser(description="Intermediario Python: sensor IO-Link ifm -> página del extractor")
    p.add_argument("--fuente", choices=["lrdevice", "simulado", "iotcore"], default="lrdevice")
    p.add_argument("--sensor", default="PN7160", help="Modelo del sensor conectado (por defecto PN7160)")
    p.add_argument("--lr-puerto", type=int, default=45234, help="Puerto local de LR DEVICE (fuente lrdevice)")
    p.add_argument("--ip", help="IP del maestro IO-Link con Ethernet (fuente iotcore)")
    p.add_argument("--puerto", type=int, default=1, help="Puerto del maestro donde está el sensor (1 a 8)")
    p.add_argument("--servidor", default="http://localhost:3000")
    p.add_argument("--clave", default="cambia-esta-clave")
    p.add_argument("--intervalo", type=float, default=1.0)
    a = p.parse_args()

    sensor = a.sensor.strip().upper()
    if a.fuente == "iotcore":
        if not a.ip:
            p.error("con --fuente iotcore hay que indicar --ip del maestro IO-Link")
        if sensor != "TN2531":
            p.error("la fuente iotcore solo sabe decodificar el TN2531 (usa --sensor TN2531)")
        fuente = FuenteIotCore(a.ip, a.puerto)
    elif a.fuente == "lrdevice":
        fuente = FuenteLRDevice(sensor, a.lr_puerto)
    else:
        fuente = FuenteSimulada()

    url_servidor = a.servidor.rstrip("/") + "/api/iolink"
    print(f"Intermediario IO-Link ({sensor}) - fuente: {fuente.nombre} - enviando a {url_servidor}")
    print("Para detenerlo: Ctrl + C\n")

    while True:
        inicio = time.time()
        try:
            lectura = fuente.leer()
        except Exception as e:  # sin lectura: se avisa y se sigue intentando
            print(f"[{time.strftime('%H:%M:%S')}] No se pudo leer el sensor: {e}")
            lectura = None

        if lectura is not None:
            datos = {"sensor": sensor, "fuente": fuente.nombre, **lectura}
            try:
                enviar_json(url_servidor, datos, cabeceras={"x-device-key": a.clave})
                dato = f" (dato {lectura['crudo']})" if lectura.get("crudo") else ""
                print(f"[{time.strftime('%H:%M:%S')}] {sensor}: {lectura['valor']:8.2f} {lectura['unidad']}{dato} -> guardado")
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    motivo = ("el servidor no conoce /api/iolink: está corriendo una versión vieja. "
                              "Detenlo (Ctrl + C) y vuelve a arrancarlo con iniciar-servidor-mysql.bat")
                elif e.code == 401:
                    motivo = "la clave (--clave) no coincide con la del servidor"
                else:
                    motivo = "error del servidor; revisa su ventana"
                print(f"[{time.strftime('%H:%M:%S')}] El servidor rechazó el dato (HTTP {e.code}): {motivo}.")
            except Exception as e:
                print(f"[{time.strftime('%H:%M:%S')}] No se pudo contactar al servidor ({e}). ¿Está encendido?")

        time.sleep(max(0.0, a.intervalo - (time.time() - inicio)))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nIntermediario detenido.")
        sys.exit(0)
