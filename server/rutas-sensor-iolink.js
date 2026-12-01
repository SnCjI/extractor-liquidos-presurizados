// rutas-sensor-iolink.js — Sección "Sensor IO-Link" (ifm PN7160, presión).
// (Antes se usó de forma provisional el TN2531 de temperatura; sus lecturas
// se conservan en la misma tabla, en la columna temperatura.)
//
// Este módulo es independiente del resto del servidor: tiene su propia
// tabla y sus propias rutas. server-mysql.js solo lo "engancha" con una
// línea, así se puede trabajar en paralelo sin pisar el código del ESP32.
//
// Quién manda los datos: el intermediario en Python (python/puente_iolink.py),
// que lee el sensor y hace POST /api/iolink cada segundo.
//
// Rutas:
//   POST /api/iolink              (header x-device-key) guarda una lectura
//   GET  /api/iolink/ultimo       última lectura + server_now (para "EN LÍNEA")
//   GET  /api/iolink/historial    ?minutos=10  (lecturas para la mini gráfica)
//   GET  /api/iolink/export.csv   ?fecha=YYYY-MM-DD (opcional) descarga para Excel

const TABLA = 'iolink_lecturas';

// Columnas que se agregaron para sensores que no son de temperatura.
const COLUMNAS_NUEVAS = [
  ['valor',  'DOUBLE NULL'],        // valor medido (bar, °C, ...)
  ['unidad', 'VARCHAR(12) NULL'],   // unidad del valor
];

async function crearTabla(pool) {
  await pool.query(`
    CREATE TABLE IF NOT EXISTS ${TABLA} (
      id           INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
      ts           BIGINT NOT NULL,          -- llegada al servidor (ms)
      sensor       VARCHAR(40) NOT NULL,     -- p. ej. 'TN2531'
      puerto       TINYINT NULL,             -- puerto del maestro IO-Link
      temperatura  DOUBLE NULL,              -- °C (NULL si la lectura no es válida)
      crudo        VARCHAR(16) NULL,         -- dato de proceso en hexadecimal, tal cual
      salida1      TINYINT NULL,             -- estado de la salida de conmutación (si se conoce)
      fuente       VARCHAR(20) NOT NULL,     -- 'iotcore', 'simulado', ...
      INDEX idx_iolink_ts (ts)
    ) ENGINE=InnoDB
  `);
  const [cols] = await pool.query(
    `SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ?`,
    [TABLA]
  );
  const tiene = new Set(cols.map((c) => c.COLUMN_NAME));
  for (const [col, tipo] of COLUMNAS_NUEVAS) {
    if (!tiene.has(col)) await pool.query(`ALTER TABLE ${TABLA} ADD COLUMN ${col} ${tipo}`);
  }
}

// Lecturas viejas (TN2531) solo tienen "temperatura": se presentan como valor en °C
const normalizar = (r) => ({
  ...r,
  valor: r.valor ?? r.temperatura ?? null,
  unidad: r.unidad ?? (r.temperatura !== null && r.temperatura !== undefined ? '°C' : null),
});

