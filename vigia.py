"""Vigía: mira todas las corridas de Actions de este repositorio, avisa por Telegram cada falla y reintenta con un límite.

  python3 vigia.py            # vigila hasta que no quede nada por hacer (lo corre vigia.yml)
  python3 vigia.py hay        # imprime "si" si hay algo para atender, sin tocar nada (lo usa la escucha de Telegram)

Qué hace en cada vuelta:
  1. Corridas que fallaron o se pasaron de tiempo: avisa con el link y, si el flujo está en REINTENTOS, repite solo los
     trabajos que fallaron. Si lo que faltó es la cuota diaria de la voz, no es una falla: avisa una vez que queda
     en pausa, prueba de nuevo a la hora, a las tres horas y después de las 5:00 (hora argentina), y no gasta reintentos. Un episodio de canciones nunca se reintenta solo: se avisa y lo relanza el dueño.
  2. Escucha de Telegram: si no está encendida, la vuelve a encender (cada vez más espaciado si sigue cayéndose).
  3. Flujos diarios que GitHub no corrió: los lanza.
  4. PRIVADO_TOKEN: avisa 15 días antes de que venza.
Idempotente: cada intento de cada corrida se avisa y se reintenta una sola vez. El estado (solo números de corrida y avisos)
vive en la rama 'vigia-estado' de este repositorio, para que funcione aunque el privado no se pueda leer.
Un aviso que Telegram no acepta queda en la cola del estado, se reintenta en cada vuelta y, mientras tanto, abre un issue
que GitHub manda por mail: así no se pierde aunque se cambie el token del bot. Los registros de Actions son públicos: acá
no se imprimen secretos ni respuestas de Telegram.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

REPO = os.environ.get("GITHUB_REPOSITORY", "lanterna-studiotv/lanzador")
PRIVADO = "tommycass/content-platform"
DUENO = "tommycass"
RAMA = "vigia-estado"
ISSUE = "Avisos que Telegram no aceptó"

ESPERAS = (2, 15)                                 # minutos antes de cada reintento: son dos, y no hay un tercero
REINTENTOS = {"producir-trivia.yml", "publicar.yml", "comentarios.yml", "estadisticas.yml", "traer-imagenes.yml",
              "traer-sonidos.yml", "diseno-cpu.yml", "narrar-episodio.yml", "transcribir.yml"}
CONTROLES = {"¿Ya se mandó a aprobar tal cual?", "Revisar textos y reparto de respuestas"}      # frenan a propósito: repetirlos da lo mismo
SIN_CUOTA = "Cuota diaria de la voz agotada"      # anotación que deja producir-trivia.yml
CUOTA_NUEVA = (8, 5)                              # hora UTC: Google la renueva a las 8:00 (5:00 en Argentina)
ESPERAS_CUOTA = (60, 180)                         # minutos antes de las dos primeras pruebas (el 29/12 volvió a haber a los 18 minutos);
TOPE_CUOTA = 4                                    # las otras, con la cuota nueva. Después de tantas esperas se trata como una falla
ESCUCHA = "aprobacion.yml"
PROPIO = "vigia.yml"
DIARIOS = {"estadisticas.yml": 30}                # horas máximas sin una corrida
DIAS = 2                                          # corridas más viejas no se miran
MALAS = {"failure", "timed_out", "startup_failure"}
DURACION = 50 * 60                                # lo que vigila una corrida mientras quede algo pendiente
SIN_TELEGRAM = 10 * 60                            # con avisos trabados, menos: el token nuevo se lee recién en otra corrida


def ahora() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def fecha(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def iso(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def api(ruta: str, datos=None, metodo: str | None = None, token: str | None = None):
    """(código, respuesta, encabezados). Reintenta los cortes de red y los errores del servidor en las lecturas."""
    url = ruta if ruta.startswith("https://") else f"https://api.github.com/{ruta}"
    metodo = metodo or ("POST" if datos is not None else "GET")
    for i in range(4):
        req = urllib.request.Request(url, method=metodo, data=None if datos is None else json.dumps(datos).encode(),
                                     headers={"Authorization": f"Bearer {token or os.environ['GH_TOKEN']}",
                                              "Accept": "application/vnd.github+json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                cuerpo = r.read()
                return r.status, json.loads(cuerpo) if cuerpo else {}, r.headers
        except urllib.error.HTTPError as e:
            if e.code < 500 or metodo != "GET" or i == 3:
                return e.code, {}, e.headers
        except OSError:
            if metodo != "GET" or i == 3:
                return 0, {}, {}
        time.sleep(3 * (i + 1))


def leer(ruta: str):
    c, r, _ = api(ruta)
    if c != 200:
        raise RuntimeError(f"GitHub respondió {c}")
    return r


# ------------------------------------------------------------------ estado
class Estado:
    """estado.json en la rama 'vigia-estado'. Se guarda antes y después de cada acción."""

    def __init__(self):
        c, r, _ = api(f"repos/{REPO}/contents/estado.json?ref={RAMA}")
        if c == 200:
            self.sha, self.d = r["sha"], json.loads(base64.b64decode(r["content"]))
        elif c == 404:
            self.sha, self.d = None, {}
        else:                                      # sin saber qué se avisó no se hace nada: se repetiría todo
            raise RuntimeError(f"no pude leer el estado ({c})")
        self.nuevo = not self.d
        for k, v in (("corridas", {}), ("avisos", []), ("marcas", {})):
            self.d.setdefault(k, v)
        self.previo = json.dumps(self.d, sort_keys=True)

    def guardar(self) -> None:
        limite = iso(ahora() - dt.timedelta(days=30))
        self.d["corridas"] = {k: v for k, v in self.d["corridas"].items() if v["visto"] > limite}
        texto = json.dumps(self.d, sort_keys=True)
        if texto == self.previo:
            return
        if self.sha is None and api(f"repos/{REPO}/git/ref/heads/{RAMA}")[0] == 404:
            base = leer(f"repos/{REPO}/git/ref/heads/main")["object"]["sha"]
            api(f"repos/{REPO}/git/refs", {"ref": f"refs/heads/{RAMA}", "sha": base})
        cuerpo = {"message": "Vigía [skip ci]", "branch": RAMA,
                  "content": base64.b64encode(json.dumps(self.d, ensure_ascii=False, indent=1).encode()).decode()}
        if self.sha:
            cuerpo["sha"] = self.sha
        for i in range(4):
            c, r, _ = api(f"repos/{REPO}/contents/estado.json", cuerpo, "PUT")
            if c in (200, 201):
                self.sha, self.previo = r["content"]["sha"], texto
                return
            time.sleep(3 * (i + 1))
        raise RuntimeError(f"no pude guardar el estado ({c})")


# ------------------------------------------------------------------ avisos
def chat() -> str | None:
    if os.environ.get("PRIVADO_TOKEN"):            # el mismo chat que usa la escucha (config/telegram.json)
        c, r, _ = api(f"repos/{PRIVADO}/contents/config/telegram.json", token=os.environ["PRIVADO_TOKEN"])
        if c == 200:
            return str(json.loads(base64.b64decode(r["content"])).get("chat_id") or "") or None
    return os.environ.get("TELEGRAM_CHAT_ID") or None


def telegram(texto: str) -> str | None:
    """None si salió; si no, el motivo (sin datos privados: el registro es público)."""
    tok, destino = os.environ.get("TELEGRAM_TOKEN"), chat()
    if not tok or not destino:
        return "falta el token o el chat"
    datos = urllib.parse.urlencode({"chat_id": destino, "text": texto[:4000], "parse_mode": "HTML",
                                    "disable_web_page_preview": "true"}).encode()
    motivo = ""
    for i in range(3):
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", datos, timeout=30).read()
            return None
        except urllib.error.HTTPError as e:
            motivo = f"Telegram respondió {e.code}"
            if e.code in (400, 401, 403, 404):
                break
        except OSError:
            motivo = "sin conexión con Telegram"
        time.sleep(3 * (i + 1))
    return motivo


def avisar(e: Estado, texto: str) -> None:
    """A la cola, siempre: mandar_avisos() lo saca de ahí recién cuando Telegram lo aceptó."""
    e.d["avisos"].append({"texto": texto, "fecha": iso(ahora())})


def mandar_avisos(e: Estado) -> None:
    motivo = None
    while e.d["avisos"]:
        motivo = telegram(e.d["avisos"][0]["texto"])
        if motivo:
            break
        e.d["avisos"].pop(0)
        e.guardar()
    issue = e.d.get("issue")
    if motivo:
        print(f"avisos en espera: {len(e.d['avisos'])} ({motivo})")
        nuevos = [a for a in e.d["avisos"] if not a.get("en_issue")]
        if not nuevos:
            return
        lista = "\n\n".join("- " + html.unescape(a["texto"]).replace("\n", "\n  ") for a in nuevos)
        cuerpo = (f"@{DUENO} el bot no pudo mandar estos avisos ({motivo}). Quedan guardados y salen por Telegram apenas "
                  f"vuelva a andar.\n\n{lista}\n\n---\n_Generated by [Claude Code](https://claude.ai/code)_")
        if issue:
            c, r, _ = api(f"repos/{REPO}/issues/{issue}/comments", {"body": cuerpo})
        else:
            c, r, _ = api(f"repos/{REPO}/issues", {"title": ISSUE, "body": cuerpo})
            if c == 201:
                e.d["issue"] = r["number"]
        if c == 201:
            for a in nuevos:
                a["en_issue"] = True
        e.guardar()
    elif issue:
        if api(f"repos/{REPO}/issues/{issue}", {"state": "closed"}, "PATCH")[0] == 200:
            del e.d["issue"]
            e.guardar()


# ------------------------------------------------------------------ corridas
def archivo(run: dict) -> str:
    return run["path"].split("@")[0].split("/")[-1]


def recientes() -> list[dict]:
    desde = (ahora() - dt.timedelta(days=DIAS)).strftime("%Y-%m-%d")
    todas = []
    for pagina in range(1, 6):
        r = leer(f"repos/{REPO}/actions/runs?per_page=100&page={pagina}&created=%3E%3D{desde}")["workflow_runs"]
        todas += r
        if len(r) < 100:
            break
    return todas


def trabajos(run: dict) -> list[dict]:
    return leer(f"repos/{REPO}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100")["jobs"]


def anotado(run: dict, texto: str, fines: tuple) -> bool:
    """True si un trabajo que terminó así dejó una anotación con ese texto."""
    for j in trabajos(run):
        if j["conclusion"] in fines:
            c, r, _ = api(f"repos/{REPO}/check-runs/{j['id']}/annotations")
            if c == 200 and any(texto in (a.get("message") or "") for a in r):
                return True
    return False


def se_paso_de_tiempo(run: dict) -> bool:
    """GitHub marca como «cancelled» lo que supera timeout-minutes; la diferencia está en la anotación del trabajo."""
    return anotado(run, "exceeded the maximum execution time", ("cancelled", "timed_out"))


def cuota_nueva(desde: dt.datetime, esperas: int = len(ESPERAS_CUOTA)) -> dt.datetime:
    """Cuándo probar de nuevo, según cuántas veces ya se esperó: nunca más tarde que la próxima renovación."""
    t = desde.replace(hour=CUOTA_NUEVA[0], minute=CUOTA_NUEVA[1], second=0, microsecond=0)
    t = t if t > desde else t + dt.timedelta(days=1)
    return min(t, desde + dt.timedelta(minutes=ESPERAS_CUOTA[esperas])) if esperas < len(ESPERAS_CUOTA) else t


def episodio(run: dict) -> str | None:
    """Slug que produce una corrida de «Producir trivia», o None si no se puede saber."""
    if run["event"] == "push":
        c, r, _ = api(f"repos/{REPO}/contents/pedidos/trivia.json?ref={run['head_sha']}")
        if c == 200:
            p = json.loads(base64.b64decode(r["content"]))
            return f"{p.get('slug', '')} {p.get('ep', '')}".strip()
        return None
    titulo = run.get("display_title") or ""       # run-name de producir-trivia.yml: «Producir trivia · <slug>»
    return titulo.split(" · ", 1)[1] if " · " in titulo else None


def reintentable(run: dict) -> bool:
    f = archivo(run)
    if f not in REINTENTOS or run["conclusion"] == "startup_failure":
        return False
    if f == "producir-trivia.yml":                # canciones con grabaciones originales: las relanza el dueño, nunca el sistema
        ep = episodio(run)
        return ep is not None and "cancion" not in ep
    return True


def clave(run: dict) -> str:
    return f"{run['id']}.{run['run_attempt']}"


def por_ver(e: Estado, runs: list[dict]) -> list[dict]:
    return [r for r in runs if r["status"] == "completed" and archivo(r) != PROPIO and clave(r) not in e.d["corridas"]
            and (r["conclusion"] in MALAS | {"cancelled"} or r["run_attempt"] > 1)]


def nombre(run: dict) -> str:
    ep = episodio(run) if archivo(run) == "producir-trivia.yml" else None
    return html.escape(f"«{run['name']}»" + (f" ({ep.split()[0]})" if ep else ""))


def atender(e: Estado, run: dict) -> None:
    """Primera vez que se ve este intento: decide, avisa y, si corresponde, agenda el reintento."""
    f, n = archivo(run), run["run_attempt"]
    ficha = {"visto": iso(ahora()), "flujo": f}
    link = f"https://github.com/{REPO}/actions/runs/{run['id']}"
    if run["conclusion"] == "cancelled" and (f == ESCUCHA or not se_paso_de_tiempo(run)):
        ficha["que"] = "cancelada"                # a mano, o reemplazada por otra: no es una falla
    elif run["conclusion"] not in MALAS | {"cancelled"}:
        ficha["que"] = "bien"
        if run["conclusion"] == "success":
            avisar(e, f"✅ {nombre(run)} salió bien en el intento {n}.\n{link}")
    elif f == ESCUCHA:
        ficha["que"] = "escucha"                  # la vuelve a encender cuidar_escucha()
        ultimo = e.d["marcas"].get("aviso_escucha")
        if not ultimo or ahora() - fecha(ultimo) > dt.timedelta(hours=3):
            avisar(e, f"⚠️ Se cayó la escucha de Telegram. La vuelvo a encender sola; lo que hayas tocado o escrito se procesa al volver.\n{link}")
            e.d["marcas"]["aviso_escucha"] = iso(ahora())
    else:
        pasos = [s["name"] for j in trabajos(run) for s in j.get("steps") or [] if s.get("conclusion") == "failure"]
        donde = f" en el paso «{html.escape(pasos[0])}»" if pasos else ""
        solo = reintentable(run)
        esperas = sum(bool(x.get("cuota")) for k, x in e.d["corridas"].items() if k.startswith(f"{run['id']}."))
        n -= esperas                              # las esperas de cuota no gastan reintentos
        if solo and pasos and pasos[0] in CONTROLES:
            ficha["que"] = "agotada"
            avisar(e, f"✋ Un control frenó {nombre(run)}{donde}, antes de cambiar nada. Repetirlo daría lo mismo: lo mira Claude en la "
                      f"próxima revisión diaria.\n{link}")
        elif solo and esperas < TOPE_CUOTA and run["conclusion"] == "failure" and anotado(run, SIN_CUOTA, ("failure",)):
            ficha.update(que="reintentar", cuota=True, id=run["id"], cuando=iso(cuota_nueva(fecha(run["updated_at"]), esperas)))
            if not esperas:                       # un solo aviso, aunque siga esperando
                avisar(e, f"⏸️ {nombre(run)} queda en pausa: se usó toda la cuota gratis de la voz por hoy. No es una falla. Lo ya narrado está "
                          f"guardado y sigue solo apenas haya más, a más tardar después de las 5:00; no hace falta hacer nada.")
        elif solo and n <= len(ESPERAS):
            ficha.update(que="reintentar", id=run["id"], cuando=iso(fecha(run["updated_at"]) + dt.timedelta(minutes=ESPERAS[n - 1])))
            avisar(e, f"⚠️ Falló {nombre(run)}{donde}. Lo reintento solo (intento {n + 1} de {len(ESPERAS) + 1}).\n{link}")
        elif solo:
            ficha["que"] = "agotada"
            avisar(e, f"❌ {nombre(run)} falló {n} veces{donde}. Ya no insisto: lo mira Claude en la próxima revisión diaria.\n{link}")
        else:
            ficha["que"] = "avisada"
            avisar(e, f"⚠️ Falló {nombre(run)}{donde}. Este no lo reintento solo. Para relanzarlo, abrí la corrida y tocá "
                      f"«Re-run failed jobs».\n{link}")
    e.d["corridas"][clave(run)] = ficha
    e.guardar()


def reintentar(e: Estado, runs: list[dict]) -> None:
    actuales = {r["id"]: r for r in runs}
    for k, ficha in list(e.d["corridas"].items()):
        if ficha["que"] != "reintentar" or fecha(ficha["cuando"]) > ahora():
            continue
        run = actuales.get(ficha["id"])
        if run and clave(run) == k:               # si no, alguien ya la relanzó
            c, _, _ = api(f"repos/{REPO}/actions/runs/{ficha['id']}/rerun-failed-jobs", {})
            if c != 201:
                avisar(e, f"❌ No pude reintentar {nombre(run)} (GitHub respondió {c}).\nhttps://github.com/{REPO}/actions/runs/{run['id']}")
        ficha["que"] = "reintentada"
        e.guardar()


def lanzar(flujo: str, **datos) -> bool:
    return api(f"repos/{REPO}/actions/workflows/{flujo}/dispatches", {"ref": "main", **({"inputs": datos} if datos else {})})[0] in (200, 204)


def cuidar_escucha(e: Estado, runs: list[dict]) -> bool:
    """True si la escucha está encendida. Si no, la enciende; con caídas seguidas espera 1, 2, 4… hasta 30 minutos."""
    suyas = [r for r in runs if archivo(r) == ESCUCHA]
    if any(r["status"] != "completed" for r in suyas):
        return True
    seguidas = 0
    for r in sorted(suyas, key=lambda r: r["created_at"], reverse=True):
        if r["conclusion"] not in MALAS:
            break
        seguidas += 1
    espera = dt.timedelta(minutes=min(30, 2 ** max(0, seguidas - 1)) if seguidas else 1)
    ultima = max([fecha(r["updated_at"]) for r in suyas] + [fecha(e.d["marcas"].get("escucha", "2000-01-01T00:00:00Z"))])
    if ahora() - ultima >= espera and lanzar(ESCUCHA, accion="escuchar"):
        e.d["marcas"]["escucha"] = iso(ahora())
        e.guardar()
    return False


def cuidar_diarios(e: Estado, runs: list[dict]) -> None:
    for f, horas in DIARIOS.items():
        ultimas = [fecha(r["created_at"]) for r in runs if archivo(r) == f] + [fecha(e.d["marcas"].get(f, "2000-01-01T00:00:00Z"))]
        if ahora() - max(ultimas) > dt.timedelta(hours=horas) and lanzar(f):
            e.d["marcas"][f] = iso(ahora())
            avisar(e, f"⏰ GitHub no corrió «{f}» en más de {horas} horas: lo lancé yo.")
            e.guardar()


def cuidar_token(e: Estado) -> None:
    """Una vez por día: sin PRIVADO_TOKEN no anda ningún flujo."""
    hoy = ahora().strftime("%Y-%m-%d")
    if not os.environ.get("PRIVADO_TOKEN") or e.d["marcas"].get("privado") == hoy:
        return
    c, _, h = api(f"repos/{PRIVADO}", token=os.environ["PRIVADO_TOKEN"])
    if c == 0 or c >= 500:
        return
    vence = h.get("github-authentication-token-expiration")
    if c != 200:
        avisar(e, "🔑 El secreto PRIVADO_TOKEN ya no sirve (venció o se borró): ningún flujo puede leer el repo privado. Hay que "
                  "crear uno nuevo en GitHub y cargarlo en el lanzador.")
    elif vence:
        partes = vence.split()                    # «2027-03-01 12:00:00 UTC» o «… -0300»
        dias = (dt.date.fromisoformat(partes[0]) - ahora().date()).days
        if dias < 15:
            avisar(e, f"🔑 El secreto PRIVADO_TOKEN vence en {dias} días. Sin él se frenan todos los flujos: hay que renovarlo en GitHub "
                      "y cargarlo en el lanzador.")
    e.d["marcas"]["privado"] = hoy
    e.guardar()


def vuelta() -> int:
    """Una pasada completa. Devuelve cuántos segundos hay que seguir vigilando: 0 si no queda nada pendiente."""
    e = Estado()
    runs = recientes()
    if e.nuevo:                                   # primer uso: lo que ya había fallado no se avisa ni se toca
        for r in por_ver(e, runs):
            e.d["corridas"][clave(r)] = {"visto": iso(ahora()), "flujo": archivo(r), "que": "previa"}
        e.d["marcas"]["inicio"] = iso(ahora())
        e.guardar()
    for r in sorted(por_ver(e, runs), key=lambda r: r["updated_at"]):
        atender(e, r)
    reintentar(e, runs)
    encendida = cuidar_escucha(e, runs)
    cuidar_diarios(e, runs)
    cuidar_token(e)
    mandar_avisos(e)
    e.guardar()
    if e.d["avisos"]:
        return SIN_TELEGRAM
    # lo que espera hasta mañana no deja esto prendido toda la noche: a su hora lo despierta la escucha (hay) o el cron
    cerca = iso(ahora() + dt.timedelta(seconds=DURACION))
    return DURACION if not encendida or any(f["que"] == "reintentar" and f["cuando"] <= cerca for f in e.d["corridas"].values()) else 0


def hay() -> bool:
    e = Estado()
    vencidos = any(f["que"] == "reintentar" and fecha(f["cuando"]) <= ahora() for f in e.d["corridas"].values())
    return bool(e.nuevo or vencidos or e.d["avisos"] or por_ver(e, recientes()))


def main() -> int:
    if sys.argv[1:] == ["hay"]:
        print("si" if hay() else "no")
        return 0
    inicio, errores = time.time(), 0
    while True:
        try:
            pendiente, errores = vuelta(), 0
        except Exception as ex:                   # GitHub con problemas: se insiste, y si sigue, que la corrida quede en rojo
            errores += 1
            print(f"vuelta con error: {type(ex).__name__}: {str(ex)[:200]}")
            if errores >= 5:
                raise
            pendiente = DURACION
        if not pendiente:
            return 0
        if time.time() - inicio > pendiente:                     # sigue otra corrida: el cron de GitHub puede tardar horas
            lanzar(PROPIO)
            return 0
        time.sleep(60)


if __name__ == "__main__":
    sys.exit(main())
