"""Tests de la lógica del bot. Ejecutar:  python -m unittest tests_cerebro -v"""
import unittest
from datetime import date
from pathlib import Path

from cerebro import (BotLlamadas, Estado, cargar_clientes, extraer_numero,
                     fecha_a_voz, monto_a_voz, numero_a_letras)

HOY = date(2026, 10, 7)
CLIENTES = cargar_clientes(Path(__file__).with_name("clientes.json"), hoy=HOY)


def nuevo_bot():
    return BotLlamadas(CLIENTES, hoy=HOY)


def identificar(bot, dni="30123456", pin="1234"):
    bot.saludo()
    bot.responder(f"mi documento es {dni}")
    return bot.responder(f"mi clave es {pin}")


class TestUtilidades(unittest.TestCase):
    def test_monto_a_voz(self):
        casos = {
            85400.50: "ochenta y cinco mil cuatrocientos pesos con cincuenta centavos",
            1195607.00: "un millón ciento noventa y cinco mil seiscientos siete pesos",
            15982800.00: "quince millones novecientos ochenta y dos mil ochocientos pesos",
            32000: "treinta y dos mil pesos",
            21000: "veintiún mil pesos",
            31000: "treinta y un mil pesos",
            1000000: "un millón de pesos",
            2000000: "dos millones de pesos",
            101: "ciento un pesos",
            1: "un peso",
            100: "cien pesos",
            0.01: "un centavo",
        }
        for monto, esperado in casos.items():
            self.assertEqual(monto_a_voz(monto), esperado, monto)

    def test_extraer_numero(self):
        self.assertEqual(extraer_numero("mi dni es 30123456", (7, 8)), "30123456")
        self.assertEqual(extraer_numero("es el 30.123.456", (7, 8)), "30123456")
        self.assertEqual(extraer_numero("30 123 456 gracias", (7, 8)), "30123456")
        self.assertEqual(extraer_numero("tres cero uno dos tres cuatro cinco seis", (7, 8)), "30123456")
        self.assertEqual(extraer_numero("uno dos tres cuatro", (4,)), "1234")
        self.assertEqual(extraer_numero("eh... mi dni es, este, 30 123 456", (7, 8)), "30123456")
        self.assertIsNone(extraer_numero("no me acuerdo", (4,)))
        self.assertIsNone(extraer_numero("12345", (4,)))

    def test_extraer_numero_en_palabras(self):
        casos = [
            ("treinta y cinco millones quinientos diecisiete mil trescientos sesenta y seis", (7, 8), "35517366"),
            ("treinta millones ciento veintitrés mil cuatrocientos cincuenta y seis", (7, 8), "30123456"),
            ("veintisiete millones cuatrocientos cincuenta y seis mil setecientos ochenta y nueve", (7, 8), "27456789"),
            # por grupos, sin decir "mil" (así lo dicta la gente)
            ("treinta y cinco millones, quinientos diez y siete, trescientos sesenta y seis", (7, 8), "35517366"),
            ("treinta y cinco, quinientos diecisiete, trescientos sesenta y seis", (7, 8), "35517366"),
            ("35 millones 517 mil 366", (7, 8), "35517366"),
            ("treinta y cinco millones eh quinientos diecisiete mil trescientos sesenta y seis", (7, 8), "35517366"),
            # claves de cuatro cifras
            ("mil doscientos treinta y cuatro", (4,), "1234"),
            ("dos mil quinientos ochenta", (4,), "2580"),
            ("veinticinco ochenta", (4,), "2580"),
            ("doce treinta y cuatro", (4,), "1234"),
            ("cuatro tres dos uno", (4,), "4321"),
            # un documento de siete cifras
            ("cinco millones cien mil doscientos tres", (7, 8), "5100203"),
        ]
        for frase, largos, esperado in casos:
            self.assertEqual(extraer_numero(frase, largos), esperado, frase)

    def test_ida_y_vuelta_numero_a_letras(self):
        """Cualquier número escrito en letras tiene que volver a leerse igual."""
        import random
        azar = random.Random(7)
        for _ in range(1500):
            n = azar.randint(1_000_000, 99_999_999)
            self.assertEqual(extraer_numero(numero_a_letras(n), (7, 8)), str(n), numero_a_letras(n))
        for n in range(1000, 10000):
            self.assertEqual(extraer_numero(numero_a_letras(n), (4,)), str(n), numero_a_letras(n))

    def test_extraer_numero_rechaza_lo_que_no_es(self):
        for frase in ("treinta y cinco", "mil gracias por todo", "quinientos diecisiete", "no sé cuál es"):
            self.assertIsNone(extraer_numero(frase, (7, 8)), frase)

    def test_fecha_a_voz(self):
        self.assertEqual(fecha_a_voz(date(2026, 10, 15), HOY), "el 15 de octubre")
        self.assertEqual(fecha_a_voz(date(2027, 1, 3), HOY), "el 3 de enero de 2027")


