"""
puente_iolink.py - Intermediario en Python entre el sensor IO-Link ifm TN2531
y la página del extractor.

Qué hace, cada segundo:
  1. Lee la temperatura del sensor (de la "fuente" que elijas).
  2. La manda al servidor de la página (POST /api/iolink).
  3. El servidor la guarda en MySQL y la página la muestra en la sección
     "Sensor IO-Link" de la pestaña Inicio.

Solo usa librerías que ya vienen con Python (no hay que instalar nada con pip).

FUENTES DISPONIBLES
  simulado  Inventa una temperatura realista. Sirve para probar la sección
            de la página sin el sensor conectado.
  iotcore   Lee el sensor a través de un maestro IO-Link ifm con puerto
            Ethernet (familia AL13xx, "ifm IoT Core"), por su interfaz JSON.

  El maestro USB (E30390) que usa LR DEVICE no tiene una interfaz pública para
  leerlo desde Python: solo funciona con el software de ifm. Por eso aquí no
  hay una fuente "usb". Ver la sección "Cómo conectar el sensor real" del README.

USO (en la carpeta python):
  py puente_iolink.py --fuente simulado
  py puente_iolink.py --fuente iotcore --ip 192.168.0.250 --puerto 1

  Opciones:
    --servidor  URL del servidor de la página (por defecto http://localhost:3000)
    --clave     device key del servidor (por defecto cambia-esta-clave)
    --intervalo segundos entre lecturas (por defecto 1)
"""

import argparse
import json
import math
import random
import sys
import time
import urllib.error
import urllib.request

SENSOR = "TN2531"


# --------------------------------------------------------------------------
# Decodificar el dato de proceso del TN2531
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
# Fuentes de datos
# --------------------------------------------------------------------------
class FuenteSimulada:
    """Temperatura inventada que sube y baja suavemente (para pruebas)."""

    nombre = "simulado"

    def __init__(self):
        self.inicio = time.time()

    def leer(self):
        t = time.time() - self.inicio
        temp = 45 + 15 * math.sin(t / 60) + random.uniform(-0.15, 0.15)
        # Se arma el mismo dato crudo que mandaría el sensor real
        crudo = (int(round(temp * 10)) << 2) & 0xFFFF
        hex_valor = f"{crudo:04X}"
        temperatura, salida1 = decodificar_tn2531(hex_valor)
        return {"temperatura": temperatura, "crudo": hex_valor, "salida1": salida1, "puerto": None}


class FuenteIotCore:
    """Lee el TN2531 de un maestro IO-Link ifm con Ethernet (ifm IoT Core)."""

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
        return {"temperatura": temperatura, "crudo": hex_valor, "salida1": salida1, "puerto": self.puerto}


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
    p = argparse.ArgumentParser(description="Intermediario Python: sensor IO-Link TN2531 -> página del extractor")
    p.add_argument("--fuente", choices=["simulado", "iotcore"], default="simulado")
    p.add_argument("--ip", help="IP del maestro IO-Link con Ethernet (fuente iotcore)")
    p.add_argument("--puerto", type=int, default=1, help="Puerto del maestro donde está el TN2531 (1 a 8)")
    p.add_argument("--servidor", default="http://localhost:3000")
    p.add_argument("--clave", default="cambia-esta-clave")
    p.add_argument("--intervalo", type=float, default=1.0)
    a = p.parse_args()

    if a.fuente == "iotcore":
        if not a.ip:
            p.error("con --fuente iotcore hay que indicar --ip del maestro IO-Link")
        fuente = FuenteIotCore(a.ip, a.puerto)
    else:
        fuente = FuenteSimulada()

    url_servidor = a.servidor.rstrip("/") + "/api/iolink"
    print(f"Intermediario IO-Link ({SENSOR}) - fuente: {fuente.nombre} - enviando a {url_servidor}")
    print("Para detenerlo: Ctrl + C\n")

    while True:
        inicio = time.time()
        try:
            lectura = fuente.leer()
        except Exception as e:  # sin lectura: se avisa y se sigue intentando
            print(f"[{time.strftime('%H:%M:%S')}] No se pudo leer el sensor: {e}")
            lectura = None

        if lectura is not None:
            datos = {"sensor": SENSOR, "fuente": fuente.nombre, **lectura}
            try:
                enviar_json(url_servidor, datos, cabeceras={"x-device-key": a.clave})
                print(f"[{time.strftime('%H:%M:%S')}] {SENSOR}: {lectura['temperatura']:6.1f} °C "
                      f"(dato {lectura['crudo']}) -> guardado")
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
