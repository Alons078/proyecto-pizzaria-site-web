"""
Versões leves das fotos do cardápio.

As fotos originais (PNG/JPG) nunca são alteradas: este módulo gera cópias
menores em WebP (ou JPG, para a imagem de compartilhamento) na primeira vez
que alguém pede, e guarda em DATA_DIR/fotos-cache. Apagar essa pasta é seguro:
as cópias são refeitas sozinhas.

Endereço: /foto/<largura>/<arquivo original>.<webp|jpg>
"""

import os
import tempfile
import threading

try:
    from PIL import Image, ImageOps
except Exception:  # pragma: no cover - sem Pillow o site usa as fotos originais
    Image = None
    ImageOps = None

WIDTHS = (320, 640, 1200)
OUTPUTS = {"webp": "WEBP", "jpg": "JPEG"}
SOURCE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
MAX_PIXELS = 40_000_000     # foto maior que isso não é aberta (memória do plano: 512 MB)

# Uma conversão por vez: o servidor tem pouca CPU e memória.
_lock = threading.Lock()


def split_name(requested):
    """'abc.jpg.webp' -> ('abc.jpg', 'webp'); None se o pedido não for válido."""
    source, _, output = requested.rpartition(".")
    if output not in OUTPUTS or not source or "/" in source or "\\" in source or source.startswith("."):
        return None
    if source.rpartition(".")[2].lower() not in SOURCE_EXTENSIONS:
        return None
    return source, output


def light_copy(source_path, cache_dir, width, output):
    """Devolve o caminho da cópia leve, criando-a se preciso. None = não deu."""
    if Image is None or width not in WIDTHS or output not in OUTPUTS:
        return None
    target = os.path.join(cache_dir, str(width), f"{os.path.basename(source_path)}.{output}")
    if _is_fresh(target, source_path):
        return target
    with _lock:
        if _is_fresh(target, source_path):
            return target
        try:
            _convert(source_path, target, width, output)
            return target
        except Exception as exc:  # noqa: BLE001 - foto corrompida não pode derrubar a página
            print(f"AVISO: não foi possível gerar a cópia leve de {os.path.basename(source_path)}: {exc!r}")
            return None


def _is_fresh(target, source_path):
    try:
        return os.path.getmtime(target) >= os.path.getmtime(source_path)
    except OSError:
        return False


def _convert(source_path, target, width, output):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with Image.open(source_path) as image:
        if image.width * image.height > MAX_PIXELS:
            raise ValueError("foto grande demais")
        image.draft("RGB", (width, width))      # JPEG: já abre reduzido, gasta menos memória
        image = ImageOps.exif_transpose(image)
        has_alpha = "A" in image.getbands() or "transparency" in image.info
        image = image.convert("RGBA" if has_alpha else "RGB")
        if image.width > width:
            image = image.resize((width, max(1, round(image.height * width / image.width))), Image.LANCZOS)
        if output == "jpg" and has_alpha:
            flat = Image.new("RGB", image.size, (18, 16, 17))
            flat.paste(image, mask=image.getchannel("A"))
            image = flat
        handle, partial = tempfile.mkstemp(dir=os.path.dirname(target), suffix=".tmp")
        os.close(handle)
        try:
            if output == "webp":
                image.save(partial, "WEBP", quality=78, method=4)
            else:
                image.save(partial, "JPEG", quality=80, optimize=True, progressive=True)
            os.replace(partial, target)
        except BaseException:
            os.unlink(partial)
            raise
