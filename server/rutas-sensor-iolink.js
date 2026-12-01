// rutas-sensor-iolink.js — Sección "Sensor IO-Link" (ifm TN2531).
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
}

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
    await q(
      `INSERT INTO ${TABLA} (ts, sensor, puerto, temperatura, crudo, salida1, fuente)
       VALUES (?, ?, ?, ?, ?, ?, ?)`,
      [
        Date.now(), sensor, num(b.puerto),
        num(b.temperatura),
        b.crudo ? String(b.crudo).slice(0, 16) : null,
        b.salida1 === undefined || b.salida1 === null ? null : (b.salida1 ? 1 : 0),
        String(b.fuente || 'desconocida').slice(0, 20),
      ]
    );
    res.json({ ok: true });
  }));

  app.get('/api/iolink/ultimo', ruta(async (req, res) => {
    const filas = await q(`SELECT * FROM ${TABLA} ORDER BY ts DESC LIMIT 1`);
    res.json(filas[0] ? { ...filas[0], server_now: Date.now() } : { server_now: Date.now() });
  }));

  app.get('/api/iolink/historial', ruta(async (req, res) => {
    const minutos = Math.min(Math.max(parseInt(req.query.minutos, 10) || 10, 1), 24 * 60);
    const desde = Date.now() - minutos * 60000;
    // Se promedia en ~300 puntos para que la gráfica sea ligera
    const cubeta = Math.max(1000, Math.ceil((minutos * 60000) / 300));
    const filas = await q(
      `SELECT MAX(ts) AS ts, AVG(temperatura) AS temperatura
       FROM ${TABLA} WHERE ts >= ? GROUP BY FLOOR(ts / ?) ORDER BY ts ASC`,
      [desde, cubeta]
    );
    res.json(filas.map((r) => ({
      ts: Number(r.ts),
      temperatura: r.temperatura === null ? null : Math.round(Number(r.temperatura) * 100) / 100,
    })));
  }));

  app.get('/api/iolink/export.csv', ruta(async (req, res) => {
    const fecha = typeof req.query.fecha === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(req.query.fecha) ? req.query.fecha : null;
    const filas = fecha
      ? await q(`SELECT * FROM ${TABLA} WHERE ts >= ? AND ts < ? ORDER BY ts ASC`, [inicioDiaLocal(fecha), inicioDiaLocal(fecha) + 86400000])
      : await q(`SELECT * FROM ${TABLA} ORDER BY ts ASC`);
    const cols = ['id', 'ts', 'sensor', 'puerto', 'temperatura', 'crudo', 'salida1', 'fuente'];
    const esc = (v) => (v === null || v === undefined ? '' : /[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : v);
    const cuerpo = filas.map((r) => {
      const fh = fechaHoraLocal(new Date(Number(r.ts)));
      return [esc(fh.fecha + ' ' + fh.hora), ...cols.map((c) => esc(r[c]))].join(',');
    }).join('\n');
    res.setHeader('Content-Type', 'text/csv; charset=utf-8');
    res.setHeader('Content-Disposition', `attachment; filename="sensor_iolink${fecha ? '_' + fecha : ''}.csv"`);
    res.send('﻿' + 'fecha_hora,' + cols.join(',') + '\n' + cuerpo);
  }));
}

module.exports = { crearTabla, montar };