class TestIdentificacion(unittest.TestCase):
    def test_flujo_correcto(self):
        bot = nuevo_bot()
        saludo = bot.saludo().texto
        self.assertIn("Banco Andino", saludo)
        r = bot.responder("eh... 3 0 1 2 3 4 5 6")
        self.assertEqual(bot.estado, Estado.ESPERANDO_PIN)
        r = bot.responder("uno dos tres cuatro")
        self.assertEqual(bot.estado, Estado.AUTENTICADO)
        self.assertIn("María", r.texto)

    def test_no_da_datos_sin_identificar(self):
        bot = nuevo_bot()
        bot.saludo()
        r = bot.responder("cuánto debo")
        self.assertEqual(bot.estado, Estado.ESPERANDO_DNI)
        self.assertNotIn("pesos", r.texto)

    def test_no_revela_si_el_dni_existe(self):
        mal_dni, mal_pin = nuevo_bot(), nuevo_bot()
        for b in (mal_dni, mal_pin):
            b.saludo()
        mal_dni.responder("11111111")
        t1 = mal_dni.responder("1234").texto
        mal_pin.responder("30123456")
        t2 = mal_pin.responder("9999").texto
        self.assertEqual(t1, t2)

    def test_tres_fallos_transfiere(self):
        bot = nuevo_bot()
        bot.saludo()
        r = None
        for _ in range(3):
            bot.responder("30123456")
            r = bot.responder("0000")
        self.assertTrue(r.transferir and r.fin)

    def test_horario_sin_identificar_y_retoma(self):
        bot = nuevo_bot()
        bot.saludo()
        r = bot.responder("a qué hora abren las sucursales")
        self.assertIn("lunes a viernes", r.texto)
        self.assertIn("documento", r.texto)
        self.assertEqual(bot.estado, Estado.ESPERANDO_DNI)


class TestConsultas(unittest.TestCase):
    def setUp(self):
        self.bot = nuevo_bot()
        identificar(self.bot)

    def test_deuda_total(self):
        t = self.bot.responder("¿cuánto debo en total?").texto
        # 1.195.607,00 + 148.250,00 = 1.343.857,00
        self.assertIn("un millón trescientos cuarenta y tres mil ochocientos cincuenta y siete pesos", t)

    def test_proxima_cuota(self):
        t = self.bot.responder("¿cuándo vence mi próxima cuota?").texto
        self.assertIn("la cuota 11 de 24", t.lower())
        self.assertIn("ochenta y cinco mil cuatrocientos pesos con cincuenta centavos", t)
        self.assertIn("el 15 de octubre, dentro de 8 días", t)

    def test_filtra_por_producto(self):
        t = self.bot.responder("cuánto debo de la tarjeta").texto
        self.assertIn("ciento cuarenta y ocho mil doscientos cincuenta pesos", t)
        self.assertNotIn("préstamo", t)

    def test_al_dia(self):
        self.assertIn("al día", self.bot.responder("tengo algo vencido?").texto)

    def test_como_pagar(self):
        self.assertIn("home banking", self.bot.responder("cómo puedo pagar").texto)

    def test_detalle(self):
        t = self.bot.responder("dame el detalle").texto
        self.assertIn("préstamo personal", t)
        self.assertIn("tarjeta Visa", t)

    def test_repetir(self):
        primera = self.bot.responder("cuándo vence la tarjeta").texto
        self.assertEqual(self.bot.responder("repetí por favor").texto, primera)

    def test_despedida(self):
        r = self.bot.responder("no, nada más, gracias")
        self.assertTrue(r.fin and not r.transferir)


