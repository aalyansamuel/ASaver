"""
ASaver para iPhone · motor de descarga.

Se ejecuta dentro de la app a-Shell o a-Shell mini (gratuitas) en el propio iPhone; no hace
falta ningún ordenador. Lo lanza el atajo «ASaver» con:

    python3 ~/Documents/ASaver/asaver_ios.py '<entrada codificada>'

La entrada puede ser:
  · uno o varios enlaces (al compartir desde YouTube, TikTok, Instagram…), o
  · «ASAVER1.<datos>» cuando viene de la web de ASaver (con tipo y calidad).

Al terminar abre, con los nombres de los archivos (uno por línea), uno de estos atajos:
  · «ASaver Guardar»: muestra el menú Compartir (Guardar vídeo, Guardar en Archivos, otras apps…).
  · «ASaver Lark»: abre cada archivo directamente en Lark Player («Abrir en…»).
"""

from __future__ import annotations

import base64
import gzip
import importlib
import importlib.util
import json
import os
import re
import runpy
import shutil
import site
import sys
import threading
import time
import traceback
import unicodedata
import urllib.parse
import urllib.request
import zipfile

VERSION = "1.7"
WEB_OFICIAL = "https://aalyansamuel.github.io/ASaver/"
MAX_ENLACES = 50       # por tanda
MAX_MIX = 50           # las «mix» de YouTube no tienen final
REPETIR = 3600         # si repites la misma descarga en este tiempo (s), se abre sin volver a bajarla
YO = os.path.abspath(__file__)
CASA = os.path.join(os.path.expanduser("~"), "Documents", "ASaver")
DESCARGAS = os.path.join(CASA, "Descargas")
TEMPORAL = os.path.join(CASA, ".temporal")
CONFIG = os.path.join(CASA, "config.json")
REGISTRO = os.path.join(CASA, ".entregas.json")
CACHE = os.path.join(os.path.expanduser("~"), "Library", "Caches", "yt-dlp")  # ~/.cache no se puede escribir en iOS
ATAJOS = {"compartir": "ASaver Guardar", "lark": "ASaver Lark"}  # destino → atajo que recibe los archivos
COMPLEMENTO = "yt-dlp-apple-webkit-jsi"  # resuelve los retos de YouTube con el WebKit del iPhone
PAQUETES = f"yt-dlp yt-dlp-ejs {COMPLEMENTO} mutagen certifi"
CALIDADES = {"max", "2160", "1440", "1080", "720", "480", "360"}
FORMATOS_AUDIO = {"mp3", "m4a", "opus", "flac", "wav", "original"}
EXT_LARK = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".mp4", ".m4v", ".mov"}  # lo demás va al menú Compartir
AUXILIARES = (".part", ".ytdl", ".temp", ".jpg", ".jpeg", ".webp", ".png")

DEFECTO = {
    # Opciones al compartir un enlace directamente con el atajo (sin pasar por la web)
    "tipo": "video",
    "calidad": "max",
    "compatible": True,      # MP4 H.264: se ve en Fotos y en cualquier app del iPhone
    "formato_audio": "m4a",
    "destino": "compartir",  # «compartir» o «lark»; la web lo cambia con la última opción elegida
    "dias_conservar": 3,     # días que se guarda en Descargas lo enviado al menú Compartir
    "base": WEB_OFICIAL,     # dirección de la web (para buscar versiones nuevas de este archivo)
    "ultima_actualizacion": 0,
    "pendientes": [],        # componentes con versión nueva: se instalan al empezar la próxima descarga
}


# --------------------------------------------------------------------------- #
# Utilidades

def paso(texto: str) -> None:
    print("\n▸ " + texto, flush=True)


