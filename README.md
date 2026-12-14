# AIvoicebot — asistente de voz para atención bancaria

Bot que atiende llamadas de clientes: **escucha lo que dicen, entiende qué piden y responde hablando**. El caso de ejemplo es el de un banco ficticio: el cliente se identifica y consulta cuánto debe, cuándo vence su próxima cuota y de cuánto es.

**Demo en línea:** `https://TU-USUARIO.github.io/bot-llamadas-ia/` (reemplazar por el link propio una vez publicado, ver «Publicar la demo»)

> Proyecto personal de práctica. El banco, los clientes y los montos son inventados.

## Dos versiones, un mismo cerebro

| | Dónde corre | Cómo se usa | Para qué sirve |
|---|---|---|---|
| **Web** (`index.html`, `js/`, `css/`) | En el navegador, sin instalar nada | Abrir el link, tocar **Llamar** y hablar o escribir | Mostrarlo a otras personas desde cualquier computadora |
| **Python** (`python/`) | En la computadora, por consola | `python bot.py` | Versión de escritorio con micrófono y voz del sistema |

Las dos comparten la misma lógica de conversación (`js/cerebro.js` y `python/cerebro.py`), y una prueba automática (`tests/paridad.py`) verifica que respondan **exactamente igual** ante cientos de conversaciones.

## Qué hace

- Se identifica al cliente con **documento y clave**. Sin eso no se da ningún dato.
- Responde por **deuda total**, **próxima cuota y vencimiento**, **pagos vencidos**, **detalle de productos** y preguntas por un producto puntual («¿cuánto debo de la tarjeta?»).
- Entiende **preguntas dobles** («cuánto debo en total y cuándo vence mi próxima cuota»).
- Dice los montos y fechas **en letras**, como los diría una persona («ochenta y cinco mil cuatrocientos pesos con cincuenta centavos»).
- Maneja los casos incómodos: silencios, frases que no entiende, pedido de operador, repetir lo último, despedida.

## Cómo está armado

```
 micrófono ──► voz a texto ──► CEREBRO (texto → texto) ──► texto a voz ──► parlante
              (Web Speech API)   reglas + datos del cliente   (voz del navegador)
```

El cerebro no sabe nada de audio: recibe una frase y devuelve una respuesta. Por eso se prueba con tests, y por eso se puede cambiar el «micrófono y parlante» por una línea telefónica real (Twilio Voice, Asterisk/SIP, Amazon Connect) sin tocar la lógica.

```
index.html          pantalla de la demo web
css/estilos.css     estilos (modo claro y oscuro)
js/cerebro.js       cerebro (versión web)
js/app.js           micrófono, voz y pantalla (versión web)
python/             versión de escritorio: cerebro.py, bot.py, clientes.json, tests
tests/              tests del cerebro web, paridad con Python y prueba en navegador
```

## Probarlo

**Clientes de prueba**

| Cliente | Documento | Clave | Situación |
|---|---|---|---|
| María Fernández | 30123456 | 1234 | Préstamo personal y tarjeta, al día |
| Carlos Gómez | 27456789 | 4321 | Hipotecario al día y prendario vencido |
| Lucía Ramírez | 35987654 | 2580 | Sin deudas |

**Frases para probar:** «¿Cuánto debo en total?», «¿Cuándo vence mi próxima cuota?», «¿Tengo algo vencido?», «¿Cuánto debo de la tarjeta?», «¿Cómo puedo pagar?», «Quiero hablar con un operador», «Eso sería todo».

**Versión web en la computadora**, sin publicarla:

```bash
python -m http.server 8000      # desde la carpeta del proyecto
# abrir http://localhost:8000 en Chrome o Edge y permitir el micrófono
```

**Versión Python:** ver `python/README.md`.

## Tests

```bash
node --test tests/cerebro.test.js      # cerebro web
python -m unittest discover -s python -p "tests_cerebro.py"   # cerebro Python (desde la raíz)
python tests/paridad.py                # web y Python responden igual
python tests/e2e_navegador.py          # recorre la pantalla en un navegador con micrófono y voz simulados
```

La prueba de navegador usa Playwright (`pip install playwright && playwright install chromium`). El audio real no se puede automatizar: se prueba a mano.

## Publicar la demo (GitHub Pages)

1. Crear un repositorio **público** en GitHub llamado `bot-llamadas-ia`.
2. **Add file → Upload files** y arrastrar el contenido de esta carpeta (`index.html`, `css`, `js`, `python`, `tests`, `README.md`). Confirmar con **Commit changes**.
3. En **Settings → Pages**, elegir *Deploy from a branch*, rama `main`, carpeta `/ (root)` y **Save**.
4. En uno o dos minutos la demo queda en `https://TU-USUARIO.github.io/bot-llamadas-ia/`. Pegar ese link arriba, en «Demo en línea».

GitHub Pages sirve el sitio por HTTPS, que es lo que el navegador exige para dejar usar el micrófono.

## Limitaciones conocidas

- **Navegador:** el reconocimiento de voz funciona en Chrome y Edge (escritorio y Android). Firefox no lo ofrece y Safari es irregular; en esos casos la demo funciona escribiendo.
- **Privacidad:** el reconocimiento lo hace el navegador y, en Chrome, el audio se procesa en servidores de Google. Por eso la demo usa datos ficticios y pide no decir datos reales.
- **Celulares:** Chrome de Android solo deja abrir el micrófono después de un toque, así que ahí la demo usa el botón **«Tocá para hablar»** (también se puede activar en escritorio con la casilla del mismo nombre). Si algo falla, el aviso en pantalla muestra el código técnico («detalle: …»).
- **Documento y clave:** se pueden decir dígito por dígito, de corrido («treinta y cinco millones quinientos diecisiete mil trescientos sesenta y seis») o por grupos («treinta y cinco millones, quinientos diez y siete, trescientos sesenta y seis»). Mientras la persona dicta, el bot espera más tiempo antes de darla por terminada.
- **Lo que no se puede probar sin un teléfono real:** el audio de verdad en Chrome de Android. Los tests simulan el micrófono y la voz; la prueba final hay que hacerla a mano.
- Las intenciones se detectan con **reglas**. Alcanzan para un dominio acotado; para conversaciones más libres se puede reemplazar `detectarIntenciones` por un modelo de lenguaje y dejar el resto igual.
- Los datos están dentro del código. En producción vendrían de la API o base del banco, y las claves irían cifradas, con un segundo factor.
- Sofía no se interrumpe si se le habla mientras responde con voz.

## Próximos pasos posibles

- Conectarlo a una línea telefónica real con Twilio Voice.
- Entender números dichos en palabras.
- Reemplazar las reglas por un modelo de lenguaje con herramientas (consultar saldo, registrar un compromiso de pago).
- Guardar métricas de las llamadas (motivos de consulta, transferencias a operador).