class TestOtrosClientes(unittest.TestCase):
    def test_mora(self):
        bot = nuevo_bot()
        identificar(bot, "27456789", "4321")
        t = bot.responder("tengo cuotas atrasadas?").texto
        self.assertIn("préstamo prendario", t.lower())
        self.assertIn("hace 6 días", t)
        self.assertIn("cincuenta y cuatro mil novecientos pesos", t)

    def test_vencimientos_ordenados(self):
        bot = nuevo_bot()
        identificar(bot, "27456789", "4321")
        t = bot.responder("cuándo vencen mis cuotas").texto
        self.assertLess(t.index("prendario"), t.index("hipotecario"))  # el vencido va primero
        self.assertIn("dentro de 3 días", t)

    def test_producto_nombrado(self):
        bot = nuevo_bot()
        identificar(bot, "27456789", "4321")
        t = bot.responder("cuánto me falta del hipotecario").texto
        self.assertIn("quince millones novecientos ochenta y dos mil ochocientos pesos", t)

    def test_sin_deudas(self):
        bot = nuevo_bot()
        identificar(bot, "35987654", "2580")
        self.assertIn("no registro deudas", bot.responder("cuánto debo").texto)


class TestRobustez(unittest.TestCase):
    def test_no_entendido_escala_a_operador(self):
        bot = nuevo_bot()
        identificar(bot)
        r1 = bot.responder("blablabla")
        r2 = bot.responder("trululu")
        r3 = bot.responder("zzzz")
        self.assertFalse(r1.fin or r2.fin)
        self.assertIn("operador", r2.texto)
        self.assertTrue(r3.transferir)

    def test_silencios_cortan(self):
        bot = nuevo_bot()
        bot.saludo()
        self.assertFalse(bot.no_se_escucho().fin)
        self.assertFalse(bot.no_se_escucho().fin)
        self.assertTrue(bot.no_se_escucho().fin)

    def test_pedir_operador(self):
        bot = nuevo_bot()
        bot.saludo()
        r = bot.responder("quiero hablar con una persona")
        self.assertTrue(r.transferir)

    def test_entrada_vacia(self):
        bot = nuevo_bot()
        bot.saludo()
        self.assertIn("No te escuché", bot.responder("   ").texto)


class TestFrasesRealesDeLasPruebas(unittest.TestCase):
    """Frases que dijo el usuario en llamadas reales y que el bot no resolvía bien."""

    def setUp(self):
        self.bot = nuevo_bot()
        identificar(self.bot)

    def test_pregunta_doble_deuda_y_vencimiento(self):
        t = self.bot.responder(
            "Eh Necesito saber cuánto debo en total y también Cuánto cuándo vence mi próxima cuota").texto
        self.assertIn("un millón trescientos cuarenta y tres mil ochocientos cincuenta y siete pesos", t)
        self.assertIn("la cuota 11 de 24", t.lower())
        self.assertEqual(t.count("¿Algo más?"), 1)

    def test_otra_deuda(self):
        self.assertIn("deuda total", self.bot.responder("tengo alguna otra deuda?").texto)

    def test_despedidas_variadas(self):
        for frase in ("no eso sería todo", "eso sería todo muchas gracias", "salir", "No gracias"):
            bot = nuevo_bot()
            identificar(bot)
            r = bot.responder(frase)
            self.assertTrue(r.fin and not r.transferir, frase)

    def test_cuanto_debo_pagar_es_cuota_y_no_deuda_total(self):
        t = self.bot.responder("cuánto debo pagar este mes").texto
        self.assertIn("la cuota 11 de 24", t.lower())
        self.assertNotIn("deuda total", t)

    def test_cuotas_atrasadas_no_mezcla_respuestas(self):
        bot = nuevo_bot()
        identificar(bot, "27456789", "4321")
        t = bot.responder("tengo cuotas atrasadas?").texto
        self.assertIn("hace 6 días", t)
        self.assertNotIn("hipotecario", t)
        self.assertTrue(t.endswith("¿Querés saber cómo pagar?"))


if __name__ == "__main__":
    unittest.main()
