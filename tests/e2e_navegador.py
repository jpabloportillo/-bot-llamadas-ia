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
# Micrófono falso: cada start() entrega la próxima frase de window.__frases (o silencio si no quedan).
SIMULADORES = """
window.__dicho = [];
window.__frases = [];
Object.defineProperty(window, 'speechSynthesis', {configurable: true, value: {
  getVoices: () => [{name: 'Voz de prueba', lang: 'es-AR'}],
  addEventListener: () => {}, cancel: () => {},
  speak: (u) => { window.__dicho.push(u.text); setTimeout(() => { u.onstart && u.onstart(); setTimeout(() => u.onend && u.onend(), 20); }, 10); },
}});
window.SpeechSynthesisUtterance = function (t) { this.text = t; };
window.SpeechRecognition = window.webkitSpeechRecognition = function () {
  this.start = () => {
    setTimeout(() => {
      const frase = window.__frases.shift();
      if (frase === undefined) { this.onerror && this.onerror({error: 'no-speech'}); }
      else if (frase !== null) {
        this.onresult && this.onresult({resultIndex: 0, results: [Object.assign([{transcript: frase}], {isFinal: true})]});
      }
      this.onend && this.onend();
    }, 40);
  };
  this.abort = () => {};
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
