/*
 * app.js — "Oídos y boca" de la versión web: micrófono (Web Speech API), voz del
 * navegador y pantalla. La lógica de la conversación vive en cerebro.js.
 */
(() => {
  'use strict';

  const C = Cerebro;
  const $ = (id) => document.getElementById(id);
  const el = {
    estado: $('estado'), llamar: $('btn-llamar'), vacio: $('vacio'), transcripcion: $('transcripcion'),
    parcial: $('parcial'), conversacion: document.querySelector('.conversacion'),
    form: $('form-texto'), texto: $('texto'), aviso: $('aviso'),
    modoVoz: $('modo-voz'), modoTexto: $('modo-texto'), sonido: $('chk-sonido'), selVoz: $('sel-voz'),
    clientes: $('clientes'), frases: $('frases'), hablar: $('btn-hablar'), toque: $('chk-toque'),
  };

  const Reconocimiento = window.SpeechRecognition || window.webkitSpeechRecognition;
  const ES_ANDROID = /Android/i.test(navigator.userAgent);
  const ES_CELULAR = /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent);
  const HAY_VOZ_SALIDA = 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;

  let bot = null;
  let llamadaId = 0;
  let enLlamada = false;
  let modoVoz = Boolean(Reconocimiento);
  let modoToque = ES_CELULAR; // el micrófono se abre al tocar el botón (los celulares lo exigen)
  let estadoBoton = 'espera';
  let esperando = null;      // { token, resolver } mientras el bot espera algo del cliente
  let reconocedor = null;    // reconocimiento de voz en curso
  let colaTexto = [];        // mensajes escritos mientras Sofía hablaba
  let hablaId = 0;
  let vozElegida = null;
  let vozFalla = false;      // el navegador no llegó a reproducir la voz

  const pausa = (ms) => new Promise((r) => setTimeout(r, ms));

  // ------------------------------------------------------------------ pantalla
  function setEstado(clave, texto) {
    el.estado.dataset.estado = clave;
    el.estado.textContent = texto;
  }

  function mostrarAviso(texto) {
    el.aviso.textContent = texto || '';
    el.aviso.hidden = !texto;
  }

  function bajarConversacion() {
    el.conversacion.scrollTop = el.conversacion.scrollHeight;
  }

  function agregar(rol, texto, extra) {
    el.vacio.hidden = true;
    const li = document.createElement('li');
    li.className = `msg ${rol}${extra ? ` ${extra}` : ''}`;
    if (rol !== 'sistema') {
      const quien = document.createElement('span');
      quien.className = 'quien';
      quien.textContent = rol === 'bot' ? C.NOMBRE_BOT : 'Vos';
      li.appendChild(quien);
    }
    const cuerpo = document.createElement('span');
    cuerpo.className = 'texto';
    cuerpo.textContent = texto;
    li.appendChild(cuerpo);
    el.transcripcion.appendChild(li);
    bajarConversacion();
  }

  function limpiarConversacion() {
    el.transcripcion.textContent = '';
    el.vacio.hidden = true;
    mostrarParcial('');
  }

  function mostrarParcial(texto) {
    const enmascarar = bot && bot.estado === C.Estado.ESPERANDO_PIN;
    el.parcial.textContent = texto ? (enmascarar ? '••••' : texto) : '';
    el.parcial.hidden = !texto;
    bajarConversacion();
  }

  function actualizarCampo() {
    const estado = bot ? bot.estado : null;
    const esClave = estado === C.Estado.ESPERANDO_PIN;
    el.texto.type = esClave ? 'password' : 'text';
    el.texto.setAttribute('inputmode', estado === C.Estado.ESPERANDO_DNI || esClave ? 'numeric' : 'text');
    el.texto.placeholder = !enLlamada ? 'Tocá Llamar para empezar'
      : estado === C.Estado.ESPERANDO_DNI ? 'Escribí el documento (8 dígitos)'
        : esClave ? 'Escribí la clave (4 dígitos)'
          : 'Escribí tu consulta y presioná Enter';
  }

  function actualizarBoton() {
    el.llamar.textContent = enLlamada ? 'Colgar' : 'Llamar';
    el.llamar.classList.toggle('colgar', enLlamada);
    el.llamar.classList.toggle('primario', !enLlamada);
    actualizarCampo();
    botonHablar(estadoBoton);
  }

  /** Botón grande «Tocá para hablar»: 'listo', 'escuchando' o 'espera' (Sofía habla). */
  function botonHablar(modo) {
    estadoBoton = modo;
    const visible = enLlamada && modoVoz && Boolean(Reconocimiento) && modoToque;
    el.hablar.hidden = !visible;
    el.hablar.dataset.modo = modo;
    el.hablar.disabled = modo === 'espera';
    el.hablar.textContent = modo === 'escuchando' ? 'Terminé de hablar'
      : modo === 'espera' ? 'Sofía está hablando…' : 'Tocá para hablar';
  }

  // ------------------------------------------------------------------ voz del bot
  function cargarVoces() {
    if (!HAY_VOZ_SALIDA) return;
    const rank = (v) => {
      const i = ['es-ar', 'es-mx', 'es-us', 'es-419', 'es-es'].indexOf(v.lang.toLowerCase().replace('_', '-'));
      return i === -1 ? 9 : i;
    };
    const voces = speechSynthesis.getVoices().filter((v) => /^es/i.test(v.lang)).sort((a, b) => rank(a) - rank(b));
    const previa = el.selVoz.value;
    el.selVoz.textContent = '';
    if (!voces.length) {
      const op = document.createElement('option');
      op.textContent = 'Voz por defecto';
      el.selVoz.appendChild(op);
      vozElegida = null;
      return;
    }
    voces.forEach((v, i) => {
      const op = document.createElement('option');
      op.value = String(i);
      op.textContent = `${v.name} (${v.lang})`;
      el.selVoz.appendChild(op);
    });
    el.selVoz.value = previa && voces[Number(previa)] ? previa : '0';
    vozElegida = voces[Number(el.selVoz.value)];
    el.selVoz.onchange = () => { vozElegida = voces[Number(el.selVoz.value)] || null; };
  }

  /** Dice el texto frase por frase (evita cortes en frases largas) y resuelve al terminar. */
  function hablar(texto) {
    if (!HAY_VOZ_SALIDA || !el.sonido.checked || vozFalla) return Promise.resolve();
    const miId = ++hablaId;
    const cola = texto.split(/(?<=[.!?])\s+/).filter(Boolean);
    speechSynthesis.cancel();
    return new Promise((resolve) => {
      const siguiente = () => {
        if (miId !== hablaId || !cola.length) { resolve(); return; }
        const u = new SpeechSynthesisUtterance(cola.shift());
        u.lang = vozElegida ? vozElegida.lang : 'es-AR';
        if (vozElegida) u.voice = vozElegida;
        u.rate = 1.02;
        let empezo = false;
        let hecho = false;
        let relojFin = null;
        const fin = () => {
          if (hecho) return;
          hecho = true;
          clearTimeout(relojInicio);
          clearTimeout(relojFin);
          siguiente();
        };
        // Si el navegador no empieza a hablar (bloqueado o sin voz), seguimos sin esperar.
        const relojInicio = setTimeout(() => {
          if (empezo) return;
          vozFalla = true;
          mostrarAviso('Este navegador no reprodujo la voz de Sofía, así que sigo solo con texto. Revisá el volumen y las voces instaladas, y volvé a tildar «Sofía habla».');
          fin();
        }, 2500);
        u.onstart = () => { empezo = true; relojFin = setTimeout(fin, 2000 + u.text.length * 110); };
        u.onend = fin;
        u.onerror = fin;
        speechSynthesis.speak(u);
      };
      siguiente();
    });
  }

  function callarBot() {
    hablaId += 1;
    if (HAY_VOZ_SALIDA) speechSynthesis.cancel();
  }

  // ------------------------------------------------------------------ oído del bot
  /** Arma lo dicho a partir de la lista de resultados. En Android cada resultado suele repetir el anterior. */
  function unirResultados(resultados) {
    const partes = [];
    for (let i = 0; i < resultados.length; i += 1) {
      const t = resultados[i][0].transcript.trim();
      if (!t) continue;
      const previo = partes[partes.length - 1];
      if (ES_ANDROID && previo !== undefined && C.normalizar(t).startsWith(C.normalizar(previo))) {
        partes[partes.length - 1] = t;
      } else {
        partes.push(t);
      }
    }
    return partes.join(' ');
  }

  /**
   * Elige qué texto quedarse de la lista de resultados. Algunos navegadores (Chrome de Android) repiten
   * lo dicho en formatos distintos («treinta millones» y después «30.123.456»): si la lectura unida no
   * da un número válido, se prueba con cada resultado por separado, del último al primero.
   */
  function elegirTexto(resultados, previo, largos) {
    const unido = unirResultados(resultados);
    if (!largos) return unido;
    const sirve = (t) => Boolean(t) && C.analizarNumero(`${previo} ${t}`.trim(), largos).valor !== null;
    if (sirve(unido)) return unido;
    const sueltos = [];
    for (let i = resultados.length - 1; i >= 0; i -= 1) sueltos.push(resultados[i][0].transcript.trim());
    const bueno = sueltos.find(sirve);
    if (bueno) return bueno;
    const solo = sueltos.find((t) => t && C.analizarNumero(t, largos).valor !== null);
    return solo || unido;
  }

  /** Qué cantidad de cifras espera el bot ahora, o null si no espera un número. */
  function largosPedidos() {
    if (!bot) return null;
    if (bot.estado === C.Estado.ESPERANDO_DNI) return [7, 8];
    if (bot.estado === C.Estado.ESPERANDO_PIN) return [4];
    return null;
  }

  /**
   * Abre el micrófono una vez. Si se espera un número, sigue escuchando mientras la persona lo dicta:
   * corta recién tras una pausa (corta si ya está completo, larga si todavía falta).
   * `previo` es lo que ya se dijo en rondas anteriores. Debe llamarse sin demora desde el toque.
   */
  function escucharVoz(largos, previo) {
    return new Promise((resolve) => {
      let rec;
      try {
        rec = new Reconocimiento();
      } catch (e) {
        resolve({ texto: previo, error: 'start-failed' });
        return;
      }
      reconocedor = rec;
      rec.lang = 'es-AR';
      rec.interimResults = true;
      rec.continuous = Boolean(largos);
      rec.maxAlternatives = 1;
      let texto = '';
      let error = null;
      let reloj = null;
      let tope = null;
      const total = () => {
        const unido = `${previo} ${texto}`.trim();
        if (!largos || !texto || C.analizarNumero(unido, largos).valor !== null) return unido;
        return C.analizarNumero(texto, largos).valor !== null ? texto : unido; // lo nuevo solo, si lo anterior estorba
      };
      const parar = () => { try { rec.stop(); } catch (e) { /* ya estaba detenido */ } };
      const armarReloj = () => {
        clearTimeout(reloj);
        if (!largos || !total()) return;
        const a = C.analizarNumero(total(), largos);
        const espera = !a.hayNumeros ? 1500 : a.incompleto ? 4000 : a.conPalabras ? 2200 : 1200;
        reloj = setTimeout(parar, espera);
      };
      rec.onresult = (e) => {
        texto = elegirTexto(e.results, previo, largos);
        mostrarParcial(total());
        armarReloj();
      };
      rec.onerror = (e) => { error = e.error; };
      rec.onend = () => {
        clearTimeout(reloj);
        clearTimeout(tope);
        if (reconocedor === rec) reconocedor = null;
        mostrarParcial('');
        resolve({ texto: total(), error });
      };
      try {
        rec.start();
        if (largos) tope = setTimeout(parar, 25000);
      } catch (e) {
        resolve({ texto: previo, error: 'start-failed' });
      }
    });
  }

  function cortarEscucha() {
    if (reconocedor) {
      try { reconocedor.abort(); } catch (e) { /* ya estaba detenido */ }
    }
  }

  /** Espera lo próximo que diga o escriba el cliente. */
  function esperarEntrada() {
    return new Promise((resolve) => {
      if (colaTexto.length) { resolve({ texto: colaTexto.shift(), error: null }); return; }
      const token = {};
      const vigente = () => Boolean(esperando) && esperando.token === token;
      esperando = {
        token,
        tocar: null,
        resolver: (valor) => {
          if (vigente()) { esperando = null; resolve(valor); }
        },
      };
      if (!(modoVoz && Reconocimiento)) {
        setEstado('escuchando', 'Esperando tu mensaje');
        return;
      }

      const largos = largosPedidos();
      let acumulado = '';
      let rondas = 0;
      const ronda = () => {
        rondas += 1;
        botonHablar('escuchando');
        setEstado('escuchando', acumulado ? 'Te escucho, seguí con el número' : 'Te escucho');
        escucharVoz(largos, acumulado).then((res) => {
          if (!vigente()) return;
          acumulado = res.texto;
          const a = largos && acumulado ? C.analizarNumero(acumulado, largos) : null;
          const sigueDictando = a && a.hayNumeros && a.incompleto && rondas < 4
            && (!res.error || res.error === 'no-speech');
          if (!sigueDictando || esperando.manual) { esperando.resolver({ texto: acumulado, error: res.error }); return; }
          if (modoToque) {
            botonHablar('listo');
            setEstado('escuchando', 'Tocá el botón y seguí con el número');
            esperando.tocar = ronda;
          } else {
            setTimeout(() => { if (vigente()) ronda(); }, 300);
          }
        });
      };

      if (modoToque) {
        botonHablar('listo');
        setEstado('escuchando', 'Tocá el botón y hablá');
        esperando.tocar = ronda;
      } else {
        setEstado('escuchando', 'Te escucho');
        setTimeout(() => { if (vigente()) ronda(); }, 300); // un respiro después de que Sofía termina
      }
    });
  }

  // ------------------------------------------------------------------ la llamada
  async function decir(respuesta) {
    agregar('bot', respuesta.texto);
    actualizarCampo();
    setEstado('hablando', 'Sofía está hablando');
    botonHablar('espera');
    await hablar(respuesta.texto);
  }

  function pasarATexto(motivo) {
    modoVoz = false;
    el.modoTexto.checked = true;
    mostrarAviso(motivo);
    botonHablar(estadoBoton);
  }

  function activarToque(aviso) {
    modoToque = true;
    el.toque.checked = true;
    mostrarAviso(aviso || '');
    botonHablar(estadoBoton);
  }

  async function llamar() {
    if (enLlamada) return;
    const id = ++llamadaId;
    enLlamada = true;
    colaTexto = [];
    mostrarAviso('');
    bot = C.crearBot();
    limpiarConversacion();
    actualizarBoton();

    let r = bot.saludo();
    agregar('bot', r.texto);
    actualizarCampo();
    setEstado('hablando', 'Sofía está hablando');
    botonHablar('espera');
    await hablar(r.texto);

    while (enLlamada && id === llamadaId && !r.fin) {
      const estadoAntes = bot.estado;
      const entrada = await esperarEntrada();
      if (id !== llamadaId) return;

      if (!entrada.texto) {
        if (entrada.error === 'aborted') { await pausa(150); continue; }
        const detalle = entrada.error ? ` (detalle: ${entrada.error})` : '';
        if (entrada.error === 'not-allowed' || entrada.error === 'service-not-allowed') {
          if (!modoToque) {
            activarToque(`El navegador no dejó abrir el micrófono solo (algunos celulares lo exigen). Tocá el botón «Tocá para hablar» cada vez que quieras responder.${detalle}`);
          } else {
            pasarATexto(`El navegador no dio acceso al micrófono, así que seguimos por escrito. Si querés hablar, permití el micrófono para esta página (candado de la barra de direcciones) y elegí «Hablando».${detalle}`);
          }
          continue;
        }
        if (entrada.error === 'audio-capture') {
          pasarATexto(`No encontré un micrófono disponible. Seguí escribiendo.${detalle}`);
          continue;
        }
        if (entrada.error === 'network') {
          pasarATexto(`El reconocimiento de voz necesita conexión a internet. Seguí escribiendo.${detalle}`);
          continue;
        }
        if (entrada.error === 'start-failed') {
          pasarATexto('No pude iniciar el reconocimiento de voz en este navegador. Seguí escribiendo.');
          continue;
        }
        r = bot.noSeEscucho();
        await decir(r);
        continue;
      }

      agregar('cliente', estadoAntes === C.Estado.ESPERANDO_PIN ? '••••' : entrada.texto);
      r = bot.responder(entrada.texto);
      await decir(r);
    }

    if (id !== llamadaId) return;
    enLlamada = false;
    botonHablar('espera');
    if (r.transferir) {
      setEstado('transferida', 'Transferida a un operador (simulado)');
      agregar('sistema', 'La llamada se transfiere a un operador humano (simulado).', 'alerta');
    } else {
      setEstado('fin', 'Llamada finalizada');
      agregar('sistema', 'Llamada finalizada.');
    }
    actualizarBoton();
  }

  function colgar() {
    if (!enLlamada) return;
    llamadaId += 1;
    enLlamada = false;
    callarBot();
    cortarEscucha();
    if (esperando) esperando.resolver({ texto: '', error: 'aborted' });
    colaTexto = [];
    mostrarParcial('');
    setEstado('libre', 'Sin llamada');
    agregar('sistema', 'Colgaste la llamada.');
    botonHablar('espera');
    actualizarBoton();
  }

  function enviarTexto(crudo) {
    const texto = crudo.trim();
    if (!texto) return;
    if (!enLlamada) { mostrarAviso('Primero tocá «Llamar» para empezar la llamada.'); return; }
    mostrarAviso('');
    if (esperando) {
      cortarEscucha();
      esperando.resolver({ texto, error: null });
    } else {
      callarBot();           // el cliente interrumpe a Sofía
      colaTexto.push(texto);
    }
  }

  // ------------------------------------------------------------------ eventos
  el.llamar.addEventListener('click', () => (enLlamada ? colgar() : llamar()));

  el.form.addEventListener('submit', (e) => {
    e.preventDefault();
    const valor = el.texto.value;
    el.texto.value = '';
    enviarTexto(valor);
  });

  el.frases.addEventListener('click', (e) => {
    const boton = e.target.closest('.frase');
    if (boton) enviarTexto(boton.dataset.frase);
  });

  el.hablar.addEventListener('click', () => {
    if (el.hablar.dataset.modo === 'escuchando') {
      if (esperando) esperando.manual = true; // la persona dijo que terminó: no pedir más
      if (reconocedor) { try { reconocedor.stop(); } catch (e) { /* ya estaba detenido */ } }
      return;
    }
    if (el.hablar.dataset.modo === 'listo' && esperando && esperando.tocar) {
      const empezar = esperando.tocar;
      esperando.tocar = null;
      empezar(); // dentro del toque: el navegador deja abrir el micrófono
    }
  });

  el.toque.addEventListener('change', () => {
    modoToque = el.toque.checked;
    mostrarAviso('');
    botonHablar(estadoBoton);
    if (enLlamada && esperando && modoVoz) {
      cortarEscucha();
      esperando.resolver({ texto: '', error: 'aborted' });
    }
  });

  el.sonido.addEventListener('change', () => {
    if (el.sonido.checked) { vozFalla = false; mostrarAviso(''); } else { callarBot(); }
  });

  function cambiarModo(voz) {
    if (voz && !Reconocimiento) return;
    modoVoz = voz;
    mostrarAviso('');
    botonHablar(estadoBoton);
    if (enLlamada && esperando) {
      cortarEscucha();
      esperando.resolver({ texto: '', error: 'aborted' });
    }
  }
  el.modoVoz.addEventListener('change', () => cambiarModo(true));
  el.modoTexto.addEventListener('change', () => cambiarModo(false));

  // ------------------------------------------------------------------ arranque
  function dibujarClientes() {
    for (const c of C.CLIENTES_DEMO) {
      const li = document.createElement('li');
      li.className = 'cliente-prueba';
      const nombre = document.createElement('span');
      nombre.className = 'nombre';
      nombre.textContent = c.nombre;
      const resumen = document.createElement('span');
      resumen.className = 'resumen';
      resumen.textContent = c.resumen;
      const datos = document.createElement('div');
      datos.className = 'datos';
      [['Documento', c.dni], ['Clave', c.pin]].forEach(([rotulo, valor]) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'dato';
        b.title = `Poner ${rotulo.toLowerCase()} en el cuadro de texto`;
        const small = document.createElement('small');
        small.textContent = rotulo;
        b.append(small, document.createTextNode(valor));
        b.addEventListener('click', () => { el.texto.value = valor; el.texto.focus(); });
        datos.appendChild(b);
      });
      li.append(nombre, resumen, datos);
      el.clientes.appendChild(li);
    }
  }

  function iniciar() {
    dibujarClientes();
    el.toque.checked = modoToque;
    if (Reconocimiento) {
      el.modoVoz.checked = true;
    } else {
      el.toque.disabled = true;
      el.modoVoz.disabled = true;
      el.modoTexto.checked = true;
      mostrarAviso('Este navegador no tiene reconocimiento de voz. Probá con Chrome o Edge para hablarle a Sofía; mientras tanto podés escribirle.');
    }
    if (!HAY_VOZ_SALIDA) {
      el.sonido.checked = false;
      el.sonido.disabled = true;
      el.selVoz.disabled = true;
    } else {
      cargarVoces();
      speechSynthesis.addEventListener('voiceschanged', cargarVoces);
    }
    el.vacio.hidden = false;
    setEstado('libre', 'Sin llamada');
    actualizarBoton();
  }

  iniciar();
})();
