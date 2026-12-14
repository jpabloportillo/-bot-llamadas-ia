// Corre las conversaciones y los dictados de números de un archivo JSON contra js/cerebro.js
// y escribe los resultados en stdout. Lo usa tests/paridad.py para comprobar que la versión web
// responde igual que la de Python.
const fs = require('fs');
const path = require('path');
const Cerebro = require('../js/cerebro.js');

const HOY = Cerebro.fechaISO('2026-10-07'); // misma fecha fija que usa paridad.py
const entrada = JSON.parse(fs.readFileSync(path.resolve(process.argv[2]), 'utf8'));

const res = (r) => [r.texto, r.fin, r.transferir];
const conversaciones = entrada.conversaciones.map((conv) => {
  const bot = Cerebro.crearBot(HOY);
  const pasos = [res(bot.saludo(10))];
  for (const frase of conv) pasos.push(res(frase === null ? bot.noSeEscucho() : bot.responder(frase)));
  return pasos;
});
const numeros = entrada.numeros.map(([texto, largos]) => Cerebro.extraerNumero(texto, largos));
process.stdout.write(JSON.stringify({ conversaciones, numeros }));
