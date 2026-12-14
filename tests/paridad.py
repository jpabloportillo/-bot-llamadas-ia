"""
Prueba de paridad: la versión web (js/cerebro.js) tiene que responder EXACTAMENTE igual
que la de Python (python/cerebro.py) ante las mismas conversaciones.

Uso (desde la raíz del repositorio, con Python y Node instalados):
    python tests/paridad.py
"""
import json
import random
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "python"))
from cerebro import BotLlamadas, cargar_clientes, extraer_numero, numero_a_letras  # noqa: E402

HOY = date(2026, 10, 7)

LOGINS = {
    "maria": ["mi documento es 30123456", "mi clave es 1234"],
    "carlos": ["27456789", "cuatro tres dos uno"],
    "lucia": ["35.987.654", "2 5 8 0"],
    # los mismos clientes, dictando los números en palabras
    "maria_palabras": ["treinta millones ciento veintitrés mil cuatrocientos cincuenta y seis", "mil doscientos treinta y cuatro"],
    "carlos_grupos": ["veintisiete, cuatrocientos cincuenta y seis, setecientos ochenta y nueve", "cuarenta y tres, veintiuno"],
    "lucia_palabras": ["treinta y cinco millones novecientos ochenta y siete mil seiscientos cincuenta y cuatro", "veinticinco ochenta"],
}

FRASES = [
    "¿cuánto debo en total?", "¿cuándo vence mi próxima cuota?", "cuánto debo de la tarjeta",
    "tengo algo vencido?", "cómo puedo pagar", "dame el detalle", "repetí por favor",
    "no, nada más, gracias", "tengo cuotas atrasadas?", "cuándo vencen mis cuotas",
    "cuánto me falta del hipotecario", "blablabla", "quiero hablar con una persona", "   ", "", None,
    "Eh Necesito saber cuánto debo en total y también Cuánto cuándo vence mi próxima cuota",
    "tengo alguna otra deuda?", "no eso sería todo", "salir", "cuánto debo pagar este mes",
    "qué puedo preguntar", "ayuda", "a qué hora abren las sucursales", "gracias", "perfecto",
    "cuánto debo del préstamo personal", "cuándo vence la visa", "resumen de todo",
    "me atrasé con el auto?", "cuánto es mi saldo del prendario", "repetí", "hola", "30123456",
    "uno dos tres cuatro", "débito automático", "dónde pago", "cuota del hipotecario", "qué tengo",
    "cuánto pago de la tarjeta y cuándo vence", "mi deuda de la casa", "ñandú", "CUÁNTO DEBO!!!",
    "no necesito nada", "chau", "pasame con un operador", "no entendí", "de nuevo",
]


def conversaciones():
    convs = []
    for nombre, login in LOGINS.items():
        for f in FRASES:
            convs.append(login + [f])
        # pares de preguntas seguidas
        for i, f in enumerate(FRASES):
            convs.append(login + [f, FRASES[(i * 7 + 3) % len(FRASES)], FRASES[(i * 5 + 1) % len(FRASES)]])
    for f in FRASES:                                  # sin identificarse
        convs.append([f])
        convs.append(["30123456", f])
    convs += [                                        # fallos de identificación y silencios
        ["11111111", "1234", "30123456", "9999", "30123456", "0000"],
        ["30123456", "1111", "30123456", "2222", "30123456", "3333"],
        ["no sé", "no sé", "no sé", "no sé"],
        ["30123456", "no sé", "no sé", "no sé"],
        [None, None, None, "hola"],
        [None, "30123456", None, "1234", None, "cuánto debo"],
        ["30123456", "1234", "blablabla", "trululu", "zzzz", "hola"],
        ["30123456", "1234", "chau", "hola", "cuánto debo"],
        ["1 2 3 4 5 6 7 8 9", "treinta"],
    ]
    return convs


def numeros():
    """Frases con números (válidas, a medias y absurdas) y los largos que se piden."""
    azar = random.Random(11)
    casos = [
        ("treinta y cinco millones, quinientos diez y siete, trescientos sesenta y seis", (7, 8)),
        ("treinta y cinco millones", (7, 8)), ("treinta y cinco", (7, 8)), ("mil", (4,)),
        ("mil gracias", (4,)), ("35 millones 517 mil 366", (7, 8)), ("1 2 3 4 5 6 7 8 9", (7, 8)),
        ("eh este treinta y cinco millones eh quinientos", (7, 8)), ("cero cero cero cero", (4,)),
        ("y", (4,)), ("uno y dos y tres y cuatro", (4,)), ("diez y once", (4,)), ("veinte y cinco ochenta", (4,)),
        ("cien", (4,)), ("cien mil", (4, 6)), ("dos millones mil", (7,)), ("un millón", (7,)),
        ("ciento ciento", (6,)), ("tres cuatro cinco seis siete ocho nueve diez", (8, 9, 10)),
        ("constructor prototype hasOwnProperty", (4,)),
    ]
    for _ in range(300):
        n = azar.randint(1_000_000, 99_999_999)
        casos.append((numero_a_letras(n), (7, 8)))
        casos.append((f"mi documento es {n:,}".replace(",", "."), (7, 8)))
        m = azar.randint(1000, 9999)
        casos.append((numero_a_letras(m), (4,)))
        casos.append((f"{m // 100} {m % 100}", (4,)))
    return casos


def normalizar_saludo(texto):
    for s in ("Buen día", "Buenas tardes", "Buenas noches"):
        if texto.startswith(s):
            return "SALUDO" + texto[len(s):]
    return texto


def correr_python(convs):
    clientes = cargar_clientes(RAIZ / "python" / "clientes.json", hoy=HOY)
    salida = []
    for conv in convs:
        bot = BotLlamadas(clientes, hoy=HOY)
        r = bot.saludo()
        pasos = [[normalizar_saludo(r.texto), r.fin, r.transferir]]
        for frase in conv:
            r = bot.no_se_escucho() if frase is None else bot.responder(frase)
            pasos.append([normalizar_saludo(r.texto), r.fin, r.transferir])
        salida.append(pasos)
    return salida


def correr_js(convs, casos_numeros):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump({"conversaciones": convs, "numeros": casos_numeros}, f, ensure_ascii=False)
        ruta = f.name
    out = subprocess.run(["node", str(RAIZ / "tests" / "paridad.js"), ruta],
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    salida = json.loads(out)
    for pasos in salida["conversaciones"]:
        for paso in pasos:
            paso[0] = normalizar_saludo(paso[0])
    return salida


def main():
    convs = conversaciones()
    casos_numeros = numeros()
    py = correr_python(convs)
    resultado_js = correr_js(convs, casos_numeros)
    js = resultado_js["conversaciones"]
    distintas = 0
    for (frase, largos), esperado in zip(casos_numeros, resultado_js["numeros"]):
        obtenido = extraer_numero(frase, tuple(largos))
        if obtenido != esperado:
            distintas += 1
            if distintas <= 5:
                print(f"DIFERENCIA al leer {frase!r} {largos}: python={obtenido!r} js={esperado!r}")
    for conv, a, b in zip(convs, py, js):
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                distintas += 1
                if distintas <= 5:
                    print(f"DIFERENCIA en {conv!r}, paso {i}:\n  python: {x}\n  js:     {y}")
                break
    total = sum(len(c) + 1 for c in convs)
    print(f"{len(convs)} conversaciones ({total} respuestas) y {len(casos_numeros)} dictados de números "
          f"comparados, {distintas} con diferencias.")
    return 1 if distintas else 0


if __name__ == "__main__":
    sys.exit(main())
