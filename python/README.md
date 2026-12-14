# Bot de atención telefónica (demo "Banco Andino")

Bot que **escucha por el micrófono, entiende lo que pide el cliente y le responde con voz**.
Caso de ejemplo: un cliente llama, se identifica y consulta deudas, cuotas y vencimientos de un banco.

## Instalación

Python 3.9 o superior.

```bash
pip install -r requirements.txt
```

`PyAudio` es lo que accede al micrófono y a veces da problemas al instalar:

| Sistema | Qué hacer |
|---|---|
| Windows | `pip install pyaudio` normalmente alcanza (hay ruedas precompiladas). |
| macOS | `brew install portaudio` y después `pip install pyaudio`. |
| Linux | `sudo apt install portaudio19-dev python3-pyaudio espeak-ng` y después `pip install -r requirements.txt`. |

El reconocimiento de voz usa el servicio gratuito de Google (**necesita internet**).
La voz del bot usa `pyttsx3`, que habla con las voces instaladas en el sistema (en Windows, instalá una voz en español desde *Configuración > Hora e idioma > Voz* si no tenés una).

## Cómo usarlo

```bash
python bot.py                      # micrófono + voz: "línea libre", Enter simula una llamada entrante
python bot.py --texto              # sin audio: escribís en vez de hablar (ideal para probar la lógica)
python bot.py --sin-voz            # hablás, pero el bot responde solo en pantalla
python bot.py --probar-voz         # prueba solo la voz: dice 3 frases seguidas (todas deben sonar)
python bot.py --listar-microfonos  # ver micrófonos disponibles
python bot.py --microfono 2        # elegir uno
python bot.py --hoy 2026-10-07     # fijar "la fecha de hoy" para demos reproducibles
python -m unittest tests_cerebro -v   # correr los tests (29)
```

> Los vencimientos de `clientes.json` se expresan como `vence_en_dias` (días desde hoy, negativo = ya vencido), así la demo
> siempre se ve coherente. También se admite una fecha fija con `"vencimiento": "AAAA-MM-DD"`.

### Clientes de prueba (ficticios, en `clientes.json`)

| DNI | Clave | Qué tiene |
|---|---|---|
| 30123456 | 1234 | Préstamo personal + tarjeta Visa (al día) |
| 27456789 | 4321 | Hipotecario al día + prendario **vencido** |
| 35987654 | 2580 | Sin deudas |

### Conversación de ejemplo

> **Sofía:** Buenas tardes, te comunicaste con Banco Andino. Soy Sofía, tu asistente virtual. … Decime tu número de documento.
> **Cliente:** 30123456
> **Sofía:** Gracias. Ahora decime tu clave de cuatro dígitos.
> **Cliente:** uno dos tres cuatro
> **Sofía:** Perfecto, María. ¿En qué te puedo ayudar? …
> **Cliente:** ¿Cuándo vence mi próxima cuota?
> **Sofía:** La cuota 11 de 24 de tu préstamo personal es de ochenta y cinco mil cuatrocientos pesos con cincuenta centavos y vence el 15 de octubre, dentro de 8 días. …
> **Cliente:** ¿Y cuánto debo de la tarjeta?
> **Sofía:** Tu saldo pendiente en tu tarjeta Visa es de ciento cuarenta y ocho mil doscientos cincuenta pesos.

Lo que entiende: deuda total, próxima cuota/vencimiento, pagos vencidos, detalle de productos, consultas por producto
("la tarjeta", "el hipotecario"), cómo pagar, horarios, repetir, pedir un operador y despedirse.

## Cómo está armado

```
bot.py      -> "oídos y boca": micrófono (SpeechRecognition), voz (pyttsx3), registro de llamadas
cerebro.py  -> lógica de la conversación: texto entra, texto sale (sin audio)
clientes.json -> datos ficticios
tests_cerebro.py -> tests de la lógica
```

La separación es la clave del diseño: `cerebro.py` no sabe de audio. Para pasar de la demo a una
línea telefónica real, se reemplazan solo `EntradaMicrofono` y `SalidaVoz` por un proveedor de telefonía
(Twilio Voice, Asterisk/SIP, Amazon Connect, etc.) y `clientes.json` por la API/base del banco.
La lógica de conversación no cambia.

## Decisiones de seguridad que ya incluye

- Ningún dato de deuda se da antes de validar **DNI + clave**.
- Si falla la validación no se aclara si falló el DNI o la clave (evita adivinar DNIs válidos).
- A los 3 intentos fallidos se transfiere a un operador.
- El registro `llamadas.log` **no guarda** DNI ni clave.
- En modo `--texto` la clave se tipea oculta.

Pendiente para producción: guardar claves hasheadas (no en texto plano como en este JSON de demo),
usar un método de verificación más robusto (OTP, biometría de voz), cifrado y cumplimiento de la
normativa de datos personales aplicable.

## Limitaciones conocidas

- Los números dichos en forma de palabras compuestas ("treinta millones ciento veintitrés mil…") no se interpretan;
  se esperan dígitos ("30123456" o "tres cero uno…"), que es como el reconocimiento los suele devolver.
- El bot no se interrumpe si el cliente habla mientras él responde (no hay *barge-in*).
- Las intenciones se detectan por reglas (expresiones regulares). Alcanza para un dominio acotado como este; para
  conversaciones más libres se puede reemplazar `detectar_intencion` por un modelo de lenguaje manteniendo el resto.
- Los horarios y medios de pago de `cerebro.py` son texto de ejemplo.
