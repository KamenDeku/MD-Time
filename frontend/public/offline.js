// Pantalla de «servidor apagado»: en Windows enciende MD-Time con el enlace mdtime-encender:
// y entra sola cuando /api/health responde. Sin recursos externos; se guarda con la página.
(function () {
  // La app de Windows (.exe) deja esta marca: no hay enlaces «mdtime-», se abre con su icono.
  var escritorio = false;
  try { escritorio = localStorage.getItem('mdtime-escritorio') === '1'; } catch (e) { /* sin almacenamiento */ }
  if (escritorio) {
    document.getElementById('otros').hidden = true;
    document.getElementById('escritorio').hidden = false;
    return;
  }
  if (!/Windows/i.test(navigator.userAgent)) return;

  var LINK = 'mdtime-encender:';
  var POLL_MS = 2000;
  var HINT_MS = 20000;
  var GIVE_UP_MS = 240000;

  var otros = document.getElementById('otros');
  var windows = document.getElementById('windows');
  var boton = document.getElementById('encender');
  var etiqueta = boton.querySelector('span');
  var estado = document.getElementById('estado');
  var ayuda = document.getElementById('ayuda');
  var timer = 0;
  var run = 0;

  otros.hidden = true;
  windows.hidden = false;

  function abrirEnlace() {
    var a = document.createElement('a');
    a.href = LINK;
    a.hidden = true;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  // Una consulta dura como mucho 3 s y nunca más que `limite`, aunque fetch no responda al abortar.
  function responde(limite) {
    var controller = new AbortController();
    return new Promise(function (resolve) {
      var t = setTimeout(function () { controller.abort(); resolve(false); }, Math.max(0, Math.min(3000, limite)));
      fetch('/api/health', { cache: 'no-store', signal: controller.signal })
        .then(function (r) { return r.ok; }, function () { return false; })
        .then(function (ok) { clearTimeout(t); resolve(ok); });
    });
  }

  function reposo(texto) {
    boton.disabled = false;
    boton.classList.remove('encendiendo');
    etiqueta.textContent = 'Encender';
    estado.textContent = texto || '';
  }

  function encender() {
    clearTimeout(timer);
    run += 1;
    var mine = run;
    var inicio = Date.now();
    boton.disabled = true;
    boton.classList.add('encendiendo');
    etiqueta.textContent = 'Encendiendo…';
    estado.textContent = 'Encendiendo…';
    ayuda.hidden = true;
    ayuda.textContent = '';
    abrirEnlace();

    function tick() {
      var restante = GIVE_UP_MS - (Date.now() - inicio);
      responde(restante).then(function (ok) {
        if (mine !== run) return;
        if (ok) {
          estado.textContent = 'Listo. Entrando…';
          location.reload();
          return;
        }
        var pasado = Date.now() - inicio;
        if (pasado >= GIVE_UP_MS) {
          ayuda.hidden = false;
          ayuda.textContent =
            'MD-Time no respondió en 4 minutos. Abre Docker Desktop, comprueba que MD-Time exista y pulsa de nuevo.';
          reposo('No se pudo encender.');
          return;
        }
        if (pasado >= HINT_MS && ayuda.hidden) {
          ayuda.hidden = false;
          ayuda.textContent =
            'Sigo esperando. Si el navegador preguntó si abrir MD-Time, acepta. Docker Desktop puede tardar un par de minutos en arrancar. Si el puerto 8780 estaba ocupado por otro programa, MD-Time se abre en otra ventana con otra dirección. Si todavía no instalaste MD-Time, abre Instalar.cmd en la carpeta de MD-Time.';
        }
        timer = setTimeout(tick, Math.min(POLL_MS, GIVE_UP_MS - pasado));
      });
    }
    timer = setTimeout(tick, POLL_MS);
  }

  boton.addEventListener('click', encender);
})();
