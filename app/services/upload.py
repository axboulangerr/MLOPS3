"""Ajout d'un lot depuis le front : archive zip → dossier `lotN/` dans app/data.

Le dossier est d'abord extrait sous un nom caché puis renommé d'un coup : le watcher Airflow
ne voit jamais un lot à moitié copié, et le déclenche comme un dépôt manuel.

Sécurité : seuls les fichiers image (png/jpg) et `labels.csv` sont gardés, à plat (le chemin
dans l'archive est ignoré, donc pas de `../`) ; taille totale et nombre de fichiers bornés ;
chaque image est vérifiée avec Pillow.
"""
from __future__ import annotations

import io
import re
import shutil
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from PIL import Image

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.lots import IMAGE_EXTENSIONS, list_lot_dirs

log = get_logger(__name__)

MAX_FILES = 5000
MAX_UNCOMPRESSED = 1024 * 1024 * 1024  # 1 Go


class UploadError(ValueError):
    """Archive refusée (message affiché tel quel dans le front)."""


def _lot_name_from(zf: zipfile.ZipFile, filename: str | None, s: Settings) -> str | None:
    """Nom de lot proposé par l'archive : dossier racine unique `lotN/`, sinon nom du zip `lotN.zip`."""
    pattern = re.compile(rf"^{re.escape(s.lot_prefix)}\d+$")
    tops = {PurePosixPath(n).parts[0] for n in zf.namelist()
            if not n.startswith("__MACOSX") and len(PurePosixPath(n).parts) > 1}
    if len(tops) == 1 and pattern.match(next(iter(tops))):
        return next(iter(tops))
    stem = PurePosixPath(filename or "").stem
    return stem if pattern.match(stem) else None


def next_lot_name(s: Settings) -> str:
    nums = [int(m.group(1)) for p in list_lot_dirs(s) if (m := re.search(r"(\d+)$", p.name))]
    return f"{s.lot_prefix}{max(nums, default=-1) + 1}"


def import_lot_zip(raw: bytes, filename: str | None = None, settings: Settings | None = None) -> dict:
    s = settings or get_settings()
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as e:
        raise UploadError("Le fichier n'est pas une archive zip valide.") from e

    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > MAX_FILES:
            raise UploadError(f"Archive trop grande : plus de {MAX_FILES} fichiers.")
        if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
            raise UploadError("Archive trop volumineuse une fois décompressée (1 Go max).")

        lot = _lot_name_from(zf, filename, s) or next_lot_name(s)
        target = s.data_dir / lot
        if target.exists():
            raise UploadError(f"Le lot {lot} existe déjà. Renommez l'archive ou son dossier.")

        keep: dict[str, zipfile.ZipInfo] = {}
        for info in infos:
            path = PurePosixPath(info.filename)
            name = path.name
            if path.parts[0] == "__MACOSX" or name.startswith("."):
                continue
            if Path(name).suffix.lower() in IMAGE_EXTENSIONS or name == s.labels_filename:
                if name in keep:
                    raise UploadError(f"Deux fichiers portent le même nom dans l'archive : {name}")
                keep[name] = info
        n_images = sum(1 for n in keep if n != s.labels_filename)
        if not n_images:
            raise UploadError("Aucune image (png, jpg) trouvée dans l'archive.")

        s.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = s.data_dir / f".upload-{uuid.uuid4().hex[:8]}"
        tmp.mkdir()
        try:
            for name, info in keep.items():
                data = zf.read(info)
                if name != s.labels_filename:
                    try:
                        Image.open(io.BytesIO(data)).verify()
                    except Exception as e:  # noqa: BLE001 — image illisible, on refuse tout le lot
                        raise UploadError(f"Image illisible : {name}") from e
                (tmp / name).write_bytes(data)
            # Pas de labels.csv dans l'archive : on dépose le gabarit avant le renommage, pour que
            # le lot arrive complet. Écrit après coup, il changerait l'empreinte et relancerait la
            # pipeline une deuxième fois pour rien.
            if s.labels_filename not in keep:
                from app.services.annotation import ensure_labels_template

                ensure_labels_template(tmp, s)
            if target.exists():  # créé entre-temps
                raise UploadError(f"Le lot {lot} existe déjà.")
            tmp.rename(target)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise

    has_labels = s.labels_filename in keep
    log.info("lot %s ajouté depuis le front : %d images%s", lot, n_images, " + labels" if has_labels else "")
    return {"lot": lot, "n_images": n_images, "has_labels": has_labels,
            "stable_seconds": s.lot_stable_seconds}
