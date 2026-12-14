"""
cerebro.py — Lógica de conversación del bot de atención telefónica.

Este módulo NO sabe nada de micrófonos ni de voz: recibe texto y devuelve texto.
Eso permite probarlo con tests y conectarlo luego a cualquier "boca y oídos"
(micrófono local, Twilio, Asterisk/SIP, WhatsApp de voz, etc.).

Flujo de una llamada:
    saludo -> pide DNI -> pide clave de 4 dígitos -> atiende consultas -> despedida

Seguridad básica de la demo:
  * No se da ningún dato de deuda sin identificar al cliente (DNI + clave).
  * Si falla la clave, no se revela si el DNI existe o no.
  * Tras 3 fallos de identificación se transfiere a un operador.
"""
from __future__ import annotations

import hmac
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum, auto
from pathlib import Path

NOMBRE_BANCO = "Banco Andino"
NOMBRE_BOT = "Sofía"
MAX_INTENTOS_IDENTIFICACION = 3
MAX_MALENTENDIDOS = 3
MAX_SILENCIOS = 3

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


# --------------------------------------------------------------------------
# Datos
# --------------------------------------------------------------------------
@dataclass
class Producto:
    nombre: str
    tipo: str                      # "prestamo" | "tarjeta"
    monto_proximo: float           # cuota o pago mínimo que toca pagar
    vencimiento: date              # vencimiento de ese pago
    saldo_total: float             # deuda total pendiente del producto
    cuota_actual: int | None = None
    cuotas_total: int | None = None
    alias: tuple[str, ...] = ()

    def palabras_clave(self) -> tuple[str, ...]:
        base = {"tarjeta": ("tarjeta",), "prestamo": ("prestamo",)}.get(self.tipo, ())
        return base + tuple(normalizar(a) for a in self.alias)


@dataclass
class Cliente:
    dni: str
    pin: str
    nombre: str
    productos: list[Producto]


def _vencimiento(p: dict, hoy: date) -> date:
    """Fecha fija ("vencimiento") o relativa a hoy ("vence_en_dias", puede ser negativa)."""
    if "vencimiento" in p:
        return date.fromisoformat(p["vencimiento"])
    return hoy + timedelta(days=int(p["vence_en_dias"]))


def cargar_clientes(ruta: Path | str, hoy: date | None = None) -> dict[str, Cliente]:
    hoy = hoy or date.today()
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    clientes: dict[str, Cliente] = {}
    for c in datos["clientes"]:
        productos = [
            Producto(
                nombre=p["nombre"],
                tipo=p["tipo"],
                monto_proximo=float(p["monto_proximo"]),
                vencimiento=_vencimiento(p, hoy),
                saldo_total=float(p["saldo_total"]),
                cuota_actual=p.get("cuota_actual"),
                cuotas_total=p.get("cuotas_total"),
                alias=tuple(p.get("alias", [])),
            )
            for p in c.get("productos", [])
        ]
        clientes[str(c["dni"])] = Cliente(str(c["dni"]), str(c["pin"]), c["nombre"], productos)
    return clientes


