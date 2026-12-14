// Tests de la lógica de la versión web. Ejecutar:  node --test tests/cerebro.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const Cerebro = require('../js/cerebro.js');

const { Estado, extraerNumero, analizarNumero, numeroALetras, fechaAVoz, montoAVoz } = Cerebro;
const HOY = Cerebro.fechaISO('2026-10-07');

const nuevoBot = () => Cerebro.crearBot(HOY);

function identificar(bot, dni = '30123456', pin = '1234') {
  bot.saludo();
  bot.responder(`mi documento es ${dni}`);
  return bot.responder(`mi clave es ${pin}`);
}

test('monto a voz', () => {
  const casos = new Map([
    [85400.5, 'ochenta y cinco mil cuatrocientos pesos con cincuenta centavos'],
    [1195607.0, 'un millón ciento noventa y cinco mil seiscientos siete pesos'],
    [15982800.0, 'quince millones novecientos ochenta y dos mil ochocientos pesos'],
    [32000, 'treinta y dos mil pesos'],
    [21000, 'veintiún mil pesos'],
    [31000, 'treinta y un mil pesos'],
    [1000000, 'un millón de pesos'],
    [2000000, 'dos millones de pesos'],
    [101, 'ciento un pesos'],
    [1, 'un peso'],
    [100, 'cien pesos'],
    [0.01, 'un centavo'],
  ]);
  for (const [monto, esperado] of casos) assert.equal(montoAVoz(monto), esperado, String(monto));
});

test('extraer número', () => {
  assert.equal(extraerNumero('mi dni es 30123456', [7, 8]), '30123456');
  assert.equal(extraerNumero('es el 30.123.456', [7, 8]), '30123456');
  assert.equal(extraerNumero('30 123 456 gracias', [7, 8]), '30123456');
  assert.equal(extraerNumero('tres cero uno dos tres cuatro cinco seis', [7, 8]), '30123456');
  assert.equal(extraerNumero('uno dos tres cuatro', [4]), '1234');
  assert.equal(extraerNumero('no me acuerdo', [4]), null);
  assert.equal(extraerNumero('12345', [4]), null);
});

test('extraer número en palabras, por grupos y con cifras', () => {
  const casos = [
    ['treinta y cinco millones quinientos diecisiete mil trescientos sesenta y seis', [7, 8], '35517366'],
    ['treinta millones ciento veintitrés mil cuatrocientos cincuenta y seis', [7, 8], '30123456'],
    ['veintisiete millones cuatrocientos cincuenta y seis mil setecientos ochenta y nueve', [7, 8], '27456789'],
    // por grupos, sin decir "mil" (así lo dicta la gente)
    ['treinta y cinco millones, quinientos diez y siete, trescientos sesenta y seis', [7, 8], '35517366'],
    ['treinta y cinco, quinientos diecisiete, trescientos sesenta y seis', [7, 8], '35517366'],
    ['35 millones 517 mil 366', [7, 8], '35517366'],
    ['treinta y cinco millones eh quinientos diecisiete mil trescientos sesenta y seis', [7, 8], '35517366'],
    ['eh... mi dni es, este, 30 123 456', [7, 8], '30123456'],
    // claves de cuatro cifras
    ['mil doscientos treinta y cuatro', [4], '1234'],
    ['dos mil quinientos ochenta', [4], '2580'],
    ['veinticinco ochenta', [4], '2580'],
    ['doce treinta y cuatro', [4], '1234'],
    ['cuatro tres dos uno', [4], '4321'],
    // un documento de siete cifras
    ['cinco millones cien mil doscientos tres', [7, 8], '5100203'],
  ];
  for (const [frase, largos, esperado] of casos) assert.equal(extraerNumero(frase, largos), esperado, frase);
  for (const frase of ['treinta y cinco', 'mil gracias por todo', 'quinientos diecisiete', 'no sé cuál es']) {
    assert.equal(extraerNumero(frase, [7, 8]), null, frase);
  }
});

