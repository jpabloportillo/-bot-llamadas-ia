"""
Prueba de punta a punta en un navegador real (Chromium + Playwright) con micrófono y voz SIMULADOS.

Qué comprueba: que la pantalla recorre una llamada completa en modo voz (el "micrófono" falso
entrega frases en orden y la "voz" falsa avisa cuándo terminó de hablar), y otra en modo texto,
y que la clave nunca aparece en pantalla.
No puede comprobar el audio real: eso se prueba a mano en Chrome o Edge.

Uso:  pip install playwright && python tests/e2e_navegador.py [carpeta_para_capturas]
"""
import functools
import http.server
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parent.parent
CAPTURAS = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "tests" / "capturas"

# Voz falsa: dispara onstart/onend enseguida y deja registro de lo que "dijo".
# Micrófono falso: cada start() toma el próximo elemento de window.__frases:
#   "texto"                       -> una frase que llega enseguida
#   null                          -> silencio (el motor se cierra sin resultados)
#   {piezas: [[ms, "texto"], ..], terminaA: ms}  -> resultados que llegan con pausas; el motor se cierra
#                                  solo en `terminaA` (si no se indica, sigue hasta que la app llame stop())
# Si no quedan elementos, informa "no-speech". Con window.__exigeToque = true se comporta como Chrome
# de Android: start() falla con "not-allowed" si no vino de un toque reciente.
SIMULADORES = """
window.__dicho = [];
window.__frases = [];
window.__inicios = 0;
window.__ultimoToque = 0;
document.addEventListener('click', () => { window.__ultimoToque = Date.now(); }, true);
Object.defineProperty(window, 'speechSynthesis', {configurable: true, value: {
  getVoices: () => [{name: 'Voz de prueba', lang: 'es-AR'}],
  addEventListener: () => {}, cancel: () => {},
  speak: (u) => { window.__dicho.push(u.text); setTimeout(() => { u.onstart && u.onstart(); setTimeout(() => u.onend && u.onend(), 20); }, 10); },
}});
window.SpeechSynthesisUtterance = function (t) { this.text = t; };
window.SpeechRecognition = window.webkitSpeechRecognition = function () {
  const self = this;
  let vivo = false;
  let timers = [];
  const cerrar = () => {
    if (!vivo) return;
    vivo = false;
    timers.forEach(clearTimeout);
    self.onend && self.onend();
  };
  this.start = () => {
    if (window.__exigeToque && Date.now() - window.__ultimoToque > 150) {
      setTimeout(() => { self.onerror && self.onerror({error: 'not-allowed'}); self.onend && self.onend(); }, 10);
      return;
    }
    vivo = true;
    window.__inicios += 1;
    const item = window.__frases.shift();
    const hechos = [];
    const emitir = (texto) => {
      hechos.push(texto);
      self.onresult && self.onresult({resultIndex: hechos.length - 1,
        results: hechos.map((t) => Object.assign([{transcript: t}], {isFinal: true}))});
    };
    if (item === undefined) { timers.push(setTimeout(() => { self.onerror && self.onerror({error: 'no-speech'}); cerrar(); }, 40)); return; }
    if (item === null) { timers.push(setTimeout(cerrar, 40)); return; }
    const piezas = typeof item === 'string' ? [[40, item]] : item.piezas;
    piezas.forEach(([ms, t]) => timers.push(setTimeout(() => emitir(t), ms)));
    if (typeof item === 'string' && !self.continuous) timers.push(setTimeout(cerrar, 60));
    if (typeof item !== 'string' && item.terminaA !== undefined) timers.push(setTimeout(cerrar, item.terminaA));
  };
  this.stop = () => { setTimeout(cerrar, 10); };
  this.abort = () => { cerrar(); };
};
"""


def mensajes(page):
    return page.eval_on_selector_all("#transcripcion .msg", "els => els.map(e => [e.className, e.innerText.replace(/\\s+/g, ' ')])")


