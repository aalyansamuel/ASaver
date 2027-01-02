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
  · «ASaver Onda»: abre Onda, que recoge la canción de la carpeta de Dropbox donde la deja ASaver.
  · «ASaver <nombre>»: lo mismo que el de Lark Player, con cualquier otra app añadida en la web.
"""

from __future__ import annotations

import base64
import gzip
import http.client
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
import urllib.error
import urllib.parse
import urllib.request
import zipfile

VERSION = "1.8"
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
DROPBOX = os.path.join(CASA, ".dropbox.json")  # permiso para dejar canciones en Dropbox; es personal: no se comparte
CACHE = os.path.join(os.path.expanduser("~"), "Library", "Caches", "yt-dlp")  # ~/.cache no se puede escribir en iOS
# Destino → atajo que recibe los archivos. Las apps añadidas en la web son «app:Nombre» → «ASaver Nombre»
ATAJOS = {"compartir": "ASaver Guardar", "lark": "ASaver Lark", "onda": "ASaver Onda"}
COMPLEMENTO = "yt-dlp-apple-webkit-jsi"  # resuelve los retos de YouTube con el WebKit del iPhone
PAQUETES = f"yt-dlp yt-dlp-ejs {COMPLEMENTO} mutagen certifi"
CALIDADES = {"max", "2160", "1440", "1080", "720", "480", "360"}
FORMATOS_AUDIO = {"mp3", "m4a", "opus", "flac", "wav", "original"}
EXT_LARK = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".mp4", ".m4v", ".mov"}  # lo demás va al menú Compartir
EXT_ONDA = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".aif", ".aiff"}
AUXILIARES = (".part", ".ytdl", ".temp", ".jpg", ".jpeg", ".webp", ".png")

DEFECTO = {
    # Opciones al compartir un enlace directamente con el atajo (sin pasar por la web)
    "tipo": "video",
    "calidad": "max",
    "compatible": True,      # MP4 H.264: se ve en Fotos y en cualquier app del iPhone
    "formato_audio": "m4a",
    "destino": "compartir",  # «compartir», «lark», «onda» o «app:Nombre»; la última opción elegida en la web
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

def destino_valido(d) -> str:
    """«compartir», «lark», «onda» o «app:Nombre»; cadena vacía si no es ninguno."""
    d = str(d or "")
    return d if d in ATAJOS or re.fullmatch(r"app:[^\s'\"/\\][^\n\r'\"/\\]{0,39}", d) else ""


def leer_entrada(arg: str, cfg: dict) -> dict:
    # Quita comillas sobrantes, también las curvas que pone el iPhone al escribir (‘ ’ “ ”)
    texto = urllib.parse.unquote((arg or "").strip().strip("'\"‘’“”")).strip().strip("'\"‘’“”").strip()
    p = {
        "tipo": cfg["tipo"], "calidad": str(cfg["calidad"]),
        "compatible": bool(cfg["compatible"]), "formato_audio": cfg["formato_audio"],
        "destino": destino_valido(cfg.get("destino")) or "compartir",
        "destino_web": False, "lista": False, "prueba": False, "version_web": "", "dropbox": None,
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
            "dropbox": datos.get("dropbox") if isinstance(datos.get("dropbox"), dict) else None,
        })
        if destino_valido(datos.get("d")):
            p["destino"] = datos["d"]
            p["destino_web"] = True
        candidatos = datos.get("us") if isinstance(datos.get("us"), list) else [datos.get("u")]
    else:  # texto compartido: todos los enlaces que contenga, también varios seguidos
        candidatos = re.findall(r"https?://\S+", re.sub(r"(?<=\S)(?=https?://)", " ", texto))
        if p["destino"] == "onda":  # Onda es solo de música
            p["tipo"] = "audio"
    urls = []
    for u in candidatos:
        u = str(u or "").strip().rstrip(").,;'\"»”’")
        if re.match(r"^https?://\S+$", u) and u not in urls:
            urls.append(u)
    p["urls"] = urls[:MAX_ENLACES]
    if not p["urls"] and not p["prueba"] and not p["dropbox"]:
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


def destino_real(destino: str, ext: str) -> str:
    """El destino pedido o, si esa app no abre el formato, el menú Compartir."""
    vale = ext in EXT_LARK if destino == "lark" else ext in EXT_ONDA if destino == "onda" else ext != ".zip"
    return destino if vale else "compartir"


def nombre_para(destino: str, titulo: str, reserva: str = "ASaver") -> str:
    """Sin tildes si el archivo se abre en otra app; con ellas en el menú Compartir y en Onda."""
    return nombre_para_ios(titulo, destino not in ("compartir", "onda"), reserva)


def descargar(motor, p: dict, url: str, seguir: bool = False) -> list:
    """Descarga un enlace y lo deja en Descargas. Devuelve [{archivo, titulo, destino}…]: uno, o uno por
    canción si es una lista para Onda. Con «seguir» aprovecha lo que ya se había bajado antes de un corte."""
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

    def dejar(origen: str, titulo: str, ext: str) -> dict:
        destino = destino_real(p["destino"], ext)
        nombre = _libre(nombre_para(destino, titulo, reserva), ext)
        shutil.move(origen, os.path.join(DESCARGAS, nombre))
        os.utime(os.path.join(DESCARGAS, nombre))
        return {"archivo": nombre, "titulo": titulo, "destino": destino}

    if len(archivos) == 1 or (p["destino"] == "onda" and p["tipo"] == "audio"):
        return [dejar(os.path.join(TEMPORAL, f), *_partes(f)[1:]) for f in archivos]

    # Lista de reproducción o publicación con varios vídeos: todo en un ZIP
    origen = os.path.join(TEMPORAL, "lista.zip")
    with zipfile.ZipFile(origen, "w", zipfile.ZIP_STORED) as z:
        for f in archivos:
            indice, base, e = _partes(f)
            dentro = unicodedata.normalize("NFC", nombre_para_ios(base, False, reserva))
            z.write(os.path.join(TEMPORAL, f), (f"{indice} - " if indice else "") + dentro + e)
            os.remove(os.path.join(TEMPORAL, f))  # no ocupa el doble mientras se crea
    return [dejar(origen, info.get("title") or "ASaver", ".zip")]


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
      · lo enviado a Onda se borró al subirlo;
      · lo enviado al menú Compartir o a otra app caduca a los días indicados en config.json.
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
    nuevo = destino_real(destino, ext)
    if nuevo != entrega.get("destino"):
        nombre = nombre_para(nuevo, entrega.get("titulo") or base)
        if nombre != base:
            nombre = _libre(nombre, ext)
            os.replace(os.path.join(DESCARGAS, entrega["archivo"]), os.path.join(DESCARGAS, nombre))
            entrega["archivo"] = nombre
    entrega["destino"], entrega["hora"] = nuevo, time.time()
    return entrega


# --------------------------------------------------------------------------- #
# Onda, a través de Dropbox
#
# Onda es una web instalada, y en el iPhone una web no puede recibir archivos de otra app. Lo que sí hace
# es mirar una carpeta de Dropbox cada vez que se abre: ASaver deja ahí la canción y después abre Onda.

DBX_API = os.environ.get("ASAVER_DROPBOX") or "https://api.dropboxapi.com"  # la variable es para las pruebas
DBX_SUBIDA = os.environ.get("ASAVER_DROPBOX") or "https://content.dropboxapi.com"
TROZO = 100 * 1024 * 1024  # Dropbox admite 150 MB por petición; lo que pase de aquí va por partes
ESPERA_ONDA = 32           # Onda no vuelve a mirar Dropbox hasta que pasan 30 s de la última vez


class ErrorDropbox(Exception):
    """Fallo explicado para la persona; «codigo» y «resumen» son lo que ha respondido Dropbox."""

    def __init__(self, mensaje: str, codigo: int = 0, resumen: str = ""):
        super().__init__(mensaje)
        self.codigo, self.resumen = codigo, resumen


class _Trozo:
    """Parte de un archivo que se lee a medida que se envía, con el avance en pantalla."""

    def __init__(self, ruta: str, desde: int, largo: int, total: int):
        self.f = open(ruta, "rb")
        self.f.seek(desde)
        self.queda, self.hecho, self.total, self.visto = largo, desde, max(total, 1), -1

    def read(self, n: int = -1) -> bytes:
        datos = self.f.read(self.queda if n is None or n < 0 else min(n, self.queda))
        self.queda -= len(datos)
        self.hecho += len(datos)
        if not datos:
            self.f.close()
        elif self.hecho * 20 // self.total != self.visto:  # cada 5 %
            self.visto = self.hecho * 20 // self.total
            print(f"\r  Subiendo… {self.hecho * 100 // self.total} %", end="", flush=True)
        return datos


def _dbx_http(url: str, cuerpo, cabeceras: dict) -> dict:
    """Petición a Dropbox. Si se corta la red o pide esperar, la repite; «cuerpo» es una función que
    devuelve los datos, para que cada intento empiece desde el principio."""
    for intento in range(4):
        try:
            pet = urllib.request.Request(url, data=cuerpo(), headers=cabeceras)
            with urllib.request.urlopen(pet, timeout=60) as r:
                datos = json.loads(r.read().decode("utf-8") or "null")
            return datos if isinstance(datos, dict) else {}
        except urllib.error.HTTPError as e:
            texto = e.read().decode("utf-8", "replace")
            ocupado = e.code == 429 or e.code >= 500
            if ocupado and intento < 3:
                m = re.match(r"\d+", e.headers.get("Retry-After") or "")
                time.sleep(min(int(m.group()) if m else 2 * (intento + 1), 20))
                continue
            raise ErrorDropbox("Dropbox no responde ahora mismo." if ocupado
                               else f"Dropbox ha rechazado la petición ({e.code}).", e.code, texto) from None
        except (OSError, http.client.HTTPException, ValueError):
            if intento == 3:
                raise ErrorDropbox("No hay conexión con Dropbox.") from None
            time.sleep(1.5 * (intento + 1))
    return {}


def _dbx_permiso(datos: dict) -> dict:
    return _dbx_http(DBX_API + "/oauth2/token", lambda: urllib.parse.urlencode(datos).encode(), {})


def _dbx_acceso(con: dict, renovar: bool = False) -> str:
    """Llave temporal (4 horas) que se saca del permiso guardado."""
    if renovar or not con.get("acceso") or time.time() > float(con.get("caduca") or 0):
        try:
            r = _dbx_permiso({"grant_type": "refresh_token", "refresh_token": con["permiso"], "client_id": con["clave"]})
        except ErrorDropbox as e:
            if e.codigo in (400, 401):
                raise ErrorDropbox("Dropbox ha retirado el permiso de ASaver. Vuelve a darlo en la web: "
                                   "Ayuda › Configurar Onda.", e.codigo, e.resumen) from None
            raise
        con.update(acceso=r["access_token"], caduca=time.time() + int(r.get("expires_in") or 14400) - 120)
        _guardar_conexion(con)
    return con["acceso"]


def _guardar_conexion(con: dict) -> None:
    _guardar_json(DROPBOX, con)
    try:
        os.chmod(DROPBOX, 0o600)
    except OSError:
        pass


def _dbx(con: dict, punto: str, arg: dict, cuerpo=None, largo: int = 0) -> dict:
    """Llama a la API: con «cuerpo» sube contenido y sin él es una orden normal."""
    for renovar in (False, True):
        cabeceras = {"Authorization": "Bearer " + _dbx_acceso(con, renovar)}
        if cuerpo:
            cabeceras.update({"Dropbox-API-Arg": json.dumps(arg), "Content-Type": "application/octet-stream",
                              "Content-Length": str(largo)})
        else:
            cabeceras["Content-Type"] = "application/json"
        try:
            return _dbx_http(f"{DBX_SUBIDA if cuerpo else DBX_API}/2/{punto}",
                             cuerpo or (lambda: json.dumps(arg).encode()), cabeceras)
        except ErrorDropbox as e:
            if "missing_scope" in e.resumen:
                raise ErrorDropbox("A tu app de Dropbox le falta el permiso files.content.write: márcalo en "
                                   "Permissions, pulsa Submit y vuelve a conectar.", e.codigo, e.resumen) from None
            if e.codigo == 401 and not renovar:
                continue  # la llave ha caducado antes de tiempo: se pide otra
            if "insufficient_space" in e.resumen:
                raise ErrorDropbox("Tu Dropbox está lleno.", e.codigo, e.resumen) from None
            raise
    return {}


def _carpeta_dropbox(texto) -> str:
    """«Onda» o «Música/Onda Files/» → «/Onda», «/Música/Onda Files»; cadena vacía si es la raíz."""
    partes = unicodedata.normalize("NFC", str(texto or "Onda")).replace("\\", "/").split("/")
    return "".join("/" + x.strip() for x in partes if x.strip())


def _subir(con: dict, ruta: str, nombre: str) -> None:
    total = os.path.getsize(ruta)
    final = {"path": f"{con.get('carpeta') or ''}/{nombre}", "mode": "add", "autorename": True, "mute": True}

    def parte(punto: str, arg: dict, desde: int, largo: int) -> dict:
        return _dbx(con, punto, arg, lambda: _Trozo(ruta, desde, largo, total), largo)

    if total <= TROZO:
        parte("files/upload", final, 0, total)
        return
    sesion = parte("files/upload_session/start", {"close": False}, 0, TROZO)["session_id"]
    desde = TROZO
    while total - desde > TROZO:
        parte("files/upload_session/append_v2", {"cursor": {"session_id": sesion, "offset": desde}, "close": False},
              desde, TROZO)
        desde += TROZO
    parte("files/upload_session/finish", {"cursor": {"session_id": sesion, "offset": desde}, "commit": final},
          desde, total - desde)


def conectar_onda(d: dict, cfg: dict) -> int:
    """Guarda el permiso de Dropbox que llega de la web (código de un solo uso) y prueba el atajo."""
    con = _leer_json(DROPBOX, {})
    con = con if isinstance(con, dict) else {}
    if d.get("fuera"):
        if con.get("permiso"):
            try:
                _dbx_http(DBX_API + "/2/auth/token/revoke", lambda: b"null",
                          {"Authorization": "Bearer " + _dbx_acceso(con), "Content-Type": "application/json"})
            except ErrorDropbox:
                pass  # aunque falle, aquí se olvida
        _borrar(DROPBOX)
        paso("ASaver ya no tiene permiso en tu Dropbox.")
        return 0
    paso("Conectando con Dropbox…")
    codigo = str(d.get("c") or "").strip()
    try:
        if codigo and codigo != con.get("codigo"):
            clave = str(d.get("k") or "").strip()
            try:
                r = _dbx_permiso({"grant_type": "authorization_code", "code": codigo,
                                  "code_verifier": str(d.get("cv") or ""), "client_id": clave})
            except ErrorDropbox as e:
                if "client" in e.resumen or "app" in e.resumen.lower():
                    raise ErrorDropbox("La App key no es correcta. Cópiala de la pestaña Settings de tu app de Dropbox.") from None
                if e.codigo in (400, 401):
                    raise ErrorDropbox("El código no vale o ya se ha usado. En la web, pulsa «Autorizar en Dropbox» "
                                       "otra vez y pega el código nuevo.") from None
                raise
            con = {"clave": clave, "permiso": r["refresh_token"], "acceso": r["access_token"],
                   "caduca": time.time() + int(r.get("expires_in") or 14400) - 120, "codigo": codigo}
        if not con.get("permiso"):
            raise ErrorDropbox("Falta el código de Dropbox. En la web, pulsa «Autorizar en Dropbox» y pégalo.")
        con["carpeta"] = _carpeta_dropbox(d.get("f"))
        if con["carpeta"]:
            try:
                _dbx(con, "files/create_folder_v2", {"path": con["carpeta"], "autorename": False})
            except ErrorDropbox as e:
                if "conflict" not in e.resumen:  # «conflict»: la carpeta ya existe
                    raise
    except ErrorDropbox as e:
        print("\n✖", e)
        return 1
    _guardar_conexion(con)
    print(f"  ✓ Conectado. Las canciones irán a Dropbox › {con['carpeta'].strip('/').replace('/', ' › ') or 'carpeta principal'}.")
    paso("Pruebo el atajo «ASaver Onda»…")
    cfg["onda_abierta"] = 0
    abrir_onda([], cfg)
    return 0


SIN_CONECTAR = "sin conectar"


def enviar_a_onda(hechos: list) -> str:
    """Sube las canciones y borra su copia de Descargas; las que llegan quedan marcadas con «subido».
    Devuelve por qué no han subido todas, o una cadena vacía si han subido."""
    con = _leer_json(DROPBOX, {})
    if not (isinstance(con, dict) and con.get("permiso") and con.get("clave")):
        return SIN_CONECTAR
    paso("Enviando a Onda…")
    for h in hechos:
        ruta = os.path.join(DESCARGAS, h["archivo"])
        try:
            _subir(con, ruta, unicodedata.normalize("NFC", h["archivo"]))
        except ErrorDropbox as e:
            print()
            return str(e)
        _borrar(ruta)
        h["subido"] = True
        print("\r  ✓ " + h["archivo"] + " " * 12)
    return ""


# --------------------------------------------------------------------------- #
# Entrega a los atajos

def _app(destino: str) -> str:
    return {"lark": "Lark Player", "onda": "Onda"}.get(destino) or destino[4:]


def abrir_atajo(destino: str, archivos: list) -> None:
    url = ("shortcuts://run-shortcut?name=" + urllib.parse.quote(ATAJOS.get(destino) or "ASaver " + _app(destino), safe="")
           + "&input=text&text=" + urllib.parse.quote("\n".join(archivos), safe=""))
    if os.environ.get("ASAVER_SIN_ATAJOS"):  # pruebas fuera del iPhone
        print("ATAJO:", url)
        return
    sys.stdout.flush()
    os.system("open '" + url + "'")


def _pausa(segundos: float) -> None:
    """Tiempo para leer un mensaje, o para que otra app esté lista, antes de cambiar de app."""
    sys.stdout.flush()
    if not os.environ.get("ASAVER_SIN_ATAJOS"):
        time.sleep(segundos)


def abrir_onda(archivos: list, cfg: dict) -> None:
    falta = ESPERA_ONDA - (time.time() - float(cfg.get("onda_abierta") or 0))
    if 0 < falta <= ESPERA_ONDA:  # dos descargas muy seguidas: si se abre ya, Onda no miraría Dropbox
        print(f"  Onda mira Dropbox cada medio minuto: espero {int(falta) + 1} s…")
        _pausa(falta)
    cfg["onda_abierta"] = time.time()
    guardar_config(cfg)
    print("  Abriendo Onda…")
    abrir_atajo("onda", archivos)


def entregar(hechos: list, registro: list, cfg: dict) -> None:
    """Abre el atajo del destino elegido. Lo que esa app no admite se queda en Descargas, y se dice."""
    destino = next((h["destino"] for h in hechos if h["destino"] != "compartir"), "compartir")
    listos = [h for h in hechos if h["destino"] == destino]
    resto = [h for h in hechos if h["destino"] != destino]
    motivo = "no abre este formato"
    if destino == "onda":
        fallo = enviar_a_onda(listos)
        registro[:] = [e for e in registro if not e.get("subido")]
        _guardar_json(REGISTRO, registro)
        if fallo == SIN_CONECTAR:
            print("\n  Onda todavía no está conectada con ASaver: esta vez elige tú la canción."
                  "\n  En Onda, toca + › Elegir canciones › a-Shell › ASaver › Descargas."
                  "\n  Para que entre sola: en la web de ASaver, Ayuda › Configurar Onda.")
            _pausa(6)
        elif fallo:
            print("\n✖ " + fallo)
            _pausa(4)
            resto += [h for h in listos if not h.get("subido")]
            listos = [h for h in listos if h.get("subido")]
            motivo = "no ha recibido todo"
            destino = "onda" if listos else "compartir"
    nombres, otros = [h["archivo"] for h in listos], [h["archivo"] for h in resto]
    if destino == "compartir":
        print("  Abriendo el menú Compartir…")
        abrir_atajo(destino, nombres + otros)
        return
    if otros:
        print(f"  {_app(destino)} {motivo}; lo tienes en a-Shell › ASaver › Descargas: " + ", ".join(otros))
    if destino == "onda":
        abrir_onda(nombres, cfg)
    else:
        print(f"  Abriendo {_app(destino)}…")
        abrir_atajo(destino, nombres)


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
    con = _leer_json(DROPBOX, {})
    if isinstance(con, dict) and con.get("permiso"):
        lineas.append("✓ Onda conectada, carpeta de Dropbox: " + (con.get("carpeta") or "/"))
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
    if p["dropbox"]:
        return conectar_onda(p["dropbox"], cfg)
    if p["prueba"]:
        paso("Comprobando la instalación…")
        abrir_atajo("compartir", [prueba()])
        return 0
    if p["destino_web"]:
        # Lo que elijas en la web se usa también al compartir un enlace directamente con «ASaver»
        nuevo = {"destino": p["destino"]}
        if p["tipo"] == "audio":
            nuevo["formato_audio"] = p["formato_audio"]
        if any(cfg.get(k) != v for k, v in nuevo.items()):
            cfg.update(nuevo)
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
                nuevos = descargar(motor, p, url, seguir)
                for h in nuevos:
                    h["hora"] = time.time()
                if len(nuevos) == 1:  # se puede volver a abrir sin descargarlo otra vez
                    nuevos[0]["clave"] = clave
                hechos += nuevos
                registro += nuevos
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
        paso(f"Descargados {total - len(fallidos)} de {total}. Han fallado:")
        for url, mensaje in fallidos:
            print(f"  · {url}\n    {mensaje}")
        print("  (Sigo en 4 segundos…)")
        _pausa(4)
    else:
        paso("¡Listo! " + (hechos[0]["archivo"] if len(hechos) == 1 else f"{len(hechos)} archivos"))
    entregar(hechos, registro, cfg)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nCancelado.")
        sys.exit(130)
