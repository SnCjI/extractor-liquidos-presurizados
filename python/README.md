# Intermediario Python — sensor IO-Link ifm TN2531

Lee la temperatura del sensor **ifm TN2531** y la manda cada segundo al servidor de la página. La página la muestra en la sección **Sensor IO-Link** de la pestaña Inicio. La sección es independiente del control del extractor (ESP32): tiene su propia tabla en MySQL (`iolink_lecturas`) y sus propios archivos.

```
TN2531 ──IO-Link──► maestro IO-Link ──► puente_iolink.py ──POST /api/iolink──► server-mysql.js ──► MySQL
                                                                                      │
                                                         página (sección Sensor IO-Link) ◄┘
```

Solo usa librerías que ya vienen con Python 3, así que no hay que instalar nada con `pip`.

## Cómo arrancarlo

1. Instala Python 3 desde https://www.python.org/downloads/ y marca **"Add python.exe to PATH"** al instalar.
2. Arranca el servidor de la página como siempre (`server\iniciar-servidor-mysql.bat`).
3. En otra terminal, desde la carpeta `python`:
   - **Datos simulados** (para probar la sección sin el sensor):
     ```
     .\iniciar-puente-iolink.bat
     ```
   - **Sensor real con maestro IO-Link Ethernet** (ifm AL13xx, "IoT Core"):
     ```
     .\iniciar-puente-iolink.bat --fuente iotcore --ip 192.168.0.250 --puerto 1
     ```
     `--ip` es la IP del puerto IoT del maestro y `--puerto` es el puerto del maestro (X01, X02…) donde está conectado el TN2531.
4. Abre la página: la sección **Sensor IO-Link** debe decir **EN LÍNEA**.

Otras opciones: `--servidor http://192.168.4.2:3000` (si el servidor está en otra computadora), `--clave` (device key del servidor) e `--intervalo 2` (segundos entre lecturas).

## Cómo se lee el dato del TN2531

El maestro entrega el dato de proceso como 16 bits en hexadecimal. Según los manuales de ifm, la temperatura va en los **bits 2 a 15**, en décimas de grado. Por ejemplo, `03C9` da 242, que son **24.2 °C**. Los bits 0 y 1 traen el estado de las salidas. `decodificar_tn2531()` hace esa conversión.

## Cómo conectar el sensor real

El adaptador **USB** que usa LR DEVICE (ifm E30390) solo funciona con el software de ifm: no tiene una interfaz pública para leerlo desde un programa propio. Además, mientras LR DEVICE está abierto, ocupa el puerto USB. Para leer el sensor desde Python hay dos caminos:

- **Maestro IO-Link con Ethernet** (ifm AL13xx, con "IoT Core"). Ya está programado (`--fuente iotcore`) y se probó contra la respuesta de ejemplo del manual de ifm. Es la opción recomendada.
- **Salida analógica del TN2531.** El sensor tiene una salida analógica escalable que se puede leer con un convertidor (o con el ESP32). Habría que agregar esa fuente al programa.