# --------------------------------------------------------------------------
# Utilidades de texto: normalización, números y fechas "para decir en voz alta"
# --------------------------------------------------------------------------
def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes ni puntuación, espacios simples."""
    t = unicodedata.normalize("NFD", texto.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


_DIGITOS_PALABRA = {"cero": "0", "uno": "1", "una": "1", "un": "1", "dos": "2",
                    "tres": "3", "cuatro": "4", "cinco": "5", "seis": "6",
                    "siete": "7", "ocho": "8", "nueve": "9"}


def extraer_numero(texto: str, largos: tuple[int, ...]) -> str | None:
    """
    Busca una secuencia de dígitos dicha de corrido: "30123456", "30.123.456",
    "30 123 456" o "tres cero uno dos tres cuatro cinco seis".
    Devuelve la primera secuencia cuyo largo esté en `largos`.
    """
    corrida: list[str] = []
    for token in normalizar(texto).split() + [""]:   # "" fuerza el cierre final
        if token.isdigit():
            corrida.append(token)
        elif token in _DIGITOS_PALABRA:
            corrida.append(_DIGITOS_PALABRA[token])
        else:
            s = "".join(corrida)
            if len(s) in largos:
                return s
            corrida = []
    return None


_UNIDADES = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho",
             "nueve", "diez", "once", "doce", "trece", "catorce", "quince", "dieciséis",
             "diecisiete", "dieciocho", "diecinueve", "veinte", "veintiuno", "veintidós",
             "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete",
             "veintiocho", "veintinueve"]
_DECENAS = {3: "treinta", 4: "cuarenta", 5: "cincuenta", 6: "sesenta",
            7: "setenta", 8: "ochenta", 9: "noventa"}
_CENTENAS = {1: "ciento", 2: "doscientos", 3: "trescientos", 4: "cuatrocientos",
             5: "quinientos", 6: "seiscientos", 7: "setecientos", 8: "ochocientos",
             9: "novecientos"}


def _menos_de_mil(n: int) -> str:
    if n == 100:
        return "cien"
    partes = []
    c, r = divmod(n, 100)
    if c:
        partes.append(_CENTENAS[c])
    if r:
        if r < 30:
            partes.append(_UNIDADES[r])
        else:
            d, u = divmod(r, 10)
            partes.append(_DECENAS[d] + (f" y {_UNIDADES[u]}" if u else ""))
    return " ".join(partes)


def _apocopar(s: str) -> str:
    """'uno' -> 'un', 'veintiuno' -> 'veintiún' (para 'un mil', 'veintiún pesos')."""
    if s.endswith("veintiuno"):
        return s[:-9] + "veintiún"
    if s.endswith("uno"):
        return s[:-3] + "un"
    return s


def numero_a_letras(n: int) -> str:
    """Entero 0 .. 999.999.999 en letras (sin apocopar el final)."""
    if n == 0:
        return "cero"
    partes = []
    millones, resto = divmod(n, 1_000_000)
    miles, unidades = divmod(resto, 1000)
    if millones:
        partes.append("un millón" if millones == 1 else f"{_apocopar(_menos_de_mil(millones))} millones")
    if miles:
        partes.append("mil" if miles == 1 else f"{_apocopar(_menos_de_mil(miles))} mil")
    if unidades:
        partes.append(_menos_de_mil(unidades))
    return " ".join(partes)


def monto_a_voz(monto: float) -> str:
    """85400.5 -> 'ochenta y cinco mil cuatrocientos pesos con cincuenta centavos'."""
    pesos, centavos = divmod(round(monto * 100), 100)
    if pesos == 0 and centavos:
        return f"{_apocopar(numero_a_letras(centavos))} {'centavo' if centavos == 1 else 'centavos'}"
    letras = _apocopar(numero_a_letras(pesos))
    if pesos and pesos % 1_000_000 == 0:
        letras += " de pesos"
    else:
        letras += " peso" if pesos == 1 else " pesos"
    if centavos:
        letras += f" con {_apocopar(numero_a_letras(centavos))} {'centavo' if centavos == 1 else 'centavos'}"
    return letras


def fecha_a_voz(d: date, hoy: date) -> str:
    texto = f"el {d.day} de {MESES[d.month - 1]}"
    if d.year != hoy.year:
        texto += f" de {d.year}"
    return texto


def _dias(n: int) -> str:
    return f"{n} día" if n == 1 else f"{n} días"


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


# --------------------------------------------------------------------------
# Intenciones (qué quiere el cliente). Orden = prioridad. Texto ya normalizado.
# --------------------------------------------------------------------------
INTENCIONES: list[tuple[str, str]] = [
    ("salir", r"\b(chau|chao|adios|hasta luego|hasta pronto|colgar|salir|finalizar|nada mas|eso es todo|es todo|eso seria todo|seria todo|no necesito nada|no gracias|ya esta|listo gracias)\b"),
    ("operador", r"\b(operador|operadora|persona|humano|humana|agente|asesor|asesora|representante|hablar con alguien)\b"),
    ("repetir", r"\b(repeti|repite|repetir|repetime|otra vez|de nuevo|no entendi|no escuche)\b"),
    ("ayuda", r"\b(ayuda|opciones|que puedo|que podes|que sabes|que haces|para que servis)\b"),
    ("horario", r"\b(horario|horarios|sucursal|sucursales|atienden|abren|cierran|atencion)\b"),
    ("pago_medios", r"\b(como|donde|forma|formas|medio|medios)\b.*\b(pagar|pago|abonar|abono|cancelar)\b|\b(medios? de pago|formas? de pago|debito automatico)\b"),
    ("mora", r"\b(atrasad[oa]s?|vencid[oa]s?|mora|retraso|atraso|me atrase|me pase)\b"),
    ("detalle", r"\b(detalle|detalles|resumen|que productos|todos mis|todo lo que|que tengo)\b"),
    ("cuota", r"\b(vence|vencen|vencimiento|vencimientos|cuando|fecha|cuota|cuotas|proximo|proxima|tengo que pagar|debo pagar|cuanto pago|cuanto abono|a pagar)\b"),
    ("deuda_total", r"\b(deuda|deudas|debo(?! pagar)|adeudo|saldo|total|me falta|me queda|cuanto es)\b"),
    ("gracias", r"\b(gracias|genial|perfecto|dale|ok|bueno)\b"),
]


def detectar_intenciones(texto_normalizado: str) -> list[str]:
    """Todas las intenciones que aparecen en la frase, en orden de prioridad."""
    return [nombre for nombre, patron in INTENCIONES if re.search(patron, texto_normalizado)]


def detectar_intencion(texto_normalizado: str) -> str | None:
    intenciones = detectar_intenciones(texto_normalizado)
    return intenciones[0] if intenciones else None


HORARIO_TXT = ("Nuestras sucursales atienden de lunes a viernes, de 10 a 15 horas. "
               "La atención telefónica funciona todos los días, de 8 a 20 horas.")
PAGO_TXT = ("Podés pagar desde la aplicación o el home banking del banco, en los cajeros "
            "automáticos o en cualquier sucursal. También podés adherirte al débito automático "
            "desde tu cuenta.")


# --------------------------------------------------------------------------
# El bot
# --------------------------------------------------------------------------
class Estado(Enum):
    ESPERANDO_DNI = auto()
    ESPERANDO_PIN = auto()
    AUTENTICADO = auto()
    FINALIZADO = auto()


@dataclass
class Respuesta:
    texto: str
    fin: bool = False          # la llamada terminó
    transferir: bool = False   # derivar a un operador humano


class BotLlamadas:
    def __init__(self, clientes: dict[str, Cliente], hoy: date | None = None):
        self.clientes = clientes
        self._hoy = hoy
        self.estado = Estado.ESPERANDO_DNI
        self.cliente: Cliente | None = None
        self._dni_pendiente: str | None = None
        self._intentos_id = 0
        self._malentendidos = 0
        self._silencios = 0
        self._ultima = ""

    @property
    def hoy(self) -> date:
        return self._hoy or date.today()

    # ---- API pública -----------------------------------------------------
    def saludo(self) -> Respuesta:
        h = datetime.now().hour
        saludo = "Buen día" if h < 12 else "Buenas tardes" if h < 20 else "Buenas noches"
        return self._decir(
            f"{saludo}, te comunicaste con {NOMBRE_BANCO}. Soy {NOMBRE_BOT}, tu asistente virtual. "
            "Para ayudarte, primero necesito identificarte. "
            "Decime tu número de documento, dígito por dígito.")

    def no_se_escucho(self) -> Respuesta:
        """Llamar cuando el cliente no dijo nada o no se entendió el audio."""
        self._silencios += 1
        if self._silencios >= MAX_SILENCIOS:
            self.estado = Estado.FINALIZADO
            return Respuesta("No logro escucharte, así que voy a finalizar la llamada. "
                             "Podés volver a llamarnos cuando quieras. ¡Hasta luego!", fin=True)
        return self._decir(f"No te escuché. {self._pregunta_pendiente()}")

    def responder(self, texto: str) -> Respuesta:
        if self.estado is Estado.FINALIZADO:
            return Respuesta("La llamada ya finalizó.", fin=True)
        t = normalizar(texto or "")
        if not t:
            return self.no_se_escucho()
        self._silencios = 0

        intenciones = detectar_intenciones(t)
        intencion = intenciones[0] if intenciones else None
        if intencion == "salir":
            return self._despedida()
        if intencion == "operador":
            return self._transferir()
        if intencion == "repetir":
            return Respuesta(self._ultima or "Todavía no dije nada para repetir.")
        if intencion in ("horario", "pago_medios"):      # info pública, sin identificar
            base = HORARIO_TXT if intencion == "horario" else PAGO_TXT
            return self._decir(f"{base} {self._pregunta_pendiente()}")

        if self.estado is Estado.ESPERANDO_DNI:
            return self._paso_dni(t)
        if self.estado is Estado.ESPERANDO_PIN:
            return self._paso_pin(t)
        return self._atender(t, intenciones)

    # ---- Identificación --------------------------------------------------
    def _paso_dni(self, t: str) -> Respuesta:
        dni = extraer_numero(t, (7, 8))
        if dni is None:
            return self._fallo_identificacion(
                "No llegué a entender el número. Decime tu documento, dígito por dígito.")
        self._dni_pendiente = dni
        self.estado = Estado.ESPERANDO_PIN
        return self._decir("Gracias. Ahora decime tu clave de cuatro dígitos.")

    def _paso_pin(self, t: str) -> Respuesta:
        pin = extraer_numero(t, (4,))
        if pin is None:
            return self._fallo_identificacion(
                "No llegué a entender la clave. Decime los cuatro dígitos, uno por uno.",
                volver_a_dni=False)
        cliente = self.clientes.get(self._dni_pendiente or "")
        if cliente and hmac.compare_digest(cliente.pin, pin):
            self.cliente = cliente
            self.estado = Estado.AUTENTICADO
            self._intentos_id = 0
            return self._decir(
                f"Perfecto, {cliente.nombre.split()[0]}. ¿En qué te puedo ayudar? Podés consultarme "
                "cuánto debés en total, cuándo vence tu próxima cuota, o el detalle de tus productos.")
        # No se revela si falló el DNI o la clave.
        return self._fallo_identificacion(
            "No pude validar tus datos. Probemos de nuevo. Decime tu número de documento, dígito por dígito.")

    def _fallo_identificacion(self, mensaje: str, volver_a_dni: bool = True) -> Respuesta:
        self._intentos_id += 1
        if self._intentos_id >= MAX_INTENTOS_IDENTIFICACION:
            return self._transferir("Por seguridad no puedo continuar con la identificación. "
                                    "Te comunico con un operador. Aguardá en línea, por favor.")
        if volver_a_dni:
            self.estado = Estado.ESPERANDO_DNI
            self._dni_pendiente = None
        return self._decir(mensaje)

    # ---- Consultas -------------------------------------------------------
    def _atender(self, t: str, intenciones: list[str]) -> Respuesta:
        intencion = intenciones[0] if intenciones else None
        if intencion is None:
            return self._no_entendido()
        self._malentendidos = 0

        if intencion == "gracias":
            return self._decir("¡De nada! ¿Necesitás algo más?")
        if intencion == "ayuda":
            return self._decir(
                "Puedo decirte cuánto debés en total, cuándo vence tu próxima cuota y de cuánto es, "
                "si tenés algo vencido, y el detalle de cada producto. También podés preguntar por un "
                "producto en particular, por ejemplo tu tarjeta o tu préstamo. ¿Qué querés saber?")

        assert self.cliente is not None
        if not self.cliente.productos:
            return self._decir("Buenas noticias: no registro deudas ni vencimientos a tu nombre. "
                               "¿Puedo ayudarte con algo más?")

        productos, filtrado = self._filtrar(self.cliente.productos, t)
        pedidos = [i for i in intenciones if i in ("mora", "detalle", "cuota", "deuda_total")]
        if {"cuota", "deuda_total"} <= set(pedidos) and pedidos[0] in ("cuota", "deuda_total"):
            pedidos = ["deuda_total", "cuota"]      # pregunta doble: "cuánto debo y cuándo vence"
        else:
            pedidos = pedidos[:1]

        partes: list[str] = []
        cierre = "¿Algo más?"
        for pedido in pedidos:
            if pedido == "mora":
                texto, hay_vencidos = self._texto_mora(productos)
                partes.append(texto)
                if hay_vencidos:
                    cierre = "¿Querés saber cómo pagar?"
            elif pedido == "cuota":
                partes.append(self._texto_cuota(productos))
            elif pedido == "deuda_total":
                partes.append(self._texto_deuda(productos, filtrado))
            else:
                partes.append(self._texto_detalle(productos))
        return self._decir(" ".join(partes) + " " + cierre)

    @staticmethod
    def _filtrar(productos: list[Producto], t: str) -> tuple[list[Producto], bool]:
        """Si el cliente nombra un producto ('la tarjeta', 'el hipotecario'), se limita a ese."""
        elegidos = [p for p in productos
                    if any(re.search(rf"\b{re.escape(k)}", t) for k in p.palabras_clave())]
        return (elegidos, True) if elegidos else (productos, False)

    def _vencimiento_en_voz(self, p: Producto) -> str:
        d = (p.vencimiento - self.hoy).days
        fecha = fecha_a_voz(p.vencimiento, self.hoy)
        if d > 1:
            return f"vence {fecha}, dentro de {_dias(d)}"
        if d == 1:
            return "vence mañana"
        if d == 0:
            return "vence hoy"
        if d == -1:
            return f"venció ayer, {fecha}, y figura vencida"
        return f"venció {fecha}, hace {_dias(-d)}, y figura vencida"

    def _frase_pago(self, p: Producto) -> str:
        monto = monto_a_voz(p.monto_proximo)
        if p.tipo == "tarjeta" or not p.cuota_actual:
            sujeto = f"El pago mínimo de tu {p.nombre} es de {monto}"
        else:
            sujeto = f"La cuota {p.cuota_actual} de {p.cuotas_total} de tu {p.nombre} es de {monto}"
        return f"{sujeto} y {self._vencimiento_en_voz(p)}"

    def _texto_cuota(self, productos: list[Producto]) -> str:
        ordenados = sorted(productos, key=lambda p: p.vencimiento)
        if len(ordenados) == 1:
            return f"{self._frase_pago(ordenados[0])}."
        frases = ". ".join(self._frase_pago(p) for p in ordenados)
        return f"Tenés {len(ordenados)} pagos próximos. {frases}."

    def _texto_deuda(self, productos: list[Producto], filtrado: bool) -> str:
        if len(productos) == 1:
            p = productos[0]
            return f"Tu saldo pendiente en tu {p.nombre} es de {monto_a_voz(p.saldo_total)}."
        total = round(sum(p.saldo_total for p in productos), 2)
        partes = "; ".join(f"{p.nombre}, {monto_a_voz(p.saldo_total)}" for p in productos)
        alcance = "en esos productos" if filtrado else "con el banco"
        return f"Tu deuda total {alcance} es de {monto_a_voz(total)}. Se compone de: {partes}."

    def _texto_detalle(self, productos: list[Producto]) -> str:
        bloques = []
        for p in sorted(productos, key=lambda p: p.vencimiento):
            bloques.append(f"Tu {p.nombre}: saldo pendiente de {monto_a_voz(p.saldo_total)}. "
                           f"{self._frase_pago(p)}.")
        return f"Tenés {len(productos)} producto{'s' if len(productos) != 1 else ''}. " + " ".join(bloques)

    def _texto_mora(self, productos: list[Producto]) -> tuple[str, bool]:
        """Devuelve (texto, hay_pagos_vencidos)."""
        vencidos = [p for p in productos if p.vencimiento < self.hoy]
        if not vencidos:
            return "Estás al día: no tenés pagos vencidos.", False
        partes = []
        for p in vencidos:
            dias = (self.hoy - p.vencimiento).days
            partes.append(f"tu {p.nombre} tiene un pago vencido de {monto_a_voz(p.monto_proximo)}, hace {_dias(dias)}")
        return (_cap("; ".join(partes)) + ". Te recomiendo regularizarlo cuanto antes, "
                "porque pueden aplicarse intereses por mora."), True

    # ---- Utilidades de conversación -------------------------------------
    def _no_entendido(self) -> Respuesta:
        self._malentendidos += 1
        if self._malentendidos == 1:
            return self._decir("Disculpá, no te entendí. Podés preguntarme cuánto debés, cuándo vence "
                               "tu próxima cuota, o pedirme el detalle de tus productos.")
        if self._malentendidos < MAX_MALENTENDIDOS:
            return self._decir("Perdón, sigo sin entenderte. Si preferís hablar con una persona, decime operador.")
        return self._transferir("No logro entenderte, así que te comunico con un operador. Aguardá en línea, por favor.")

    def _pregunta_pendiente(self) -> str:
        return {Estado.ESPERANDO_DNI: "Decime tu número de documento.",
                Estado.ESPERANDO_PIN: "Decime tu clave de cuatro dígitos."}.get(
            self.estado, "¿En qué te puedo ayudar?")

    def _transferir(self, mensaje: str | None = None) -> Respuesta:
        self.estado = Estado.FINALIZADO
        return Respuesta(mensaje or "Entendido, te comunico con un operador. Por favor, aguardá en línea.",
                         fin=True, transferir=True)

    def _despedida(self) -> Respuesta:
        self.estado = Estado.FINALIZADO
        return Respuesta(f"Gracias por comunicarte con {NOMBRE_BANCO}. ¡Que tengas un excelente día!", fin=True)

    def _decir(self, texto: str) -> Respuesta:
        self._ultima = texto
        return Respuesta(texto)