test('cualquier número escrito en letras vuelve a leerse igual', () => {
  let semilla = 7;
  const azar = () => { semilla = (semilla * 1103515245 + 12345) % 2147483648; return semilla / 2147483648; };
  for (let i = 0; i < 1500; i += 1) {
    const n = 1000000 + Math.floor(azar() * 98999999);
    assert.equal(extraerNumero(numeroALetras(n), [7, 8]), String(n), numeroALetras(n));
  }
  for (let n = 1000; n < 10000; n += 1) assert.equal(extraerNumero(numeroALetras(n), [4]), String(n), numeroALetras(n));
});

test('analizar número: detecta si la persona sigue dictando', () => {
  const dni = [7, 8];
  assert.deepEqual(analizarNumero('hola', dni), { valor: null, hayNumeros: false, incompleto: false, conPalabras: false });
  const medio = analizarNumero('treinta y cinco millones', dni);
  assert.ok(medio.incompleto && medio.conPalabras, 'termina en "millones": falta el resto');
  assert.ok(analizarNumero('30 123', dni).incompleto, 'faltan cifras');
  assert.ok(analizarNumero('veinticinco', [4]).incompleto);
  const cifras = analizarNumero('30 123 456', dni);
  assert.ok(!cifras.incompleto && !cifras.conPalabras && cifras.valor === '30123456');
  const palabras = analizarNumero('treinta y cinco millones quinientos diecisiete mil trescientos sesenta y seis', dni);
  assert.ok(!palabras.incompleto && palabras.conPalabras && palabras.valor === '35517366');
  assert.ok(analizarNumero('treinta y cinco millones quinientos diecisiete mil', dni).incompleto, 'termina en "mil"');
});

test('fecha a voz', () => {
  assert.equal(fechaAVoz(Cerebro.fechaISO('2026-10-15'), HOY), 'el 15 de octubre');
  assert.equal(fechaAVoz(Cerebro.fechaISO('2027-01-03'), HOY), 'el 3 de enero de 2027');
});

test('identificación: flujo correcto', () => {
  const bot = nuevoBot();
  assert.match(bot.saludo().texto, /Banco Andino/);
  bot.responder('eh... 3 0 1 2 3 4 5 6');
  assert.equal(bot.estado, Estado.ESPERANDO_PIN);
  const r = bot.responder('uno dos tres cuatro');
  assert.equal(bot.estado, Estado.AUTENTICADO);
  assert.match(r.texto, /María/);
});

test('no da datos sin identificar', () => {
  const bot = nuevoBot();
  bot.saludo();
  const r = bot.responder('cuánto debo');
  assert.equal(bot.estado, Estado.ESPERANDO_DNI);
  assert.doesNotMatch(r.texto, /pesos/);
});

test('no revela si el documento existe', () => {
  const malDni = nuevoBot();
  const malPin = nuevoBot();
  malDni.saludo();
  malPin.saludo();
  malDni.responder('11111111');
  const t1 = malDni.responder('1234').texto;
  malPin.responder('30123456');
  const t2 = malPin.responder('9999').texto;
  assert.equal(t1, t2);
});

test('tres fallos transfieren a un operador', () => {
  const bot = nuevoBot();
  bot.saludo();
  let r;
  for (let i = 0; i < 3; i += 1) {
    bot.responder('30123456');
    r = bot.responder('0000');
  }
  assert.ok(r.transferir && r.fin);
});

test('horario sin identificar y retoma la pregunta', () => {
  const bot = nuevoBot();
  bot.saludo();
  const r = bot.responder('a qué hora abren las sucursales');
  assert.match(r.texto, /lunes a viernes/);
  assert.match(r.texto, /documento/);
  assert.equal(bot.estado, Estado.ESPERANDO_DNI);
});