function montar(app, { obtenerPool, deviceKey, fechaHoraLocal, inicioDiaLocal }) {
  const q = async (sql, params = []) => (await obtenerPool().query(sql, params))[0];
  const ruta = (fn) => (req, res) =>
    fn(req, res).catch((err) => {
      console.error('Error en /api/iolink:', err.message);
      res.status(500).json({ ok: false, error: 'error de base de datos' });
    });
  const num = (v) => (v === undefined || v === null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));

  // Guarda una lectura que manda el intermediario en Python
  app.post('/api/iolink', ruta(async (req, res) => {
    if (req.header('x-device-key') !== deviceKey) {
      return res.status(401).json({ ok: false, error: 'device key invalida' });
    }
    const b = req.body || {};
    const sensor = String(b.sensor || '').trim().slice(0, 40);
    if (!sensor) return res.status(400).json({ ok: false, error: 'falta sensor' });
    // Compatibilidad: versiones anteriores del intermediario mandaban "temperatura"
    const valor = num(b.valor ?? b.temperatura);
    const unidad = b.valor !== undefined ? String(b.unidad || '').slice(0, 12) || null
      : (b.temperatura !== undefined ? '°C' : null);
    await q(
      `INSERT INTO ${TABLA} (ts, sensor, puerto, valor, unidad, temperatura, crudo, salida1, fuente)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      [
        Date.now(), sensor, num(b.puerto),
        valor, unidad,
        unidad === '°C' ? valor : null,
        b.crudo ? String(b.crudo).slice(0, 16) : null,
        b.salida1 === undefined || b.salida1 === null ? null : (b.salida1 ? 1 : 0),
        String(b.fuente || 'desconocida').slice(0, 20),
      ]
    );
    res.json({ ok: true });
  }));

  app.get('/api/iolink/ultimo', ruta(async (req, res) => {
    const filas = await q(`SELECT * FROM ${TABLA} ORDER BY ts DESC LIMIT 1`);
    res.json(filas[0] ? { ...normalizar(filas[0]), server_now: Date.now() } : { server_now: Date.now() });
  }));

  // ?minutos=10&sensor=PN7160 (sin sensor: el de la última lectura).
  // Solo se grafica un sensor a la vez, para no mezclar bar con °C.
  app.get('/api/iolink/historial', ruta(async (req, res) => {
    const minutos = Math.min(Math.max(parseInt(req.query.minutos, 10) || 10, 1), 24 * 60);
    const desde = Date.now() - minutos * 60000;
    let sensor = typeof req.query.sensor === 'string' ? req.query.sensor.slice(0, 40) : '';
    if (!sensor) {
      const [u] = await q(`SELECT sensor FROM ${TABLA} ORDER BY ts DESC LIMIT 1`);
      if (!u) return res.json([]);
      sensor = u.sensor;
    }
    // Se promedia en ~300 puntos para que la gráfica sea ligera
    const cubeta = Math.max(1000, Math.ceil((minutos * 60000) / 300));
    const filas = await q(
      `SELECT MAX(ts) AS ts, AVG(COALESCE(valor, temperatura)) AS valor
       FROM ${TABLA} WHERE ts >= ? AND sensor = ? GROUP BY FLOOR(ts / ?) ORDER BY ts ASC`,
      [desde, sensor, cubeta]
    );
    res.json(filas.map((r) => ({
      ts: Number(r.ts),
      valor: r.valor === null ? null : Math.round(Number(r.valor) * 1000) / 1000,
    })));
  }));

  app.get('/api/iolink/export.csv', ruta(async (req, res) => {
    const fecha = typeof req.query.fecha === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(req.query.fecha) ? req.query.fecha : null;
    const filas = fecha
      ? await q(`SELECT * FROM ${TABLA} WHERE ts >= ? AND ts < ? ORDER BY ts ASC`, [inicioDiaLocal(fecha), inicioDiaLocal(fecha) + 86400000])
      : await q(`SELECT * FROM ${TABLA} ORDER BY ts ASC`);
    const cols = ['id', 'ts', 'sensor', 'puerto', 'valor', 'unidad', 'crudo', 'salida1', 'fuente'];
    const esc = (v) => (v === null || v === undefined ? '' : /[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : v);
    const cuerpo = filas.map(normalizar).map((r) => {
      const fh = fechaHoraLocal(new Date(Number(r.ts)));
      return [esc(fh.fecha + ' ' + fh.hora), ...cols.map((c) => esc(r[c]))].join(',');
    }).join('\n');
    res.setHeader('Content-Type', 'text/csv; charset=utf-8');
    res.setHeader('Content-Disposition', `attachment; filename="sensor_iolink${fecha ? '_' + fecha : ''}.csv"`);
    res.send('﻿' + 'fecha_hora,' + cols.join(',') + '\n' + cuerpo);
  }));
}

module.exports = { crearTabla, montar };
