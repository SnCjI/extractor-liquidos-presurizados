/* sensor-iolink.js — Sección "Sensor IO-Link" (ifm PN7160, presión) en la pestaña Inicio.
   El sensor, la magnitud y la unidad se toman de los datos que llegan, así
   que sirve igual si se conecta otro sensor (p. ej. el TN2531 de temperatura).
   Es independiente de app.js: arma su propio HTML dentro de
   <section id="seccionIolink"> y pide sus datos a /api/iolink/...
   Los datos los manda el intermediario en Python (python/puente_iolink.py). */
(() => {
  const cont = document.getElementById('seccionIolink');
  if (!cont) return;

  const EN_LINEA_MS = 5000;        // sin datos por más de 5 s = "SIN DATOS"
  const COLOR = '#6b9bd1';         // azul: distinto de las zonas (naranja / verde)
  let minutos = 10;
  let grafica = null;
  let sensorActual = '';
  let unidadActual = '';

  // Magnitud que mide cada unidad
  const MAGNITUD = { 'bar': 'Presión', 'mbar': 'Presión', 'psi': 'Presión', 'MPa': 'Presión', 'kPa': 'Presión', 'Pa': 'Presión',
                     '°C': 'Temperatura', '°F': 'Temperatura', 'K': 'Temperatura' };
  // Decimales según la unidad (bar con 2, °C con 1)
  const decimales = (u) => (u === 'bar' || u === 'MPa' ? 2 : 1);

  cont.innerHTML = `
    <div class="iol-card">
      <header class="iol-head">
        <div>
          <h2>Sensor IO-Link <small id="iolSub">ifm PN7160 · presión · vía intermediario Python</small></h2>
        </div>
        <div class="conn-pill" id="iolPill"><span class="dot"></span><span id="iolPillTxt">SIN DATOS</span></div>
      </header>
      <div class="iol-body">
        <div class="iol-valor">
          <span class="iol-temp" id="iolTemp">--.-</span><span class="iol-unidad" id="iolUnidad">bar</span>
          <dl class="iol-datos">
            <dt>Fuente</dt><dd id="iolFuente">—</dd>
            <dt>Puerto</dt><dd id="iolPuerto">—</dd>
            <dt>Dato crudo</dt><dd id="iolCrudo">—</dd>
            <dt>Salida 1</dt><dd id="iolSalida">—</dd>
            <dt>Última lectura</dt><dd id="iolHora">—</dd>
          </dl>
        </div>
        <div class="iol-grafica">
          <div class="iol-barra">
            <div class="seg" role="group" aria-label="Rango de la gráfica del sensor IO-Link">
              <button type="button" class="seg-btn active" data-iol-min="10">10 min</button>
              <button type="button" class="seg-btn" data-iol-min="60">1 h</button>
            </div>
            <a class="pill-btn" href="/api/iolink/export.csv" download>⬇ CSV</a>
          </div>
          <div class="iol-canvas"><canvas id="iolChart" aria-label="Valor del sensor IO-Link en el tiempo"></canvas>
            <p class="iol-vacio" id="iolVacio">Todavía no hay lecturas. Arranca el intermediario en Python.</p></div>
        </div>
      </div>
    </div>`;

  const $ = (id) => document.getElementById(id);
  const hora = (ts) => new Date(Number(ts)).toLocaleTimeString('es-MX', { hour12: false });

  async function pedir(url){
    const r = await fetch(url, { cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  }

  async function actualizarValor(){
    try{
      const d = await pedir('/api/iolink/ultimo');
      const enLinea = !!d.ts && (d.server_now - d.ts) < EN_LINEA_MS;
      $('iolPill').classList.toggle('online', enLinea);
      $('iolPillTxt').textContent = enLinea ? 'EN LÍNEA' : 'SIN DATOS';
      const v = d.valor;
      const u = d.unidad || '';
      $('iolTemp').textContent = enLinea && v !== null && v !== undefined ? Number(v).toFixed(decimales(u)) : '--.-';
      if (d.sensor){
        $('iolUnidad').textContent = u;
        const magnitud = MAGNITUD[u] ? ' · ' + MAGNITUD[u].toLowerCase() : '';
        $('iolSub').textContent = `ifm ${d.sensor}${magnitud} · vía intermediario Python`;
        if (d.sensor !== sensorActual || u !== unidadActual){
          // Cambió el sensor: la gráfica se vuelve a pedir solo con el sensor nuevo
          sensorActual = d.sensor; unidadActual = u;
          if (grafica){
            grafica.data.datasets[0].label = `${d.sensor} (${u})`;
            grafica.options.scales.y.title.text = MAGNITUD[u] ? `${MAGNITUD[u]} (${u})` : u;
          }
          actualizarGrafica();
        }
      }
      $('iolFuente').textContent = d.fuente || '—';
      $('iolPuerto').textContent = d.puerto ?? '—';
      $('iolCrudo').textContent = d.crudo ? '0x' + d.crudo : '—';
      $('iolSalida').textContent = d.salida1 === null || d.salida1 === undefined ? '—' : (d.salida1 ? 'ACTIVA' : 'inactiva');
      $('iolHora').textContent = d.ts ? hora(d.ts) : '—';
    }catch(e){
      $('iolPill').classList.remove('online');
      $('iolPillTxt').textContent = 'SIN DATOS';
    }
  }

  function crearGrafica(){
    if (typeof Chart === 'undefined') return;
    grafica = new Chart($('iolChart').getContext('2d'), {
      type: 'line',
      data: { labels: [], datasets: [{
        label: 'Sensor', data: [], borderColor: COLOR, backgroundColor: COLOR,
        borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.25, spanGaps: false,
      }] },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: (c) => c.parsed.y === null ? '—' : c.parsed.y.toFixed(decimales(unidadActual)) + ' ' + unidadActual } },
        },
        scales: {
          x: { ticks: { color: '#8f9ba1', maxTicksLimit: 6, font: { size: 10 } }, grid: { color: 'rgba(255,255,255,0.05)' } },
          y: { title: { display: true, text: '', color: '#8f9ba1', font: { size: 10 } },
               ticks: { color: '#8f9ba1', font: { size: 10 } }, grid: { color: 'rgba(255,255,255,0.07)' } },
        },
      },
    });
  }

  async function actualizarGrafica(){
    if (!grafica) return;
    try{
      const filas = await pedir('/api/iolink/historial?minutos=' + minutos
        + (sensorActual ? '&sensor=' + encodeURIComponent(sensorActual) : ''));
      grafica.data.labels = filas.map((f) => hora(f.ts));
      grafica.data.datasets[0].data = filas.map((f) => f.valor);
      grafica.update('none');
      $('iolVacio').hidden = filas.length > 0;
    }catch(e){ /* se reintenta en el siguiente ciclo */ }
  }

  cont.querySelectorAll('[data-iol-min]').forEach((b) => b.addEventListener('click', () => {
    cont.querySelectorAll('[data-iol-min]').forEach((x) => x.classList.toggle('active', x === b));
    minutos = Number(b.dataset.iolMin);
    actualizarGrafica();
  }));

  crearGrafica();
  actualizarValor();
  actualizarGrafica();
  setInterval(actualizarValor, 1000);
  setInterval(actualizarGrafica, 5000);
})();
