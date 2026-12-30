"""python3 -m unittest test_vigia      (sin red: GitHub y Telegram simulados)"""
import base64, datetime as dt, json, os, unittest
from unittest import mock
import vigia as v


class Github:
    def __init__(self):
        self.estado = self.sha = None; self.runs = []; self.acciones = []; self.pedido = {"ep": "trivia/ep02", "slug": "quizzario-ep02"}; self.anotacion = ""; self.paso = "Render"

    def api(self, ruta, datos=None, metodo=None, token=None):
        r = ruta.split(v.REPO + "/")[-1]
        b64 = lambda x: {"sha": "s", "content": base64.b64encode(json.dumps(x).encode()).decode()}
        if r.startswith("contents/estado.json"):
            if metodo == "PUT":
                self.estado = json.loads(base64.b64decode(datos["content"])); return 200, {"content": {"sha": "s"}}, {}
            return (200, b64(self.estado), {}) if self.estado is not None else (404, {}, {})
        if r.startswith("contents/pedidos"): return 200, b64(self.pedido), {}
        if r.startswith("actions/runs?"): return 200, {"workflow_runs": self.runs}, {}
        if "/jobs" in r: return 200, {"jobs": [{"id": 1, "conclusion": "cancelled", "steps": [{"name": self.paso, "conclusion": "failure"}]}]}, {}
        if "annotations" in r: return 200, [{"message": self.anotacion}], {}
        if datos is not None or metodo: self.acciones.append((r, datos)); return 201 if "rerun" in r or r == "issues" or "comments" in r else (200 if metodo == "PATCH" else 204), {"number": 4}, {}
        return 200, {"object": {"sha": "m"}}, {}


def corrida(flujo="producir-trivia.yml", id=1, intento=1, fin="failure", estado="completed", evento="push", titulo="x", hace=60):
    t = v.iso(v.ahora() - dt.timedelta(minutes=hace))
    return dict(id=id, run_attempt=intento, path=f".github/workflows/{flujo}", conclusion=fin, status=estado, event=evento, display_title=titulo,
                name=flujo, head_sha="h", created_at=t, updated_at=t)


class Vigia(unittest.TestCase):
    def setUp(self):
        self.g = Github(); self.salio = []; self.telegram = None
        self.viva = [corrida(v.ESCUCHA, 90, fin=None, estado="in_progress"), corrida("estadisticas.yml", 91, fin="success")]
        for p in (mock.patch.object(v, "api", self.g.api), mock.patch.dict(os.environ, {"GH_TOKEN": "x"}),
                  mock.patch.object(v, "telegram", lambda t: self.telegram or self.salio.append(t)), mock.patch("time.sleep")):
            p.start(); self.addCleanup(p.stop)
        self.g.runs = self.viva; v.vuelta()

    def pasar(self, *runs):
        self.g.runs = [*runs, *self.viva]
        return v.vuelta()

    rerun = lambda self: [r for r, _ in self.g.acciones if "rerun" in r]

    def test_falla_se_avisa_y_reintenta_una_vez_por_intento_hasta_el_limite(self):
        for n in (1, 2, 3):
            for _ in range(3): self.pasar(corrida(intento=n))
        self.assertEqual((len(self.rerun()), len(self.salio)), (2, 3)); self.assertIn("Ya no insisto", self.salio[-1])

    def test_un_control_que_frena_a_proposito_se_avisa_una_vez_y_no_se_reintenta(self):
        self.g.paso = "¿Ya se mandó a aprobar tal cual?"
        for _ in range(3): self.pasar(corrida())
        self.assertEqual((self.rerun(), len(self.salio)), ([], 1))

    def test_se_recupera(self):
        self.pasar(corrida()); self.pasar(corrida(intento=2, fin="success")); self.pasar(corrida(intento=2, fin="success"))
        self.assertEqual(len(self.salio), 2); self.assertIn("✅", self.salio[1])

    def test_espera_antes_de_reintentar(self):
        self.assertEqual(self.pasar(corrida(hace=0)), v.DURACION); self.assertEqual(self.rerun(), [])

    def test_canciones_se_avisa_pero_nunca_se_reintenta(self):
        self.pasar(corrida("canciones.yml", 2), corrida(id=3, evento="workflow_dispatch", titulo="Producir trivia · quizzario-canciones-2026"),
                   corrida(id=4, evento="workflow_dispatch", titulo="Producir trivia"))
        self.g.pedido = {"ep": "trivia/canciones_1", "slug": "quizzario-x"}; self.pasar(corrida(id=5))
        self.assertEqual((self.rerun(), len(self.salio)), ([], 4)); self.assertTrue(all("actions/runs/" in s and "Re-run" in s for s in self.salio))

    def test_cancelada_a_mano_no_y_pasada_de_tiempo_si(self):
        self.pasar(corrida(fin="cancelled")); self.assertEqual(self.salio, [])
        self.g.anotacion = "The job has exceeded the maximum execution time of 5h"; self.pasar(corrida(id=2, fin="cancelled")); self.assertEqual(len(self.rerun()), 1)

    def test_telegram_caido_abre_un_issue_y_despues_sale_y_lo_cierra(self):
        self.telegram = "Telegram respondió 401"
        for _ in range(3): self.assertEqual(self.pasar(corrida(intento=3)), v.SIN_TELEGRAM)
        self.assertEqual(sum(r == "issues" for r, _ in self.g.acciones), 1)
        self.telegram = None; self.assertEqual(self.pasar(corrida(intento=3)), 0)
        self.assertEqual(len(self.salio), 1); self.assertEqual(self.g.acciones[-1], ("issues/4", {"state": "closed"}))

    def test_escucha_apagada_se_enciende_una_vez(self):
        self.viva = self.viva[1:]
        for _ in range(3): self.pasar(corrida(v.ESCUCHA, 8))
        self.assertEqual(sum("aprobacion.yml/dispatches" in r for r, _ in self.g.acciones), 1); self.assertEqual(len(self.salio), 1)

    def test_primer_uso_no_toca_lo_viejo(self):
        self.g.estado = None; self.g.runs = [corrida(), *self.viva]; v.vuelta(); self.assertEqual((self.salio, self.rerun()), ([], []))


if __name__ == "__main__":
    unittest.main()
