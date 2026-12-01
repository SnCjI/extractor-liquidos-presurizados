# Intermediario Python — sensor IO-Link ifm PN7160 (presión)

Lee la presión del transmisor **ifm PN7160** (0 a 600 bar) y la manda cada segundo al servidor de la página. La página la muestra en la sección **Sensor IO-Link** de la pestaña Inicio. La sección es independiente del control del extractor (ESP32): tiene su propia tabla en MySQL (`iolink_lecturas`) y sus propios archivos.

```
PN7160 ──IO-Link──► maestro USB E30390 ──► LR DEVICE ──► puente_iolink.py ──POST /api/iolink──► server-mysql.js ──► MySQL
                                                                                      │
                                                         página (sección Sensor IO-Link) ◄┘
```

Solo usa librerías que ya vienen con Python 3, así que no hay que instalar nada con `pip`.

## Cómo arrancarlo

1. Instala Python 3 desde https://www.python.org/downloads/ y marca **"Add python.exe to PATH"** al instalar.
2. Conecta el PN7160 al maestro USB (E30390) y abre **LR DEVICE**. Revisa que en su "Tablero de mandos" se vea la presión.
3. Arranca el servidor de la página como siempre (`server\iniciar-servidor-mysql.bat`).
4. En otra terminal, desde la carpeta `python`:
   ```
   .\iniciar-puente-iolink.bat
   ```
   Cada segundo debe salir algo como `PN7160:     0.00 bar -> guardado`.
5. Abre la página: la sección **Sensor IO-Link** debe decir **EN LÍNEA**, con fuente `lrdevice`.

Otras fuentes:
- Datos simulados (sin sensor): `.\iniciar-puente-iolink.bat --fuente simulado`
- Maestro IO-Link con Ethernet (ifm AL13xx, "IoT Core"): `.\iniciar-puente-iolink.bat --fuente iotcore --ip 192.168.0.250 --puerto 1`

Otras opciones: `--servidor http://192.168.4.2:3000` (si el servidor está en otra computadora), `--clave` (device key del servidor), `--intervalo 2` (segundos entre lecturas) y `--lr-puerto` (si LR DEVICE usa otro puerto que 45234).

## Cómo se lee el sensor a través de LR DEVICE

LR DEVICE es una aplicación web que corre en la laptop (`http://localhost:45234/lrd/`). Su pantalla le pide los datos a su servidor local con un protocolo llamado GWT-RPC, y el intermediario hace las mismas peticiones:

1. `installDevicesConnected`: conecta los equipos del maestro USB.
2. `setCurrentActiveDevices("COM")`: elige el sensor del USB.
3. `getLastProcessDataOfCurrentDevice("COM")`, cada segundo: trae el último valor con su unidad (bar, o la que esté configurada en el sensor) y su hora.
4. `extendSensorKeepAliveAgentService`: mantiene activa la lectura.

Cosas a saber:
- **No es una interfaz oficial de ifm.** Si LR DEVICE se actualiza, puede cambiar; el programa avisa si deja de entenderlo.
- **Puedes tener LR DEVICE abierto en el navegador al mismo tiempo.** Pero cada vez que se abre o se recarga su página, LR DEVICE desconecta el sensor un momento. El intermediario lo detecta y lo vuelve a conectar solo. Por lo mismo, si recargas LR DEVICE, quizá tengas que volver a seleccionar el sensor en su tablero.
- Si el último dato tiene más de 15 s, no se guarda: así la página muestra **SIN DATOS** en vez de una temperatura vieja.

## Cambiar de sensor

La sección funciona con cualquier sensor IO-Link que LR DEVICE pueda leer, porque LR DEVICE ya entrega el valor convertido y con su unidad. Al principio se usó un sensor de temperatura **TN2531** de forma provisional; sus lecturas se conservan en la base de datos. Para volver a usarlo:

```
.\iniciar-puente-iolink.bat --sensor TN2531
```

La página muestra el modelo, la unidad y la gráfica del sensor que esté mandando datos.

## Alternativas sin LR DEVICE

- **Maestro IO-Link con Ethernet** (ifm AL13xx, con "IoT Core"). La fuente `iotcore` ya existe, pero por ahora solo sabe decodificar el TN2531; para el PN7160 habría que agregar su decodificación (según su IODD).
- **Salida analógica del PN7160.** Si se configura su salida analógica, se puede leer con un convertidor o con el ESP32.