def _leer_json(ruta: str, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def _guardar_json(ruta: str, datos) -> None:
    """Escribe aparte y sustituye: si iOS cierra la app a medias, no se pierde lo anterior."""
    try:
        with open(ruta + ".tmp", "w", encoding="utf-8") as f:
            json.dump(datos, f, indent=2, ensure_ascii=False)
        os.replace(ruta + ".tmp", ruta)
    except OSError:
        pass


def _borrar(ruta: str) -> None:
    try:
        os.remove(ruta)
    except OSError:
        pass


def cargar_config() -> dict:
    cfg = dict(DEFECTO)
    leido = _leer_json(CONFIG, {})
    if isinstance(leido, dict):
        cfg.update(leido)
    cfg["base"] = cfg.get("base") or WEB_OFICIAL
    return cfg


def guardar_config(cfg: dict) -> None:
    _guardar_json(CONFIG, cfg)


def _num(version: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", str(version or "")))


# --------------------------------------------------------------------------- #
# Actualizaciones

def _version(paquete: str) -> str:
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version(paquete)
    except PackageNotFoundError:
        return ""


def _pypi(paquete: str) -> dict:
    pet = urllib.request.Request(f"https://pypi.org/pypi/{paquete}/json", headers={"Accept-Encoding": "gzip"})
    with urllib.request.urlopen(pet, timeout=10) as r:
        datos = r.read()
    if datos[:2] == b"\x1f\x8b":
        datos = gzip.decompress(datos)
    return json.loads(datos)["info"]


def _pendientes() -> list | None:
    """Lo que hay que instalar según PyPI, o None si no se ha podido comprobar.

    Cada yt-dlp funciona solo con una versión concreta de yt-dlp-ejs (la pieza que resuelve
    YouTube), así que se instala exactamente la que pide y no «la última»."""
    try:
        ytdlp, complemento = _pypi("yt-dlp"), _pypi(COMPLEMENTO)
        ejs = ""
        for req in ytdlp.get("requires_dist") or []:
            m = re.match(r"yt-dlp-ejs\s*==\s*([\w.]+)", req)
            if m:
                ejs = m.group(1)
                break
        lista = []
        if _version("yt-dlp") != ytdlp["version"]:
            lista += ["yt-dlp==" + ytdlp["version"], "certifi"]
        if ejs and _version("yt-dlp-ejs") != ejs:
            lista.append("yt-dlp-ejs==" + ejs)
        if _version(COMPLEMENTO) != complemento["version"]:
            lista.append(f"{COMPLEMENTO}=={complemento['version']}")
        lista += [p for p in ("mutagen", "certifi") if p not in lista and not _version(p)]
        return lista
    except Exception:  # noqa: BLE001
        return None


def _instalar(lista: list, extra: str = "") -> None:
    lista = [x for x in lista if re.fullmatch(r"[\w.=+-]+", str(x))]
    if not lista:
        return
    paso("Actualizando el motor (" + ", ".join(x.split("==")[0] for x in lista) + ")…")
    os.system(f"pip install -U -q --disable-pip-version-check {extra}" + " ".join(lista))
    _recargar_motor()


def _codigo_nuevo(base: str) -> bytes | None:
    """El motor publicado en la web, si es distinto de este y está completo."""
    with urllib.request.urlopen(f"{base}ios/asaver_ios.py?t={int(time.time())}", timeout=15) as r:
        nuevo = r.read()
    with open(YO, "rb") as f:
        actual = f.read()
    if nuevo == actual or b"ASaver para iPhone" not in nuevo:
        return None
    compile(nuevo, YO, "exec")  # un archivo cortado o con errores no se instala
    return nuevo


def _aplicar_codigo(nuevo: bytes) -> None:
    with open(YO + ".nuevo", "wb") as f:
        f.write(nuevo)
    os.replace(YO + ".nuevo", YO)


def ponerse_al_dia(p: dict, cfg: dict) -> int | None:
    """Si la web ya usa un motor más nuevo, lo instala y sigue con él esta misma descarga."""
    if "--reiniciado" in sys.argv or os.environ.get("ASAVER_SIN_ACTUALIZAR"):
        return None
    if _num(p.get("version_web")) <= _num(VERSION):
        return None
    try:
        nuevo = _codigo_nuevo(cfg["base"])
        if not nuevo:
            return None
        _aplicar_codigo(nuevo)
    except Exception:  # noqa: BLE001
        return None
    paso("ASaver se ha actualizado. Sigo con la descarga…")
    sys.argv.append("--reiniciado")
    try:
        runpy.run_path(YO, run_name="__main__")
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 0
    finally:
        sys.argv.remove("--reiniciado")
    return 0


class Revision(threading.Thread):
    """Comprobación diaria de versiones, hecha mientras se descarga: no añade espera."""

    def __init__(self, cfg: dict):
        super().__init__(daemon=True)
        self.base = cfg["base"]
        self.pendientes = None
        self.codigo = None

    def run(self) -> None:
        self.pendientes = _pendientes()
        try:
            self.codigo = _codigo_nuevo(self.base)
        except Exception:  # noqa: BLE001
            pass

    def anotar(self, cfg: dict) -> None:
        self.join(1.5)
        if self.is_alive() or self.pendientes is None:
            return  # sin respuesta: se vuelve a comprobar en la próxima descarga
        cfg["pendientes"] = self.pendientes
        cfg["ultima_actualizacion"] = time.time()
        guardar_config(cfg)
        if self.codigo:
            _aplicar_codigo(self.codigo)


def actualizar(cfg: dict) -> bool:
    """Comprueba e instala ahora mismo (tras un fallo, o si hace mucho de la última vez)."""
    pendientes = _pendientes()
    if pendientes is None:
        return False
    if pendientes:
        _instalar(pendientes)
    try:
        nuevo = _codigo_nuevo(cfg["base"])
        if nuevo:
            _aplicar_codigo(nuevo)
            print("  ASaver actualizado: los cambios se aplican en la próxima descarga.")
    except Exception:  # noqa: BLE001
        pass
    cfg["pendientes"] = []
    cfg["ultima_actualizacion"] = time.time()
    guardar_config(cfg)
    return bool(pendientes)


def _asegurar_sitio_usuario() -> None:
    """pip instala en la carpeta de usuario; si no existía al arrancar Python, la añade."""
    try:
        ruta = site.getusersitepackages()
        if os.path.isdir(ruta) and ruta not in sys.path:
            site.addsitedir(ruta)
    except Exception:  # noqa: BLE001
        pass


def _recargar_motor() -> None:
    """Olvida el yt-dlp ya cargado para usar el recién instalado."""
    _asegurar_sitio_usuario()
    for nombre in list(sys.modules):
        if nombre.startswith(("yt_dlp", "yt_dlp_plugins", "yt_dlp_ejs")):
            del sys.modules[nombre]
    importlib.invalidate_caches()


def _motor_listo() -> bool:
    try:
        import yt_dlp  # noqa: F401
        return importlib.util.find_spec("yt_dlp_plugins") is not None
    except Exception:  # noqa: BLE001
        return False


def preparar_motor(cfg: dict) -> Revision | None:
    """Deja yt-dlp listo antes de descargar. Devuelve la comprobación diaria si toca hacerla."""
    if os.environ.get("ASAVER_SIN_ACTUALIZAR"):
        return None
    revision = None
    sin_revisar = time.time() - float(cfg.get("ultima_actualizacion") or 0)
    if cfg.get("pendientes"):
        lista, cfg["pendientes"] = list(cfg["pendientes"]), []
        guardar_config(cfg)
        _instalar(lista)
    elif sin_revisar > 7 * 86400:
        actualizar(cfg)
    elif sin_revisar > 20 * 3600:
        revision = Revision(cfg)
        revision.start()
    if not _motor_listo():  # falta algo, o a-Shell se cerró a mitad de una actualización
        _recargar_motor()
        _instalar(_pendientes() or PAQUETES.split(), "--force-reinstall --no-deps ")
        _instalar(_pendientes() or [])  # por si alguna pieza tiene que ser una versión concreta
    return revision


# --------------------------------------------------------------------------- #
# Entrada

def leer_entrada(arg: str, cfg: dict) -> dict:
    # Quita comillas sobrantes, también las curvas que pone el iPhone al escribir (‘ ’ “ ”)
    texto = urllib.parse.unquote((arg or "").strip().strip("'\"‘’“”")).strip().strip("'\"‘’“”").strip()
    p = {
        "tipo": cfg["tipo"], "calidad": str(cfg["calidad"]),
        "compatible": bool(cfg["compatible"]), "formato_audio": cfg["formato_audio"],
        "destino": cfg.get("destino") if cfg.get("destino") in ATAJOS else "compartir",
        "destino_web": False, "lista": False, "prueba": False, "version_web": "",
    }
    if texto.startswith("ASAVER1."):
        crudo = texto[len("ASAVER1."):]
        try:
            datos = json.loads(base64.urlsafe_b64decode(crudo + "=" * (-len(crudo) % 4)).decode("utf-8"))
        except ValueError:
            raise ValueError("La petición ha llegado incompleta. Vuelve a la web de ASaver e inténtalo otra vez.") from None
        p.update({
            "tipo": "audio" if datos.get("t") == "audio" else "video",
            "calidad": str(datos.get("c") or p["calidad"]),
            "compatible": bool(datos.get("m", p["compatible"])),
            "formato_audio": str(datos.get("f") or p["formato_audio"]),
            "lista": bool(datos.get("l")),
            "prueba": bool(datos.get("prueba")),
            "version_web": str(datos.get("v") or ""),
        })
        if datos.get("d") in ATAJOS:
            p["destino"] = datos["d"]
            p["destino_web"] = True
        candidatos = datos.get("us") if isinstance(datos.get("us"), list) else [datos.get("u")]
    else:  # texto compartido: todos los enlaces que contenga, también varios seguidos
        candidatos = re.findall(r"https?://\S+", re.sub(r"(?<=\S)(?=https?://)", " ", texto))
    urls = []
    for u in candidatos:
        u = str(u or "").strip().rstrip(").,;'\"»”’")
        if re.match(r"^https?://\S+$", u) and u not in urls:
            urls.append(u)
    p["urls"] = urls[:MAX_ENLACES]
    if not p["urls"] and not p["prueba"]:
        raise ValueError("No he recibido ningún enlace. Usa la web de ASaver o comparte un enlace con el atajo «ASaver».")
    if p["calidad"] not in CALIDADES:
        p["calidad"] = "max"
    if p["formato_audio"] not in FORMATOS_AUDIO:
        p["formato_audio"] = "m4a"
    return p


# --------------------------------------------------------------------------- #
# Nombres de archivo

# yt-dlp cambia los signos no permitidos por otros parecidos de ancho completo (？ ： ｜ …)
_SIGNOS = str.maketrans({
    "？": "", "＊": "", "＜": "", "＞": "", "＂": "'", "｜": "-", "⧸": "-", "⧹": "-", "／": "-",
    "?": "", "*": "", "<": "", ">": "", '"': "'", "|": "-", "/": "-", "\\": "-",
    "“": "'", "”": "'", "„": "'", "«": "'", "»": "'", "‘": "'", "’": "'", "´": "'", "`": "'",
    "–": "-", "—": "-", "―": "-", "−": "-", "…": "...", "•": "-", "·": "-", "×": "x",
})
_LETRAS = str.maketrans({
    "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ø": "o", "Ø": "O", "ł": "l", "Ł": "L",
    "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th", "ı": "i", "ª": "a", "º": "o",
})


def nombre_para_ios(titulo: str, sin_tildes: bool = False, reserva: str = "ASaver") -> str:
    """Nombre de archivo que iOS sabe entregar a otra app.

    Python crea los archivos con la tilde dentro de la letra («ó» en un solo carácter) y iOS falla al
    abrir o compartir esos archivos desde otra app: https://developer.apple.com/forums/thread/817449
    Con la tilde separada de la letra (forma NFD) funciona y se ve igual. Para Lark Player se quitan
    del todo; el título con sus tildes va dentro del archivo, en las etiquetas."""
    t = re.sub(r"\s*[:：]\s+", " - ", titulo or "").replace(":", "-").replace("：", "-").translate(_SIGNOS)
    t = "".join(c if c not in "\t\n\r\u00a0" else " " for c in t)
    t = "".join(c for c in t if unicodedata.category(c) not in {"Cc", "Cf", "Cs", "Co", "Cn", "So", "Sk", "Me"}
                and not "\ufe00" <= c <= "\ufe0f")  # emojis, símbolos y caracteres invisibles
    if sin_tildes:
        t = t.translate(_LETRAS)
    t = unicodedata.normalize("NFD", t)
    if sin_tildes:  # «Fanfarrón» → «Fanfarron»; japonés, cirílico, árabe… se dejan como están
        limpio: list[str] = []
        for c in t:
            if unicodedata.combining(c) and limpio and limpio[-1].isascii():
                continue
            if c in "#%¿¡" or not (c.isascii() or unicodedata.category(c)[0] in "LMN"):
                continue
            limpio.append(c)
        t = "".join(limpio)
    t = re.sub(r"\s+", " ", t).strip(" .-_")[:100]
    while len(t.encode("utf-8")) > 180:
        t = t[:-1]
    return t.strip(" .-_") or reserva


def _libre(base: str, ext: str) -> str:
    """Nombre sin usar en Descargas: «canción.mp3», «canción (2).mp3»…"""
    nombre, n = base + ext, 2
    while os.path.exists(os.path.join(DESCARGAS, nombre)):
        nombre, n = f"{base} ({n}){ext}", n + 1
    return nombre


# --------------------------------------------------------------------------- #
# Descarga

def opciones(p: dict, carpeta: str) -> dict:
    o = {
        "windowsfilenames": True,
        "noplaylist": not p["lista"],
        "concurrent_fragment_downloads": 4,
        "progress_delta": 0.5,  # menos líneas de progreso: el terminal de a-Shell no frena la descarga
        "retries": 5,
        "fragment_retries": 10,
        "socket_timeout": 30,
        "updatetime": False,    # fecha de hoy, no la de publicación: así sale la última en Fotos
        "cachedir": CACHE,
        # El número solo aparece si de verdad hay una lista (antes salía «NA - …» en un enlace suelto)
        "outtmpl": os.path.join(carpeta, "%(playlist_index&{:03d}@@|)s%(title).110B.%(ext)s"),
    }
    pps: list[dict] = []
    if p["tipo"] == "audio":
        fmt = p["formato_audio"]
        # M4A: YouTube ya lo ofrece (formato 140). Se guarda tal cual, sin recodificar.
        o["format"] = "bestaudio[ext=m4a][format_id^=140]/bestaudio/best" if fmt == "m4a" else "bestaudio/best"
        pps.append({"key": "FFmpegExtractAudio",
                    "preferredcodec": "best" if fmt == "original" else fmt,
                    "preferredquality": "0"})
        pps.append({"key": "FFmpegMetadata", "add_metadata": True})
        if fmt in {"mp3", "m4a"}:
            o["writethumbnail"] = True
            pps.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"})
            pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
    else:
        cal = p["calidad"]
        o["format"] = "bv*+ba/b" if cal == "max" else f"bv*[height<={cal}]+ba/b[height<={cal}]/bv*+ba/b"
        if p["compatible"]:
            # H.264 + AAC en MP4: se reproduce en el iPhone y se puede guardar en Fotos.
            o["format_sort"] = ["vcodec:h264", "res", "acodec:aac"]
            o["merge_output_format"] = "mp4"
        else:
            o["merge_output_format"] = "mp4/mkv"
        pps.append({"key": "FFmpegMetadata", "add_metadata": True})
    o["postprocessors"] = pps
    return o


def crear_motor(p: dict):
    """Un solo yt-dlp para toda la tanda: aprovecha las conexiones y lo ya resuelto de YouTube."""
    import yt_dlp  # se importa aquí: así una actualización recién instalada se usa al momento

    class Motor(yt_dlp.YoutubeDL):
        es_lista = False
        errores = 0
        ultimo_error = ""

        def empezar(self, url: str) -> None:
            self.es_lista, self.errores, self.ultimo_error = False, 0, ""
            self.params["ignoreerrors"] = False
            self.params["playlistend"] = MAX_MIX if p["lista"] and re.search(r"[?&]list=RD", url) else None

        def process_ie_result(self, ie_result, *args, **kwargs):
            if isinstance(ie_result, dict) and ie_result.get("_type") in ("playlist", "multi_video"):
                self.es_lista = True
                self.params["ignoreerrors"] = True  # un vídeo borrado o privado no corta la lista
            return super().process_ie_result(ie_result, *args, **kwargs)

        def report_error(self, message, *args, **kwargs):
            self.errores += 1
            self.ultimo_error = str(message)
            return super().report_error(message, *args, **kwargs)

    return Motor(opciones(p, TEMPORAL))


def _partes(archivo: str) -> tuple[str, str, str]:
    """«001@@Título.mp3» → («001», «Título», «.mp3»)"""
    m = re.match(r"^(\d{3,})@@(.*)$", archivo, re.S)
    base, ext = os.path.splitext(m.group(2) if m else archivo)
    return (m.group(1) if m else ""), base, ext.lower()


def descargar(motor, p: dict, url: str, seguir: bool = False) -> dict:
    """Descarga un enlace y lo deja en Descargas. Devuelve {archivo, titulo, destino}.
    Con «seguir» aprovecha lo que ya se había bajado antes de un corte."""
    if not seguir:
        shutil.rmtree(TEMPORAL, ignore_errors=True)
    os.makedirs(TEMPORAL, exist_ok=True)
    motor.empezar(url)
    info = motor.extract_info(url, download=True) or {}
    archivos = sorted(f for f in os.listdir(TEMPORAL) if not f.lower().endswith(AUXILIARES))
    if motor.es_lista and motor.errores:  # restos de los elementos que han fallado a medias
        archivos = [f for f in archivos if not re.search(r"\.f\d[\w-]*\.\w{2,4}$", f)]
    if p["tipo"] == "audio" and p["formato_audio"] != "original":
        archivos = [f for f in archivos if f.lower().endswith("." + p["formato_audio"])]
    if not archivos:
        raise RuntimeError(motor.ultimo_error or "No se generó ningún archivo.")
    if motor.es_lista and motor.errores:
        print(f"  ({motor.errores} de la lista no se han podido descargar; sigo con el resto.)")

    reserva = "audio" if p["tipo"] == "audio" else "video"
    if len(archivos) == 1:
        origen = os.path.join(TEMPORAL, archivos[0])
        _, titulo, ext = _partes(archivos[0])
    else:  # lista de reproducción o publicación con varios vídeos: todo en un ZIP
        titulo, ext = info.get("title") or "ASaver", ".zip"
        origen = os.path.join(TEMPORAL, "lista.zip")
        with zipfile.ZipFile(origen, "w", zipfile.ZIP_STORED) as z:
            for f in archivos:
                indice, base, e = _partes(f)
                dentro = unicodedata.normalize("NFC", nombre_para_ios(base, False, reserva))
                z.write(os.path.join(TEMPORAL, f), (f"{indice} - " if indice else "") + dentro + e)
                os.remove(os.path.join(TEMPORAL, f))  # no ocupa el doble mientras se crea
    destino = "lark" if p["destino"] == "lark" and ext in EXT_LARK else "compartir"
    nombre = _libre(nombre_para_ios(titulo, destino == "lark", reserva), ext)
    shutil.move(origen, os.path.join(DESCARGAS, nombre))
    os.utime(os.path.join(DESCARGAS, nombre))
    return {"archivo": nombre, "titulo": titulo, "destino": destino}


def diagnostico(e: BaseException) -> tuple[str, str]:
    """Explicación para la persona y remedio: «nada», «repetir» (corte de red) o «actualizar»."""
    txt = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "").strip()
    bajo = re.sub(r"https?://\S+", "", txt).lower()  # sin direcciones: no deben confundir la búsqueda

    def hay(*frases: str) -> bool:
        return any(f in bajo for f in frases)

    http = re.search(r"http error (\d{3})", bajo)
    codigo = int(http.group(1)) if http else 0
    if hay("unsupported url", "no video formats found", "there is no video", "no video could be found", "no media found"):
        return "Esta página no es compatible o no contiene vídeo ni audio.", "nada"
    if hay("drm"):
        return "Este contenido tiene protección DRM (Netflix, Spotify…) y no se puede descargar.", "nada"
    if hay("no space left"):
        return "No queda espacio en el iPhone. Libera un poco y vuelve a intentarlo.", "nada"
    if hay("not a bot"):
        return ("YouTube pide demostrar que no eres un robot. Espera unos minutos o cambia de red "
                "(de Wi-Fi a datos móviles) y prueba otra vez."), "actualizar"
    if codigo in (404, 410) or hay("has been removed", "does not exist", "no longer available", "been terminated"):
        return "Ese contenido ya no existe o el enlace está mal copiado.", "nada"
    if hay("rate-limit reached or login required"):
        return "La plataforma limita las descargas o pide iniciar sesión. Espera unos minutos y prueba otra vez.", "nada"
    if codigo == 429 or hay("too many requests", "rate-limit"):
        return "La plataforma está limitando las descargas. Espera unos minutos y prueba otra vez.", "nada"
    if hay("sign in", "log in", "login", "private", "cookies", "members-only"):
        return "La plataforma exige iniciar sesión para este contenido (privado, de pago o con restricción de edad).", "nada"
    if codigo >= 500:
        return f"La web tiene problemas ahora mismo (error {codigo}). Prueba dentro de un rato.", "repetir"
    if hay("timed out", "timeout", "name resolution", "getaddrinfo", "nodename nor servname", "network is unreachable",
           "network is down", "no route to host", "connection reset", "connection refused", "connection aborted",
           "not connected", "remote end closed", "unable to connect"):
        return "No hay conexión con la web. Comprueba que el iPhone tiene internet y vuelve a intentarlo.", "repetir"
    if hay("ffmpeg not found", "ffmpeg is not installed", "ffprobe and ffmpeg not found"):
        return "Falta ffmpeg. Asegúrate de usar a-Shell o a-Shell mini, que lo incluyen.", "nada"
    if codigo == 403:
        return "La plataforma ha rechazado la descarga (error 403). Suele arreglarse en unas horas, cuando se actualiza el motor.", "actualizar"
    if hay("unable to download webpage"):
        return "No se ha podido abrir esa página. " + txt[:200], "actualizar"
    return txt[:300] or "Error desconocido", "actualizar"


# --------------------------------------------------------------------------- #
# Carpeta Descargas

def clave_de(p: dict, url: str) -> str:
    detalle = p["formato_audio"] if p["tipo"] == "audio" else f"{p['calidad']}/{int(p['compatible'])}"
    return f"{p['tipo']}/{detalle}/{int(p['lista'])}/{url}"


def limpiar(cfg: dict, p: dict) -> tuple[list, dict]:
    """Deja la carpeta al día antes de empezar, sin depender del atajo ni de sus permisos:
      · lo que ya se abrió en Lark Player se borra (Lark guarda su propia copia);
      · lo enviado al menú Compartir caduca a los días indicados en config.json.
    Devuelve el registro y lo que se puede volver a abrir sin descargarlo: {clave: entrega}."""
    primera_vez = not os.path.exists(REGISTRO)
    registro = _leer_json(REGISTRO, [])
    registro = [e for e in registro if isinstance(e, dict) and e.get("archivo")] if isinstance(registro, list) else []
    claves = {clave_de(p, u) for u in p["urls"]}
    ahora, quedan, aprovechar = time.time(), [], {}
    for e in registro:
        ruta = os.path.join(DESCARGAS, os.path.basename(e["archivo"]))
        if not os.path.isfile(ruta):
            continue
        if e.get("clave") in claves and ahora - float(e.get("hora") or 0) < REPETIR:
            aprovechar[e["clave"]] = e
        elif e.get("destino") == "lark":
            _borrar(ruta)
            continue
        quedan.append(e)
    limite = ahora - 86400 * float(cfg.get("dias_conservar") or 3)
    for f in os.listdir(DESCARGAS):
        ruta = os.path.join(DESCARGAS, f)
        try:
            # La primera vez con este motor se retira lo que el atajo de Lark dejó sin borrar
            if os.path.isfile(ruta) and ((primera_vez and p["destino"] == "lark") or os.path.getmtime(ruta) < limite):
                os.remove(ruta)
        except OSError:
            pass
    try:
        os.rmdir(os.path.join(CASA, "Para Lark"))  # carpeta de una versión anterior; solo si está vacía
    except OSError:
        pass
    shutil.rmtree(TEMPORAL, ignore_errors=True)
    return quedan, aprovechar


def reutilizar(entrega: dict, destino: str) -> dict:
    """La misma descarga, hecha hace un momento: se vuelve a abrir (con el nombre que pide su destino)."""
    base, ext = os.path.splitext(entrega["archivo"])
    nuevo = "lark" if destino == "lark" and ext in EXT_LARK else "compartir"
    if nuevo != entrega.get("destino"):
        nombre = nombre_para_ios(entrega.get("titulo") or base, nuevo == "lark")
        if nombre != base:
            nombre = _libre(nombre, ext)
            os.replace(os.path.join(DESCARGAS, entrega["archivo"]), os.path.join(DESCARGAS, nombre))
            entrega["archivo"] = nombre
    entrega["destino"], entrega["hora"] = nuevo, time.time()
    return entrega


# --------------------------------------------------------------------------- #
# Entrega a los atajos

def abrir_atajo(destino: str, archivos: list) -> None:
    url = ("shortcuts://run-shortcut?name=" + urllib.parse.quote(ATAJOS[destino])
           + "&input=text&text=" + urllib.parse.quote("\n".join(archivos), safe=""))
    if os.environ.get("ASAVER_SIN_ATAJOS"):  # pruebas fuera del iPhone
        print("ATAJO:", url)
        return
    sys.stdout.flush()
    os.system("open '" + url + "'")


def entregar(hechos: list) -> None:
    lark = [h["archivo"] for h in hechos if h["destino"] == "lark"]
    resto = [h["archivo"] for h in hechos if h["destino"] != "lark"]
    if lark:
        if resto:  # Lark Player no abre ZIP, OPUS ni MKV
            print("  Lark Player no abre este formato; lo tienes en a-Shell › ASaver › Descargas: " + ", ".join(resto))
        print("  Abriendo Lark Player…")
        abrir_atajo("lark", lark)
    else:
        print("  Abriendo el menú Compartir…")
        abrir_atajo("compartir", resto)


def prueba() -> str:
    """Comprueba la instalación y deja un archivo de prueba para el atajo «ASaver Guardar»."""
    lineas = [f"ASaver para iPhone {VERSION}", time.strftime("%d/%m/%Y %H:%M"), ""]
    try:
        import yt_dlp
        lineas.append("✓ Motor yt-dlp " + yt_dlp.version.__version__)
        try:
            from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor
            lineas.append("✓ ffmpeg" if FFmpegPostProcessor().available else "✗ ffmpeg no encontrado")
        except Exception as e:  # noqa: BLE001
            lineas.append(f"? ffmpeg: {e}")
    except ImportError:
        lineas.append("✗ yt-dlp no está instalado: vuelve a pegar el comando de instalación")
    v = _version(COMPLEMENTO)
    lineas.append("✓ Complemento de YouTube para iPhone " + v if v
                  else f"✗ Falta el complemento de YouTube ({COMPLEMENTO})")
    lineas += ["", "Si estás viendo este archivo en el menú Compartir, todo funciona. ¡Ya puedes descargar!"]
    nombre = "ASaver-prueba.txt"
    with open(os.path.join(DESCARGAS, nombre), "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")
    print("\n".join(lineas))
    return nombre


# --------------------------------------------------------------------------- #

def main() -> int:
    _asegurar_sitio_usuario()
    os.makedirs(DESCARGAS, exist_ok=True)
    cfg = cargar_config()
    argumentos = [a for a in sys.argv[1:] if a != "--reiniciado"]
    print(f"ASaver para iPhone {VERSION}")
    try:
        p = leer_entrada(argumentos[0] if argumentos else "", cfg)
    except Exception as e:  # noqa: BLE001
        print("\n✖", e)
        return 1
    seguido = ponerse_al_dia(p, cfg)
    if seguido is not None:
        return seguido
    if p["prueba"]:
        paso("Comprobando la instalación…")
        abrir_atajo("compartir", [prueba()])
        return 0
    if p["destino_web"] and p["destino"] != cfg.get("destino"):
        # Lo que elijas en la web se usa también al compartir un enlace directamente con «ASaver»
        cfg["destino"] = p["destino"]
        guardar_config(cfg)

    registro, aprovechar = limpiar(cfg, p)
    _guardar_json(REGISTRO, registro)
    if any(clave_de(p, u) not in aprovechar for u in p["urls"]):
        revision = preparar_motor(cfg)
    else:
        revision = None

    que = "el audio" if p["tipo"] == "audio" else "el vídeo"
    total = len(p["urls"])
    motor, actualizado, repetido = None, False, False
    hechos: list[dict] = []
    fallidos: list[tuple] = []
    for i, url in enumerate(p["urls"], 1):  # varios enlaces: uno tras otro, con las mismas opciones
        cuenta = f"[{i}/{total}] " if total > 1 else ""
        clave = clave_de(p, url)
        if clave in aprovechar:
            paso(cuenta + "Ya estaba descargado: lo abro otra vez.")
            hechos.append(reutilizar(aprovechar[clave], p["destino"]))
            continue
        paso(cuenta + f"Descargando {que} en la mejor calidad: {url}")
        seguir = False
        while True:
            try:
                motor = motor or crear_motor(p)
                hecho = descargar(motor, p, url, seguir)
                hecho.update(clave=clave, hora=time.time())
                hechos.append(hecho)
                registro.append(hecho)
                break
            except Exception as e:  # noqa: BLE001
                mensaje, remedio = diagnostico(e)
                if remedio == "repetir" and not repetido:
                    repetido = seguir = True
                    paso("Parece un corte de conexión. Lo intento otra vez…")
                    time.sleep(2)
                    continue
                if remedio == "actualizar" and not actualizado and not os.environ.get("ASAVER_SIN_ACTUALIZAR"):
                    actualizado, seguir = True, False  # como mucho una vez por tanda
                    paso("Ha fallado. Compruebo si hay una versión nueva del motor…")
                    if actualizar(cfg):
                        motor = None
                    continue
                print("\n✖ " + mensaje)
                if total == 1 and type(e).__name__ not in ("DownloadError", "RuntimeError"):
                    traceback.print_exc()
                fallidos.append((url, mensaje))
                break

    shutil.rmtree(TEMPORAL, ignore_errors=True)
    _guardar_json(REGISTRO, registro)  # antes de abrir el atajo: después iOS puede parar a-Shell
    if revision:
        revision.anotar(cfg)
    if motor:
        try:
            motor.close()
        except Exception:  # noqa: BLE001
            pass
    if not hechos:
        return 1
    if fallidos:
        paso(f"Descargados {len(hechos)} de {total}. Han fallado:")
        for url, mensaje in fallidos:
            print(f"  · {url}\n    {mensaje}")
        if not os.environ.get("ASAVER_SIN_ATAJOS"):
            print("  (Sigo en 4 segundos…)", flush=True)
            time.sleep(4)  # tiempo para leer qué ha fallado antes de cambiar de app
    else:
        paso("¡Listo! " + (hechos[0]["archivo"] if len(hechos) == 1 else f"{len(hechos)} archivos"))
    entregar(hechos)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nCancelado.")
        sys.exit(130)