def esperar_fin(page, texto_estado):
    page.wait_for_function("t => document.getElementById('estado').textContent.includes(t)", arg=texto_estado, timeout=15000)


def main():
    CAPTURAS.mkdir(parents=True, exist_ok=True)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(RAIZ))
    handler.log_message = lambda *a, **k: None
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{servidor.server_address[1]}/index.html"

    fallos = []
    def verificar(condicion, descripcion):
        print(("ok   " if condicion else "FALLA"), descripcion)
        if not condicion:
            fallos.append(descripcion)

    with sync_playwright() as p:
        navegador = p.chromium.launch()
        ctx = navegador.new_context(viewport={"width": 1180, "height": 900})
        ctx.add_init_script(SIMULADORES)
        page = ctx.new_page()
        errores = []
        page.on("pageerror", lambda e: errores.append(str(e)))
        page.on("console", lambda m: errores.append(m.text) if m.type == "error" and "fonts" not in m.text.lower() and "ERR_" not in m.text else None)
        page.goto(url)
        page.wait_for_selector("#clientes .cliente-prueba")
        page.screenshot(path=str(CAPTURAS / "1_inicio.png"), full_page=True)

        # --- Llamada 1: modo voz, cliente con préstamo vencido
        verificar(page.is_checked("#modo-voz"), "arranca en modo voz cuando el navegador tiene reconocimiento de voz")
        page.evaluate("window.__frases = ['tres cero uno dos tres cuatro cinco seis', 'uno dos tres cuatro', null, 'cuánto debo en total y cuándo vence mi próxima cuota', 'eso sería todo']")
        page.click("#btn-llamar")
        esperar_fin(page, "Llamada finalizada")
        msgs = mensajes(page)
        textos = " | ".join(m[1] for m in msgs)
        verificar("••••" in textos and "1234" not in textos, "la clave dicha por voz se muestra enmascarada")
        verificar("Perfecto, María" in textos, "identifica a la cliente por voz")
        verificar("No te escuché" in textos, "un silencio produce «No te escuché»")
        verificar("deuda total con el banco" in textos and "pagos próximos" in textos, "responde la pregunta doble (deuda y vencimiento)")
        dicho = page.evaluate("window.__dicho")
        verificar(any("Banco Andino" in d for d in dicho), "la voz dijo el saludo")
        verificar(any("excelente día" in d for d in dicho), "la voz dijo también la despedida")
        verificar(page.inner_text("#btn-llamar") == "Llamar", "el botón vuelve a «Llamar» al terminar")
        page.screenshot(path=str(CAPTURAS / "2_llamada_voz.png"), full_page=True)

        # --- Llamada 2: modo texto, cliente con cuota vencida, frases sugeridas, operador
        page.check("#modo-texto")
        page.click("#btn-llamar")
        page.wait_for_selector("#transcripcion .msg.bot")
        verificar(page.get_attribute("#texto", "type") == "text", "el campo es de texto al pedir el documento")
        page.fill("#texto", "27456789"); page.press("#texto", "Enter")
        page.wait_for_function("document.getElementById('texto').type === 'password'")
        verificar(True, "el campo pasa a ser de contraseña al pedir la clave")
        page.fill("#texto", "4321"); page.press("#texto", "Enter")
        page.wait_for_function("document.querySelectorAll('#transcripcion .msg.bot').length >= 3")
        page.click("text=¿Tengo algo vencido?")
        page.wait_for_function("document.body.innerText.includes('hace 6 días')")
        verificar(True, "la frase sugerida funciona y detecta el préstamo prendario vencido")
        page.click("text=Quiero hablar con un operador")
        esperar_fin(page, "Transferida")
        verificar(True, "pedir un operador transfiere la llamada")
        page.screenshot(path=str(CAPTURAS / "3_llamada_texto.png"), full_page=True)

        # --- Colgar a mitad de llamada
        page.click("#btn-llamar")
        page.wait_for_selector("#btn-llamar.colgar")
        page.click("#btn-llamar")
        esperar_fin(page, "Sin llamada")
        verificar(True, "se puede colgar a mitad de llamada")

        # --- Teléfono: una sola columna y sin scroll horizontal
        movil = navegador.new_context(viewport={"width": 390, "height": 800}, is_mobile=True)
        movil.add_init_script(SIMULADORES)
        pm = movil.new_page()
        pm.goto(url)
        pm.wait_for_selector("#clientes .cliente-prueba")
        ancho = pm.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
        verificar(ancho[0] <= ancho[1], f"en 390 px de ancho no hay scroll horizontal ({ancho})")
        pm.screenshot(path=str(CAPTURAS / "4_celular.png"), full_page=True)

        # --- Documento dicho de corrido, con una pausa en el medio (escritorio, micrófono automático)
        page.check("#modo-voz")
        page.evaluate("""window.__frases = [
          {piezas: [[40, 'treinta y cinco millones'], [1700, 'novecientos ochenta y siete mil seiscientos cincuenta y cuatro']]},
          'veinticinco ochenta', 'eso sería todo']""")
        page.click("#btn-llamar")
        esperar_fin(page, "Llamada finalizada")
        textos = " | ".join(m[1] for m in mensajes(page))
        verificar("Perfecto, Lucía" in textos, "entiende el documento dicho en palabras aunque haya una pausa de 1,7 s en el medio")
        verificar("2580" not in textos and "veinticinco" not in textos.split("Perfecto")[-1], "la clave dicha en palabras («veinticinco ochenta») no queda a la vista")

        # --- El motor de voz se corta solo en medio del número (pasa en Chrome de Android): la app sigue escuchando
        page.evaluate("""window.__frases = [
          {piezas: [[40, 'treinta millones ciento veintitrés mil']], terminaA: 300},
          'cuatrocientos cincuenta y seis',
          'uno dos tres cuatro', 'eso sería todo']""")
        page.click("#btn-llamar")
        esperar_fin(page, "Llamada finalizada")
        textos = " | ".join(m[1] for m in mensajes(page))
        verificar("Perfecto, María" in textos, "si el motor se corta con el número a medias, vuelve a escuchar y lo completa")

        # --- Chrome de Android: el micrófono solo se abre con un toque
        def tocar(pagina):
            pagina.wait_for_selector("#btn-hablar[data-modo='listo']", timeout=15000)
            pagina.click("#btn-hablar")

        android = navegador.new_context(
            viewport={"width": 390, "height": 800}, is_mobile=True, has_touch=True,
            user_agent="Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")
        android.add_init_script(SIMULADORES + "window.__exigeToque = true;")
        pa = android.new_page()
        pa.goto(url)
        pa.wait_for_selector("#clientes .cliente-prueba")
        verificar(pa.is_checked("#chk-toque"), "en un celular arranca con «Tocar para hablar» activado")
        pa.evaluate("""window.__frases = [
          {piezas: [[40, 'treinta millones'], [90, 'treinta millones ciento veintitrés mil'], [140, 'treinta millones ciento veintitrés mil cuatrocientos cincuenta y seis']]},
          'mil doscientos treinta y cuatro', 'cuánto debo en total', 'eso sería todo']""")
        pa.click("#btn-llamar")
        pa.wait_for_selector("#btn-hablar[data-modo='listo']", timeout=15000)
        verificar(pa.is_visible("#btn-hablar") and pa.inner_text("#btn-hablar") == "Tocá para hablar", "aparece el botón «Tocá para hablar»")
        verificar(pa.evaluate("window.__inicios") == 0, "el micrófono no se abre solo: espera el toque")
        pa.screenshot(path=str(CAPTURAS / "5_celular_tocar.png"), full_page=True)
        tocar(pa)                       # documento (los resultados repetidos de Android se unifican)
        tocar(pa)                       # clave dicha como «mil doscientos treinta y cuatro»
        tocar(pa)                       # consulta
        tocar(pa)                       # cierre
        esperar_fin(pa, "Llamada finalizada")
        textos = " | ".join(m[1] for m in mensajes(pa))
        verificar("Perfecto, María" in textos, "Android: documento y clave en palabras con un toque por respuesta")
        verificar("deuda total con el banco" in textos, "Android: responde la consulta hablada")
        verificar(pa.is_hidden("#btn-hablar"), "al terminar la llamada se esconde el botón de hablar")

        # --- Android: resultados repetidos en formatos distintos y «Terminé de hablar» a mitad de número
        pa.evaluate("""window.__frases = [
          {piezas: [[40, 'treinta millones'], [90, '30.123.456']]},
          {piezas: [[40, 'veinticinco']]},
          'mil doscientos treinta y cuatro', 'eso sería todo']""")
        pa.click("#btn-llamar")
        tocar(pa)                       # «treinta millones» + «30.123.456»: tiene que quedarse con el número válido
        pa.wait_for_function("document.body.innerText.includes('Ahora decime tu clave')", timeout=15000)
        verificar(True, "Android: si el navegador repite el número en otro formato, igual lo entiende")
        tocar(pa)                       # clave a medias («veinticinco») y la persona toca «Terminé de hablar»
        pa.wait_for_selector("#btn-hablar[data-modo='escuchando']", timeout=5000)
        pa.wait_for_function("document.getElementById('parcial').textContent.includes('••••')", timeout=5000)  # ya se oyó algo
        pa.click("#btn-hablar")
        pa.wait_for_function("document.body.innerText.includes('No llegué a entender la clave')", timeout=8000)
        verificar(True, "«Terminé de hablar» con la clave a medias hace avanzar la llamada (el bot pide repetirla)")
        tocar(pa)                       # ahora la clave completa
        pa.wait_for_function("document.body.innerText.includes('Perfecto, María')", timeout=15000)
        verificar(True, "después de repetir la clave, la llamada sigue normalmente")
        pa.click("#btn-llamar")
        pa.wait_for_selector("#btn-llamar.primario")

        # --- Escritorio donde el navegador rechaza el micrófono automático: cambia solo a «tocar para hablar»
        rechaza = navegador.new_context(viewport={"width": 1180, "height": 900})
        rechaza.add_init_script(SIMULADORES + "window.__exigeToque = true;")
        pr = rechaza.new_page()
        pr.goto(url)
        pr.wait_for_selector("#clientes .cliente-prueba")
        verificar(not pr.is_checked("#chk-toque"), "en escritorio arranca con micrófono automático")
        pr.evaluate("window.__frases = ['treinta millones ciento veintitrés mil cuatrocientos cincuenta y seis', 'mil doscientos treinta y cuatro', 'eso sería todo']")
        pr.click("#btn-llamar")
        pr.wait_for_selector("#btn-hablar[data-modo='listo']", timeout=15000)
        verificar(pr.is_checked("#chk-toque") and "detalle: not-allowed" in pr.inner_text("#aviso"), "si el navegador rechaza el micrófono automático, pasa a «tocar para hablar» y muestra el motivo")
        tocar(pr); tocar(pr); tocar(pr)
        esperar_fin(pr, "Llamada finalizada")
        verificar("Perfecto, María" in " | ".join(m[1] for m in mensajes(pr)), "tras el cambio a tocar para hablar la llamada se completa")

        # --- Navegador sin reconocimiento de voz (como Firefox): debe quedar en modo texto
        sin = navegador.new_context(viewport={"width": 1180, "height": 900})
        sin.add_init_script("delete window.SpeechRecognition; delete window.webkitSpeechRecognition;")
        ps = sin.new_page()
        ps.goto(url)
        ps.wait_for_selector("#clientes .cliente-prueba")
        verificar(ps.is_disabled("#modo-voz") and ps.is_checked("#modo-texto"), "sin reconocimiento de voz queda en modo texto con aviso")

        verificar(not errores, f"sin errores de JavaScript en la consola {errores[:3]}")
        navegador.close()
    servidor.shutdown()
    print("\nTODO BIEN" if not fallos else f"\n{len(fallos)} FALLAS")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
