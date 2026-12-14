#!/usr/bin/env python3
"""
bot.py — Bot de atención telefónica (demo) con micrófono y voz.

Uso:
    python bot.py                    # micrófono + voz (modo "llamada")
    python bot.py --texto            # teclado + pantalla (sin audio, para probar)
    python bot.py --sin-voz          # micrófono, pero respuestas solo por pantalla
    python bot.py --probar-voz       # prueba que la voz suene varias veces seguidas
    python bot.py --listar-microfonos
    python bot.py --una-llamada      # atiende una llamada y termina

Clientes de prueba (datos ficticios, ver clientes.json):
    DNI 30123456 / clave 1234   (préstamo personal + tarjeta Visa)
    DNI 27456789 / clave 4321   (hipotecario al día + prendario vencido)
    DNI 35987654 / clave 2580   (sin deudas)
"""
from __future__ import annotations

import argparse
import getpass
import sys
import time
from datetime import date, datetime
from pathlib import Path

from cerebro import NOMBRE_BOT, BotLlamadas, Estado, cargar_clientes

AQUI = Path(__file__).resolve().parent


class ErrorAudio(Exception):
    """Problema con el micrófono o la voz (librería faltante, dispositivo, etc.)."""


# --------------------------------------------------------------------------
# Registro de llamadas (sin guardar DNI ni clave)
# --------------------------------------------------------------------------
class Registro:
    def __init__(self, ruta: Path):
        self.ruta = ruta

    def anotar(self, quien: str, texto: str) -> None:
        with open(self.ruta, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {quien}: {texto}\n")


# --------------------------------------------------------------------------
# Salida: lo que "dice" el bot
# --------------------------------------------------------------------------
class SalidaTexto:
    nombre_voz = "(sin voz)"

    def decir(self, texto: str) -> None:
        print(f"\n{NOMBRE_BOT}> {texto}", flush=True)


class SalidaVoz(SalidaTexto):
    """
    Voz del bot.

    * Windows: usa SAPI directamente (la voz de Windows), que permite hablar muchas
      veces seguidas sin problemas.
    * Otros sistemas (o si SAPI falla): usa pyttsx3 creando un motor NUEVO en cada
      frase. Reutilizar el mismo motor hace que, en muchos equipos, solo suene la
      primera frase y las siguientes se "hablen" en silencio.
    """

    CLAVES_ESPANOL = ("spanish", "español", "espanol", "es-", "es_", "\x05es")

    def __init__(self, velocidad: int = 175):
        self.velocidad = velocidad
        self._sapi = None
        self._pyttsx3 = None
        self._voz_id = None
        self.nombre_voz = "voz por defecto del sistema"
        if sys.platform == "win32":
            try:
                self._iniciar_sapi()
                return
            except Exception as e:  # noqa: BLE001 - depende de pywin32 / Windows
                print(f"[aviso] No pude usar la voz de Windows directamente ({e}); pruebo con pyttsx3.")
                self._sapi = None
        self._iniciar_pyttsx3()

    def _iniciar_sapi(self) -> None:
        import win32com.client  # viene con pywin32, que instala pyttsx3 en Windows

        sapi = win32com.client.Dispatch("SAPI.SpVoice")
        voces = sapi.GetVoices()
        elegida = False
        for i in range(voces.Count):
            descripcion = voces.Item(i).GetDescription()
            if any(k in descripcion.lower() for k in ("spanish", "español", "espanol")):
                sapi.Voice = voces.Item(i)
                self.nombre_voz = descripcion
                elegida = True
                break
        if not elegida:
            print("[aviso] No encontré una voz en español instalada; se usará la voz por defecto.")
        self._sapi = sapi

    def _iniciar_pyttsx3(self) -> None:
        try:
            import pyttsx3
        except ImportError as e:
            raise ErrorAudio("Falta la librería pyttsx3 (pip install pyttsx3).") from e
        self._pyttsx3 = pyttsx3
        try:
            motor = pyttsx3.init()
        except Exception as e:  # noqa: BLE001
            raise ErrorAudio(f"No se pudo iniciar la síntesis de voz: {e}") from e
        elegida = False
        for voz in motor.getProperty("voices"):
            idiomas = [i.decode(errors="ignore") if isinstance(i, bytes) else str(i)
                       for i in (getattr(voz, "languages", None) or [])]
            ficha = " ".join([str(voz.id), str(voz.name), *idiomas]).lower()
            if any(k in ficha for k in self.CLAVES_ESPANOL):
                self._voz_id = voz.id
                self.nombre_voz = str(voz.name)
                elegida = True
                break
        if not elegida:
            print("[aviso] No encontré una voz en español instalada; se usará la voz por defecto.")
        del motor

    def decir(self, texto: str) -> None:
        super().decir(texto)
        inicio = time.monotonic()
        try:
            if self._sapi is not None:
                self._sapi.Speak(texto)                    # bloquea hasta terminar de hablar
            else:
                motor = self._pyttsx3.init()               # motor nuevo en cada frase
                motor.setProperty("rate", self.velocidad)
                if self._voz_id:
                    motor.setProperty("voice", self._voz_id)
                motor.say(texto)
                motor.runAndWait()
                try:
                    motor.stop()
                except Exception:  # noqa: BLE001
                    pass
                del motor
        except Exception as e:  # noqa: BLE001
            print(f"[aviso] Falló la voz: {e}")
            return
        if len(texto) > 60 and time.monotonic() - inicio < 0.8:
            print("[aviso] La voz terminó demasiado rápido: puede que esta frase no haya sonado.")


# --------------------------------------------------------------------------
# Entrada: lo que "dice" el cliente
# --------------------------------------------------------------------------
class EntradaTeclado:
    def escuchar(self, estado: Estado) -> str | None:
        try:
            if estado is Estado.ESPERANDO_PIN and sys.stdin.isatty():
                return getpass.getpass("Cliente (clave oculta)> ")
            return input("\nCliente> ")
        except EOFError:
            return None


class EntradaMicrofono:
    def __init__(self, indice: int | None = None, idioma: str = "es-AR"):
        try:
            import speech_recognition as sr
        except ImportError as e:
            raise ErrorAudio("Falta la librería SpeechRecognition (pip install SpeechRecognition).") from e
        self.sr = sr
        self.idioma = idioma
        self.reconocedor = sr.Recognizer()
        self.reconocedor.pause_threshold = 0.9          # silencio que marca "terminó de hablar"
        self.reconocedor.dynamic_energy_threshold = True
        try:
            self.mic = sr.Microphone(device_index=indice)
            with self.mic as fuente:
                print("Calibrando ruido ambiente (1 segundo, hacé silencio)...")
                self.reconocedor.adjust_for_ambient_noise(fuente, duration=1.0)
        except Exception as e:  # noqa: BLE001 - PyAudio / dispositivo
            raise ErrorAudio(
                f"No pude abrir el micrófono: {e}\n"
                "Revisá que PyAudio esté instalado y que el micrófono esté conectado y con permisos.\n"
                "Con --listar-microfonos ves los disponibles y con --microfono N elegís uno.") from e
        self._teclado = EntradaTeclado()

    def escuchar(self, estado: Estado) -> str | None:
        sr = self.sr
        print("\n[escuchando...]", flush=True)
        try:
            with self.mic as fuente:
                audio = self.reconocedor.listen(fuente, timeout=7, phrase_time_limit=12)
        except sr.WaitTimeoutError:
            return ""                                   # silencio
        try:
            texto = self.reconocedor.recognize_google(audio, language=self.idioma)
        except sr.UnknownValueError:
            return ""                                   # se oyó algo, pero no se entendió
        except sr.RequestError as e:
            print(f"[aviso] No pude contactar el servicio de reconocimiento de voz ({e}). "
                  "Escribí tu respuesta por teclado.")
            return self._teclado.escuchar(estado)
        print(f"Cliente> {texto}")
        return texto


# --------------------------------------------------------------------------
# Una llamada completa
# --------------------------------------------------------------------------
def atender_llamada(bot: BotLlamadas, salida: SalidaTexto, entrada, registro: Registro) -> None:
    registro.anotar("---", "NUEVA LLAMADA")
    r = bot.saludo()
    salida.decir(r.texto)
    registro.anotar("BOT", r.texto)

    while not r.fin:
        estado = bot.estado
        texto = entrada.escuchar(estado)
        if texto is None:                                # Ctrl+D / fin de entrada
            registro.anotar("---", "El cliente cortó")
            print("\n[el cliente cortó la llamada]")
            return
        sensible = estado in (Estado.ESPERANDO_DNI, Estado.ESPERANDO_PIN)
        registro.anotar("CLIENTE", "[datos de identificación]" if sensible else texto)
        r = bot.responder(texto) if texto.strip() else bot.no_se_escucho()
        salida.decir(r.texto)
        registro.anotar("BOT", r.texto)

    if r.transferir:
        print("\n[simulación: la llamada se transfiere a un operador humano]")
    print("\n[llamada finalizada]")


def esperar_llamada() -> bool:
    try:
        input("\n--- Línea libre. Presioná Enter para simular una llamada entrante (Ctrl+C para salir) ---")
        return True
    except EOFError:
        return False


def probar_voz(salida: SalidaTexto) -> None:
    """Dice tres frases seguidas para comprobar que la voz suena todas las veces."""
    frases = [
        "Hola, soy Sofía, tu asistente virtual. Esta es la primera frase de prueba.",
        "Esta es la segunda frase. Si me escuchás, la voz funciona varias veces seguidas.",
        "Y esta es la tercera. Tu cuota es de ochenta y cinco mil cuatrocientos pesos.",
    ]
    print(f"Voz utilizada: {salida.nombre_voz}")
    for frase in frases:
        inicio = time.monotonic()
        salida.decir(frase)
        print(f"   (tardó {time.monotonic() - inicio:.1f} segundos en decirla)")
    print("\nSi escuchaste las TRES frases, la voz está bien. Cada una debería tardar varios segundos.")


def main() -> int:
    p = argparse.ArgumentParser(description="Bot de atención telefónica con voz (demo).")
    p.add_argument("--texto", action="store_true", help="usar teclado y pantalla, sin audio")
    p.add_argument("--sin-voz", action="store_true", help="escuchar por micrófono pero responder solo por pantalla")
    p.add_argument("--probar-voz", action="store_true", help="probar solo la voz del bot y salir")
    p.add_argument("--microfono", type=int, default=None, help="índice del micrófono (ver --listar-microfonos)")
    p.add_argument("--listar-microfonos", action="store_true")
    p.add_argument("--idioma", default="es-AR", help="idioma del reconocimiento (por defecto es-AR)")
    p.add_argument("--clientes", default=str(AQUI / "clientes.json"), help="archivo JSON con clientes")
    p.add_argument("--hoy", help="fecha a usar como 'hoy' (AAAA-MM-DD), útil para demos reproducibles")
    p.add_argument("--una-llamada", action="store_true", help="atender una sola llamada y salir")
    args = p.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if args.listar_microfonos:
        try:
            import speech_recognition as sr
            for i, nombre in enumerate(sr.Microphone.list_microphone_names()):
                print(f"{i}: {nombre}")
        except Exception as e:  # noqa: BLE001
            print(f"No pude listar micrófonos: {e}")
            return 1
        return 0

    if args.probar_voz:
        try:
            probar_voz(SalidaVoz())
        except ErrorAudio as e:
            print(f"\nError de audio: {e}")
            return 1
        return 0

    hoy = date.fromisoformat(args.hoy) if args.hoy else None
    clientes = cargar_clientes(args.clientes, hoy)
    registro = Registro(AQUI / "llamadas.log")

    try:
        entrada = EntradaTeclado() if args.texto else EntradaMicrofono(args.microfono, args.idioma)
        salida = SalidaTexto() if (args.texto or args.sin_voz) else SalidaVoz()
    except ErrorAudio as e:
        print(f"\nError de audio: {e}\n\nPodés probar la lógica sin audio con:  python bot.py --texto")
        return 1
    if isinstance(salida, SalidaVoz):
        print(f"[voz] {salida.nombre_voz}")

    try:
        while True:
            if not args.una_llamada and not esperar_llamada():
                break
            atender_llamada(BotLlamadas(clientes, hoy), salida, entrada, registro)
            if args.una_llamada:
                break
    except KeyboardInterrupt:
        print("\n[bot detenido]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