test('consultas de una cliente con préstamo y tarjeta', () => {
  const dicho = (frase) => {
    const bot = nuevoBot();
    identificar(bot);
    return bot.responder(frase).texto;
  };
  assert.match(dicho('¿cuánto debo en total?'),
    /un millón trescientos cuarenta y tres mil ochocientos cincuenta y siete pesos/);
  const cuota = dicho('¿cuándo vence mi próxima cuota?');
  assert.match(cuota.toLowerCase(), /la cuota 11 de 24/);
  assert.match(cuota, /ochenta y cinco mil cuatrocientos pesos con cincuenta centavos/);
  assert.match(cuota, /el 15 de octubre, dentro de 8 días/);
  const tarjeta = dicho('cuánto debo de la tarjeta');
  assert.match(tarjeta, /ciento cuarenta y ocho mil doscientos cincuenta pesos/);
  assert.doesNotMatch(tarjeta, /préstamo/);
  assert.match(dicho('tengo algo vencido?'), /al día/);
  assert.match(dicho('cómo puedo pagar'), /home banking/);
  const detalle = dicho('dame el detalle');
  assert.match(detalle, /préstamo personal/);
  assert.match(detalle, /tarjeta Visa/);
});

test('repetir y despedirse', () => {
  const bot = nuevoBot();
  identificar(bot);
  const primera = bot.responder('cuándo vence la tarjeta').texto;
  assert.equal(bot.responder('repetí por favor').texto, primera);
  const r = bot.responder('no, nada más, gracias');
  assert.ok(r.fin && !r.transferir);
});

test('cliente con un préstamo vencido', () => {
  const bot = nuevoBot();
  identificar(bot, '27456789', '4321');
  const mora = bot.responder('tengo cuotas atrasadas?').texto;
  assert.match(mora.toLowerCase(), /préstamo prendario/);
  assert.match(mora, /hace 6 días/);
  assert.match(mora, /cincuenta y cuatro mil novecientos pesos/);
  assert.doesNotMatch(mora, /hipotecario/);
  assert.ok(mora.endsWith('¿Querés saber cómo pagar?'));

  const otro = nuevoBot();
  identificar(otro, '27456789', '4321');
  const venc = otro.responder('cuándo vencen mis cuotas').texto;
  assert.ok(venc.indexOf('prendario') < venc.indexOf('hipotecario'), 'el vencido va primero');
  assert.match(venc, /dentro de 3 días/);
});

test('cliente sin deudas', () => {
  const bot = nuevoBot();
  identificar(bot, '35987654', '2580');
  assert.match(bot.responder('cuánto debo').texto, /no registro deudas/);
});

test('robustez: no entender escala a un operador', () => {
  const bot = nuevoBot();
  identificar(bot);
  const r1 = bot.responder('blablabla');
  const r2 = bot.responder('trululu');
  const r3 = bot.responder('zzzz');
  assert.ok(!(r1.fin || r2.fin));
  assert.match(r2.texto, /operador/);
  assert.ok(r3.transferir);
});

test('robustez: tres silencios cortan la llamada', () => {
  const bot = nuevoBot();
  bot.saludo();
  assert.ok(!bot.noSeEscucho().fin);
  assert.ok(!bot.noSeEscucho().fin);
  assert.ok(bot.noSeEscucho().fin);
});

test('robustez: pedir un operador y entrada vacía', () => {
  const bot = nuevoBot();
  bot.saludo();
  assert.match(bot.responder('   ').texto, /No te escuché/);
  assert.ok(bot.responder('quiero hablar con una persona').transferir);
});

test('frases reales de las pruebas', () => {
  const bot = nuevoBot();
  identificar(bot);
  const t = bot.responder('Eh Necesito saber cuánto debo en total y también Cuánto cuándo vence mi próxima cuota').texto;
  assert.match(t, /un millón trescientos cuarenta y tres mil ochocientos cincuenta y siete pesos/);
  assert.match(t.toLowerCase(), /la cuota 11 de 24/);
  assert.equal(t.split('¿Algo más?').length - 1, 1);

  for (const frase of ['no eso sería todo', 'eso sería todo muchas gracias', 'salir', 'No gracias']) {
    const b = nuevoBot();
    identificar(b);
    const r = b.responder(frase);
    assert.ok(r.fin && !r.transferir, frase);
  }

  const b2 = nuevoBot();
  identificar(b2);
  const pagar = b2.responder('cuánto debo pagar este mes').texto;
  assert.match(pagar.toLowerCase(), /la cuota 11 de 24/);
  assert.doesNotMatch(pagar, /deuda total/);
});
