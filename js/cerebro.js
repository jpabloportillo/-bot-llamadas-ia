/*
 * cerebro.js — Lógica de conversación del asistente de voz (versión web).
 *
 * Es el mismo "cerebro" que python/cerebro.py: recibe texto y devuelve texto.
 * No sabe nada de micrófonos ni de voz, así que se puede probar con Node
 * (tests/cerebro.test.js) y conectar a cualquier "boca y oídos".
 *
 * Flujo de una llamada:
 *   saludo -> pide documento -> pide clave de 4 dígitos -> atiende consultas -> despedida
 *
 * Seguridad básica de la demo:
 *   - No se da ningún dato de deuda sin identificar al cliente (documento + clave).
 *   - Si falla la clave, no se revela si el documento existe o no.
 *   - Tras 3 fallos de identificación se transfiere a un operador.
 */
const Cerebro = (() => {
  'use strict';

  const NOMBRE_BANCO = 'Banco Andino';
  const NOMBRE_BOT = 'Sofía';
  const MAX_INTENTOS_IDENTIFICACION = 3;
  const MAX_MALENTENDIDOS = 3;
  const MAX_SILENCIOS = 3;
  const DIA_MS = 86400000;

  const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio',
    'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];

  const Estado = Object.freeze({
    ESPERANDO_DNI: 'ESPERANDO_DNI',
    ESPERANDO_PIN: 'ESPERANDO_PIN',
    AUTENTICADO: 'AUTENTICADO',
    FINALIZADO: 'FINALIZADO',
  });

  // --------------------------------------------------------------------------
  // Datos (100% ficticios). "venceEnDias": días desde hoy; negativo = ya vencido.
  // En producción esto vendría de la base de datos / API del banco.
  // --------------------------------------------------------------------------
  const CLIENTES_DEMO = [
    {
      dni: '30123456', pin: '1234', nombre: 'María Fernández',
      resumen: 'Préstamo personal y tarjeta Visa, al día',
      productos: [
        { nombre: 'préstamo personal', tipo: 'prestamo', alias: ['personal'],
          cuotaActual: 11, cuotasTotal: 24, montoProximo: 85400.5, venceEnDias: 8, saldoTotal: 1195607.0 },
        { nombre: 'tarjeta Visa', tipo: 'tarjeta', alias: ['visa'],
          montoProximo: 32000.0, venceEnDias: 13, saldoTotal: 148250.0 },
      ],
    },
    {
      dni: '27456789', pin: '4321', nombre: 'Carlos Gómez',
      resumen: 'Hipotecario al día y prendario vencido',
      productos: [
        { nombre: 'préstamo hipotecario', tipo: 'prestamo', alias: ['hipotecario', 'hipoteca', 'casa'],
          cuotaActual: 45, cuotasTotal: 120, montoProximo: 210300.0, venceEnDias: 3, saldoTotal: 15982800.0 },
        { nombre: 'préstamo prendario', tipo: 'prestamo', alias: ['prendario', 'prenda', 'auto'],
          cuotaActual: 30, cuotasTotal: 48, montoProximo: 54900.0, venceEnDias: -6, saldoTotal: 1043100.0 },
      ],
    },
    {
      dni: '35987654', pin: '2580', nombre: 'Lucía Ramírez',
      resumen: 'Sin deudas',
      productos: [],
    },
  ];

  /** Medianoche UTC del día de hoy según el reloj local (o de la fecha dada). */
  function hoyUTC(fecha) {
    const f = fecha || new Date();
    return new Date(Date.UTC(f.getFullYear(), f.getMonth(), f.getDate()));
  }

  /** Fecha UTC a partir de "AAAA-MM-DD". */
  function fechaISO(s) {
    const [a, m, d] = s.split('-').map(Number);
    return new Date(Date.UTC(a, m - 1, d));
  }

  function diasEntre(a, b) {
    return Math.round((a.getTime() - b.getTime()) / DIA_MS);
  }

  function palabrasClave(p) {
    const base = { tarjeta: ['tarjeta'], prestamo: ['prestamo'] }[p.tipo] || [];
    return base.concat((p.alias || []).map(normalizar));
  }

  /** Arma los clientes con vencimientos relativos a `hoy`. */
  function cargarClientes(hoy, datos) {
    const h = hoy || hoyUTC();
    const clientes = {};
    for (const c of datos || CLIENTES_DEMO) {
      clientes[c.dni] = {
        dni: c.dni, pin: c.pin, nombre: c.nombre,
        productos: c.productos.map((p) => ({
          nombre: p.nombre, tipo: p.tipo, alias: p.alias || [],
          montoProximo: p.montoProximo, saldoTotal: p.saldoTotal,
          cuotaActual: p.cuotaActual || null, cuotasTotal: p.cuotasTotal || null,
          vencimiento: new Date(h.getTime() + p.venceEnDias * DIA_MS),
        })),
      };
    }
    return clientes;
  }

  // --------------------------------------------------------------------------
  // Utilidades de texto: normalización, números y fechas "para decir en voz alta"
  // --------------------------------------------------------------------------
  /** Minúsculas, sin tildes ni puntuación, espacios simples. */
  function normalizar(texto) {
    let t = String(texto).toLowerCase().normalize('NFD').replace(/\p{M}/gu, '');
    t = t.replace(/[^\p{L}\p{N}_\s]/gu, ' ');
    return t.replace(/\s+/g, ' ').trim();
  }

  // --- Números dichos en voz alta -------------------------------------------------
  // Cada palabra de número lleva [valor, rango]. El rango ordena los componentes dentro de un
  // grupo de hasta tres cifras: centenas (3) > decenas (2) > unidades, 11-19 y 21-29 (1).
  const entradas = (palabras, rango) => Object.entries(palabras).map(([p, v]) => [p, [v, rango]]);

  const PALABRAS_NUM = new Map([
    ...entradas({
      cero: 0, uno: 1, un: 1, una: 1, dos: 2, tres: 3, cuatro: 4, cinco: 5, seis: 6, siete: 7,
      ocho: 8, nueve: 9, once: 11, doce: 12, trece: 13, catorce: 14, quince: 15, dieciseis: 16,
      diecisiete: 17, dieciocho: 18, diecinueve: 19, veintiuno: 21, veintiun: 21, veintiuna: 21,
      veintidos: 22, veintitres: 23, veinticuatro: 24, veinticinco: 25, veintiseis: 26,
      veintisiete: 27, veintiocho: 28, veintinueve: 29,
    }, 1),
    ...entradas({
      diez: 10, veinte: 20, treinta: 30, cuarenta: 40, cincuenta: 50, sesenta: 60,
      setenta: 70, ochenta: 80, noventa: 90,
    }, 2),
    ...entradas({
      cien: 100, ciento: 100, doscientos: 200, doscientas: 200, trescientos: 300,
      trescientas: 300, cuatrocientos: 400, cuatrocientas: 400, quinientos: 500,
      quinientas: 500, seiscientos: 600, seiscientas: 600, setecientos: 700,
      setecientas: 700, ochocientos: 800, ochocientas: 800, novecientos: 900, novecientas: 900,
    }, 3),
  ]);
  const MAGNITUDES = new Map([['mil', 1000], ['millon', 1000000], ['millones', 1000000]]);
  const MULETILLAS = new Set(['eh', 'ehh', 'em', 'mm', 'mmm', 'este', 'ah']); // no cortan un número a medias
  const esNumeral = (token) => /^\d+$/.test(token);

  /** Tramos consecutivos de palabras que forman números ("treinta y cinco millones ..."). */
  function corridas(texto) {
    const salida = [];
    let actual = [];
    const cerrar = () => {
      while (actual.length && actual[actual.length - 1] === 'y') actual.pop(); // un "y" suelto al final no es del número
      if (actual.length) salida.push(actual);
      actual = [];
    };
    for (const token of normalizar(texto).split(' ').filter(Boolean)) {
      if (MULETILLAS.has(token)) continue;
      if (esNumeral(token) || PALABRAS_NUM.has(token) || MAGNITUDES.has(token) || (token === 'y' && actual.length)) {
        actual.push(token);
      } else {
        cerrar();
      }
    }
    cerrar();
    return salida;
  }

  /**
   * Parte una corrida en grupos: 'treinta y cinco' (+ 'millones'), '517' (+ 'mil'), 'tres'...
   * Cada grupo tiene { valor, digitos, numeral, magnitud, rango }.
   */
  function armarGrupos(corrida) {
    const lista = [];
    let actual = null;
    for (const token of corrida) {
      if (token === 'y') continue;
      if (esNumeral(token)) {
        if (actual) { lista.push(actual); actual = null; }
        lista.push({ valor: Number(token), digitos: token, numeral: true, magnitud: null, rango: 0 });
      } else if (MAGNITUDES.has(token)) {
        const magnitud = MAGNITUDES.get(token);
        if (actual) {
          actual.magnitud = magnitud;
          lista.push(actual);
          actual = null;
        } else if (lista.length && lista[lista.length - 1].magnitud === null) {
          lista[lista.length - 1].magnitud = magnitud; // "35 millones": el 35 ya estaba cerrado
        } else {
          lista.push({ valor: 1, digitos: '1', numeral: false, magnitud, rango: 0 }); // "mil doscientos": el 1 va implícito
        }
      } else {
        const [valor, rango] = PALABRAS_NUM.get(token);
        if (actual && rango < actual.rango && !(actual.rango === 2 && valor >= 10)) {
          actual.valor += valor; // "quinientos" + "diez" + "y siete" = 517
          actual.digitos = String(actual.valor);
          actual.rango = rango;
        } else {
          if (actual) lista.push(actual);
          actual = { valor, digitos: String(valor), numeral: false, magnitud: null, rango };
        }
      }
    }
    if (actual) lista.push(actual);
    return lista;
  }

  /** ¿Se puede leer como un solo número, con las magnitudes en orden (millones, mil, resto)? */
  function estructuraValida(grupos) {
    let previo = null;
    for (const g of grupos) {
      const efectiva = g.magnitud || 1;
      if (g.valor >= 1000 || (previo !== null && efectiva >= previo)) return false;
      previo = efectiva;
    }
    return true;
  }

  /** Lecturas posibles de una corrida, de la más a la menos estricta. */
  function candidatos(grupos) {
    if (!grupos.length) return [];
    const lista = [];
    if (grupos.some((g) => !g.numeral || g.magnitud) && estructuraValida(grupos)) {
      // Número completo en palabras: "treinta y cinco millones quinientos diecisiete mil ..."
      lista.push(String(grupos.reduce((suma, g) => suma + g.valor * (g.magnitud || 1), 0)));
    }
    // Grupos o dígitos sueltos, uno detrás de otro: "35 517 366", "veinticinco ochenta",
    // "tres cero uno ...", o un número al que se le olvidó decir "mil".
    lista.push(grupos.map((g) => g.digitos).join(''));
    return lista;
  }

  /**
   * Busca un número dicho de cualquiera de estas formas y lo devuelve como cifras:
   *   "30123456", "30.123.456", "30 123 456", "tres cero uno dos tres cuatro cinco seis",
   *   "treinta millones ciento veintitrés mil cuatrocientos cincuenta y seis",
   *   "treinta y cinco, quinientos diecisiete, trescientos sesenta y seis" (por grupos),
   *   "mil doscientos treinta y cuatro" o "veinticinco ochenta" (claves de cuatro cifras).
   * Devuelve la primera lectura cuyo largo esté en `largos`, o null.
   */
  function extraerNumero(texto, largos) {
    for (const corrida of corridas(texto)) {
      for (const candidato of candidatos(armarGrupos(corrida))) {
        if (largos.includes(candidato.length)) return candidato;
      }
    }
    return null;
  }

  /**
   * Para la pantalla: ¿la persona sigue dictando un número?
   * Devuelve { valor, hayNumeros, incompleto, conPalabras }:
   *   hayNumeros  hay palabras o cifras de número en lo dicho hasta ahora
   *   incompleto  todavía no alcanza para un número válido, o termina en "mil"/"millones"
   *   conPalabras el número vino dicho en palabras (conviene esperar más antes de darlo por terminado)
   */
  function analizarNumero(texto, largos) {
    const tramos = corridas(texto);
    if (!tramos.length) return { valor: null, hayNumeros: false, incompleto: false, conPalabras: false };
    let valor = null;
    let conPalabras = false;
    for (const tramo of tramos) {
      const grupos = armarGrupos(tramo);
      const hallado = candidatos(grupos).find((c) => largos.includes(c.length));
      if (hallado !== undefined) {
        valor = hallado;
        conPalabras = grupos.some((g) => !g.numeral);
        break;
      }
    }
    const tokens = normalizar(texto).split(' ').filter(Boolean);
    const incompleto = valor === null || MAGNITUDES.has(tokens[tokens.length - 1]);
    return { valor, hayNumeros: true, incompleto, conPalabras };
  }

  const UNIDADES = ['cero', 'uno', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho',
    'nueve', 'diez', 'once', 'doce', 'trece', 'catorce', 'quince', 'dieciséis',
    'diecisiete', 'dieciocho', 'diecinueve', 'veinte', 'veintiuno', 'veintidós',
    'veintitrés', 'veinticuatro', 'veinticinco', 'veintiséis', 'veintisiete',
    'veintiocho', 'veintinueve'];
  const DECENAS = { 3: 'treinta', 4: 'cuarenta', 5: 'cincuenta', 6: 'sesenta',
    7: 'setenta', 8: 'ochenta', 9: 'noventa' };
  const CENTENAS = { 1: 'ciento', 2: 'doscientos', 3: 'trescientos', 4: 'cuatrocientos',
    5: 'quinientos', 6: 'seiscientos', 7: 'setecientos', 8: 'ochocientos', 9: 'novecientos' };

  function menosDeMil(n) {
    if (n === 100) return 'cien';
    const partes = [];
    const c = Math.floor(n / 100);
    const r = n % 100;
    if (c) partes.push(CENTENAS[c]);
    if (r) {
      if (r < 30) {
        partes.push(UNIDADES[r]);
      } else {
        const d = Math.floor(r / 10);
        const u = r % 10;
        partes.push(DECENAS[d] + (u ? ` y ${UNIDADES[u]}` : ''));
      }
    }
    return partes.join(' ');
  }

  /** 'uno' -> 'un', 'veintiuno' -> 'veintiún' (para 'un mil', 'veintiún pesos'). */
  function apocopar(s) {
    if (s.endsWith('veintiuno')) return s.slice(0, -9) + 'veintiún';
    if (s.endsWith('uno')) return s.slice(0, -3) + 'un';
    return s;
  }

  /** Entero 0 .. 999.999.999 en letras (sin apocopar el final). */
  function numeroALetras(n) {
    if (n === 0) return 'cero';
    const partes = [];
    const millones = Math.floor(n / 1000000);
    const resto = n % 1000000;
    const miles = Math.floor(resto / 1000);
    const unidades = resto % 1000;
    if (millones) partes.push(millones === 1 ? 'un millón' : `${apocopar(menosDeMil(millones))} millones`);
    if (miles) partes.push(miles === 1 ? 'mil' : `${apocopar(menosDeMil(miles))} mil`);
    if (unidades) partes.push(menosDeMil(unidades));
    return partes.join(' ');
  }

  /** 85400.5 -> 'ochenta y cinco mil cuatrocientos pesos con cincuenta centavos'. */
  function montoAVoz(monto) {
    const total = Math.round(monto * 100);
    const pesos = Math.floor(total / 100);
    const centavos = total % 100;
    if (pesos === 0 && centavos) {
      return `${apocopar(numeroALetras(centavos))} ${centavos === 1 ? 'centavo' : 'centavos'}`;
    }
    let letras = apocopar(numeroALetras(pesos));
    if (pesos && pesos % 1000000 === 0) letras += ' de pesos';
    else letras += pesos === 1 ? ' peso' : ' pesos';
    if (centavos) {
      letras += ` con ${apocopar(numeroALetras(centavos))} ${centavos === 1 ? 'centavo' : 'centavos'}`;
    }
    return letras;
  }

  function fechaAVoz(d, hoy) {
    let texto = `el ${d.getUTCDate()} de ${MESES[d.getUTCMonth()]}`;
    if (d.getUTCFullYear() !== hoy.getUTCFullYear()) texto += ` de ${d.getUTCFullYear()}`;
    return texto;
  }

  const dias = (n) => (n === 1 ? `${n} día` : `${n} días`);
  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const escapar = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

  // --------------------------------------------------------------------------
  // Intenciones (qué quiere el cliente). Orden = prioridad. Texto ya normalizado.
  // --------------------------------------------------------------------------
  const INTENCIONES = [
    ['salir', /\b(chau|chao|adios|hasta luego|hasta pronto|colgar|salir|finalizar|nada mas|eso es todo|es todo|eso seria todo|seria todo|no necesito nada|no gracias|ya esta|listo gracias)\b/],
    ['operador', /\b(operador|operadora|persona|humano|humana|agente|asesor|asesora|representante|hablar con alguien)\b/],
    ['repetir', /\b(repeti|repite|repetir|repetime|otra vez|de nuevo|no entendi|no escuche)\b/],
    ['ayuda', /\b(ayuda|opciones|que puedo|que podes|que sabes|que haces|para que servis)\b/],
    ['horario', /\b(horario|horarios|sucursal|sucursales|atienden|abren|cierran|atencion)\b/],
    ['pago_medios', /\b(como|donde|forma|formas|medio|medios)\b.*\b(pagar|pago|abonar|abono|cancelar)\b|\b(medios? de pago|formas? de pago|debito automatico)\b/],
    ['mora', /\b(atrasad[oa]s?|vencid[oa]s?|mora|retraso|atraso|me atrase|me pase)\b/],
    ['detalle', /\b(detalle|detalles|resumen|que productos|todos mis|todo lo que|que tengo)\b/],
    ['cuota', /\b(vence|vencen|vencimiento|vencimientos|cuando|fecha|cuota|cuotas|proximo|proxima|tengo que pagar|debo pagar|cuanto pago|cuanto abono|a pagar)\b/],
    ['deuda_total', /\b(deuda|deudas|debo(?! pagar)|adeudo|saldo|total|me falta|me queda|cuanto es)\b/],
    ['gracias', /\b(gracias|genial|perfecto|dale|ok|bueno)\b/],
  ];

  /** Todas las intenciones que aparecen en la frase, en orden de prioridad. */
  function detectarIntenciones(textoNormalizado) {
    return INTENCIONES.filter(([, patron]) => patron.test(textoNormalizado)).map(([nombre]) => nombre);
  }

  const HORARIO_TXT = 'Nuestras sucursales atienden de lunes a viernes, de 10 a 15 horas. '
    + 'La atención telefónica funciona todos los días, de 8 a 20 horas.';
  const PAGO_TXT = 'Podés pagar desde la aplicación o el home banking del banco, en los cajeros '
    + 'automáticos o en cualquier sucursal. También podés adherirte al débito automático '
    + 'desde tu cuenta.';

  function respuesta(texto, fin = false, transferir = false) {
    return { texto, fin, transferir };
  }

  /** Comparación en tiempo constante (equivalente a hmac.compare_digest). */
  function igualesSeguro(a, b) {
    if (a.length !== b.length) return false;
    let dif = 0;
    for (let i = 0; i < a.length; i += 1) dif |= a.charCodeAt(i) ^ b.charCodeAt(i);
    return dif === 0;
  }

  // --------------------------------------------------------------------------
  // El bot
  // --------------------------------------------------------------------------
  class Bot {
    constructor(clientes, hoy) {
      this.clientes = clientes;
      this._hoy = hoy || null;
      this.estado = Estado.ESPERANDO_DNI;
      this.cliente = null;
      this._dniPendiente = null;
      this._intentosId = 0;
      this._malentendidos = 0;
      this._silencios = 0;
      this._ultima = '';
    }

    get hoy() {
      return this._hoy || hoyUTC();
    }

    // ---- API pública -------------------------------------------------------
    saludo(hora = new Date().getHours()) {
      const saludo = hora < 12 ? 'Buen día' : hora < 20 ? 'Buenas tardes' : 'Buenas noches';
      return this._decir(
        `${saludo}, te comunicaste con ${NOMBRE_BANCO}. Soy ${NOMBRE_BOT}, tu asistente virtual. `
        + 'Para ayudarte, primero necesito identificarte. '
        + 'Decime tu número de documento. Podés decirlo dígito por dígito o de corrido.');
    }

    /** Llamar cuando el cliente no dijo nada o no se entendió el audio. */
    noSeEscucho() {
      this._silencios += 1;
      if (this._silencios >= MAX_SILENCIOS) {
        this.estado = Estado.FINALIZADO;
        return respuesta('No logro escucharte, así que voy a finalizar la llamada. '
          + 'Podés volver a llamarnos cuando quieras. ¡Hasta luego!', true);
      }
      return this._decir(`No te escuché. ${this._preguntaPendiente()}`);
    }

    responder(texto) {
      if (this.estado === Estado.FINALIZADO) return respuesta('La llamada ya finalizó.', true);
      const t = normalizar(texto || '');
      if (!t) return this.noSeEscucho();
      this._silencios = 0;

      const intenciones = detectarIntenciones(t);
      const intencion = intenciones.length ? intenciones[0] : null;
      if (intencion === 'salir') return this._despedida();
      if (intencion === 'operador') return this._transferir();
      if (intencion === 'repetir') return respuesta(this._ultima || 'Todavía no dije nada para repetir.');
      if (intencion === 'horario' || intencion === 'pago_medios') { // info pública, sin identificar
        const base = intencion === 'horario' ? HORARIO_TXT : PAGO_TXT;
        return this._decir(`${base} ${this._preguntaPendiente()}`);
      }

      if (this.estado === Estado.ESPERANDO_DNI) return this._pasoDni(t);
      if (this.estado === Estado.ESPERANDO_PIN) return this._pasoPin(t);
      return this._atender(t, intenciones);
    }

    // ---- Identificación ----------------------------------------------------
    _pasoDni(t) {
      const dni = extraerNumero(t, [7, 8]);
      if (dni === null) {
        return this._falloIdentificacion('No llegué a entender el número. Decime tu documento otra vez, sin apuro.');
      }
      this._dniPendiente = dni;
      this.estado = Estado.ESPERANDO_PIN;
      return this._decir('Gracias. Ahora decime tu clave de cuatro dígitos.');
    }

    _pasoPin(t) {
      const pin = extraerNumero(t, [4]);
      if (pin === null) {
        return this._falloIdentificacion(
          'No llegué a entender la clave. Decime los cuatro dígitos otra vez, sin apuro.', false);
      }
      const cliente = this.clientes[this._dniPendiente || ''];
      if (cliente && igualesSeguro(cliente.pin, pin)) {
        this.cliente = cliente;
        this.estado = Estado.AUTENTICADO;
        this._intentosId = 0;
        return this._decir(
          `Perfecto, ${cliente.nombre.split(' ')[0]}. ¿En qué te puedo ayudar? Podés consultarme `
          + 'cuánto debés en total, cuándo vence tu próxima cuota, o el detalle de tus productos.');
      }
      // No se revela si falló el documento o la clave.
      return this._falloIdentificacion(
        'No pude validar tus datos. Probemos de nuevo. Decime tu número de documento.');
    }

    _falloIdentificacion(mensaje, volverADni = true) {
      this._intentosId += 1;
      if (this._intentosId >= MAX_INTENTOS_IDENTIFICACION) {
        return this._transferir('Por seguridad no puedo continuar con la identificación. '
          + 'Te comunico con un operador. Aguardá en línea, por favor.');
      }
      if (volverADni) {
        this.estado = Estado.ESPERANDO_DNI;
        this._dniPendiente = null;
      }
      return this._decir(mensaje);
    }

    // ---- Consultas ---------------------------------------------------------
    _atender(t, intenciones) {
      const intencion = intenciones.length ? intenciones[0] : null;
      if (intencion === null) return this._noEntendido();
      this._malentendidos = 0;

      if (intencion === 'gracias') return this._decir('¡De nada! ¿Necesitás algo más?');
      if (intencion === 'ayuda') {
        return this._decir(
          'Puedo decirte cuánto debés en total, cuándo vence tu próxima cuota y de cuánto es, '
          + 'si tenés algo vencido, y el detalle de cada producto. También podés preguntar por un '
          + 'producto en particular, por ejemplo tu tarjeta o tu préstamo. ¿Qué querés saber?');
      }

      if (!this.cliente.productos.length) {
        return this._decir('Buenas noticias: no registro deudas ni vencimientos a tu nombre. '
          + '¿Puedo ayudarte con algo más?');
      }

      const [productos, filtrado] = this._filtrar(this.cliente.productos, t);
      let pedidos = intenciones.filter((i) => ['mora', 'detalle', 'cuota', 'deuda_total'].includes(i));
      if (pedidos.includes('cuota') && pedidos.includes('deuda_total')
          && (pedidos[0] === 'cuota' || pedidos[0] === 'deuda_total')) {
        pedidos = ['deuda_total', 'cuota']; // pregunta doble: "cuánto debo y cuándo vence"
      } else {
        pedidos = pedidos.slice(0, 1);
      }

      const partes = [];
      let cierre = '¿Algo más?';
      for (const pedido of pedidos) {
        if (pedido === 'mora') {
          const [texto, hayVencidos] = this._textoMora(productos);
          partes.push(texto);
          if (hayVencidos) cierre = '¿Querés saber cómo pagar?';
        } else if (pedido === 'cuota') {
          partes.push(this._textoCuota(productos));
        } else if (pedido === 'deuda_total') {
          partes.push(this._textoDeuda(productos, filtrado));
        } else {
          partes.push(this._textoDetalle(productos));
        }
      }
      return this._decir(`${partes.join(' ')} ${cierre}`);
    }

    /** Si el cliente nombra un producto ('la tarjeta', 'el hipotecario'), se limita a ese. */
    _filtrar(productos, t) {
      const elegidos = productos.filter((p) => palabrasClave(p).some((k) => new RegExp(`\\b${escapar(k)}`).test(t)));
      return elegidos.length ? [elegidos, true] : [productos, false];
    }

    _vencimientoEnVoz(p) {
      const d = diasEntre(p.vencimiento, this.hoy);
      const fecha = fechaAVoz(p.vencimiento, this.hoy);
      if (d > 1) return `vence ${fecha}, dentro de ${dias(d)}`;
      if (d === 1) return 'vence mañana';
      if (d === 0) return 'vence hoy';
      if (d === -1) return `venció ayer, ${fecha}, y figura vencida`;
      return `venció ${fecha}, hace ${dias(-d)}, y figura vencida`;
    }

    _frasePago(p) {
      const monto = montoAVoz(p.montoProximo);
      const sujeto = (p.tipo === 'tarjeta' || !p.cuotaActual)
        ? `El pago mínimo de tu ${p.nombre} es de ${monto}`
        : `La cuota ${p.cuotaActual} de ${p.cuotasTotal} de tu ${p.nombre} es de ${monto}`;
      return `${sujeto} y ${this._vencimientoEnVoz(p)}`;
    }

    _porVencimiento(productos) {
      return [...productos].sort((a, b) => a.vencimiento.getTime() - b.vencimiento.getTime());
    }

    _textoCuota(productos) {
      const ordenados = this._porVencimiento(productos);
      if (ordenados.length === 1) return `${this._frasePago(ordenados[0])}.`;
      const frases = ordenados.map((p) => this._frasePago(p)).join('. ');
      return `Tenés ${ordenados.length} pagos próximos. ${frases}.`;
    }

    _textoDeuda(productos, filtrado) {
      if (productos.length === 1) {
        const p = productos[0];
        return `Tu saldo pendiente en tu ${p.nombre} es de ${montoAVoz(p.saldoTotal)}.`;
      }
      const total = Math.round(productos.reduce((s, p) => s + p.saldoTotal, 0) * 100) / 100;
      const partes = productos.map((p) => `${p.nombre}, ${montoAVoz(p.saldoTotal)}`).join('; ');
      const alcance = filtrado ? 'en esos productos' : 'con el banco';
      return `Tu deuda total ${alcance} es de ${montoAVoz(total)}. Se compone de: ${partes}.`;
    }

    _textoDetalle(productos) {
      const bloques = this._porVencimiento(productos).map((p) => (
        `Tu ${p.nombre}: saldo pendiente de ${montoAVoz(p.saldoTotal)}. ${this._frasePago(p)}.`));
      return `Tenés ${productos.length} producto${productos.length !== 1 ? 's' : ''}. ${bloques.join(' ')}`;
    }

    /** Devuelve [texto, hayPagosVencidos]. */
    _textoMora(productos) {
      const vencidos = productos.filter((p) => p.vencimiento.getTime() < this.hoy.getTime());
      if (!vencidos.length) return ['Estás al día: no tenés pagos vencidos.', false];
      const partes = vencidos.map((p) => (
        `tu ${p.nombre} tiene un pago vencido de ${montoAVoz(p.montoProximo)}, hace ${dias(diasEntre(this.hoy, p.vencimiento))}`));
      return [`${cap(partes.join('; '))}. Te recomiendo regularizarlo cuanto antes, `
        + 'porque pueden aplicarse intereses por mora.', true];
    }

    // ---- Utilidades de conversación ---------------------------------------
    _noEntendido() {
      this._malentendidos += 1;
      if (this._malentendidos === 1) {
        return this._decir('Disculpá, no te entendí. Podés preguntarme cuánto debés, cuándo vence '
          + 'tu próxima cuota, o pedirme el detalle de tus productos.');
      }
      if (this._malentendidos < MAX_MALENTENDIDOS) {
        return this._decir('Perdón, sigo sin entenderte. Si preferís hablar con una persona, decime operador.');
      }
      return this._transferir('No logro entenderte, así que te comunico con un operador. Aguardá en línea, por favor.');
    }

    _preguntaPendiente() {
      if (this.estado === Estado.ESPERANDO_DNI) return 'Decime tu número de documento.';
      if (this.estado === Estado.ESPERANDO_PIN) return 'Decime tu clave de cuatro dígitos.';
      return '¿En qué te puedo ayudar?';
    }

    _transferir(mensaje) {
      this.estado = Estado.FINALIZADO;
      return respuesta(mensaje || 'Entendido, te comunico con un operador. Por favor, aguardá en línea.', true, true);
    }

    _despedida() {
      this.estado = Estado.FINALIZADO;
      return respuesta(`Gracias por comunicarte con ${NOMBRE_BANCO}. ¡Que tengas un excelente día!`, true);
    }

    _decir(texto) {
      this._ultima = texto;
      return respuesta(texto);
    }
  }

  /** Bot listo para usar, con los clientes de prueba calculados respecto de `hoy`. */
  function crearBot(hoy) {
    const h = hoy || hoyUTC();
    return new Bot(cargarClientes(h), h);
  }

  return {
    NOMBRE_BANCO, NOMBRE_BOT, Estado, CLIENTES_DEMO, Bot, crearBot, cargarClientes,
    hoyUTC, fechaISO, normalizar, extraerNumero, analizarNumero, numeroALetras, montoAVoz, fechaAVoz,
    detectarIntenciones,
  };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = Cerebro;
