"""Shrink receipt photos uploaded before uploads were shrunk on arrival.

Each photo is replaced by the same JPEG the model gets (app.images.shrink):
a few hundred KB instead of a few MB. The original is gone afterwards, so
take a copy of uploads/ first if you might want it. Safe to re-run: a photo
that is already small enough is left alone.

Usage:
    uv run python scripts/shrink_uploads.py            # shrink everything
    uv run python scripts/shrink_uploads.py --dry-run  # show, don't save

On the server:
    docker compose exec app uv run python scripts/shrink_uploads.py
"""

import sys
import uuid

sys.path.insert(0, ".")

from PIL import Image, UnidentifiedImageError  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.database import SessionLocal, init_db  # noqa: E402
from app.images import MAX_IMAGE_EDGE, release_memory, shrink  # noqa: E402
from app.models import Receipt  # noqa: E402


def _is_small(path) -> bool:
    try:
        with Image.open(path) as img:
            return img.format == "JPEG" and max(img.size) <= MAX_IMAGE_EDGE
    except (UnidentifiedImageError, OSError):
        return True  # not an image we can shrink: leave it be


def main() -> None:
    dry_run = "--dry-run" in sys.argv
    upload_path = get_settings().upload_path
    init_db()

    with SessionLocal() as db:
        receipts = db.scalars(select(Receipt).where(Receipt.image_path.is_not(None))).all()
        before = after = shrunk = 0
        for receipt in receipts:
            path = upload_path / receipt.image_path
            if not path.is_file() or _is_small(path):
                continue
            raw = path.read_bytes()
            small = shrink(raw)
            release_memory()
            if small is None or len(small) >= len(raw):
                continue
            print(f"  #{receipt.id} {receipt.image_path}: {len(raw) // 1024} KB → {len(small) // 1024} KB")
            before += len(raw)
            after += len(small)
            shrunk += 1
            if dry_run:
                continue
            # A new name: the old one may not end in .jpg, and the browser may
            # still hold the old picture under it.
            dest = upload_path / f"{uuid.uuid4().hex}.jpg"
            dest.write_bytes(small)
            receipt.image_path = dest.name
            db.commit()
            path.unlink()

        verb = "Would shrink" if dry_run else "Shrank"
        print(f"{verb} {shrunk} photos: {before / 2**20:.1f} MB → {after / 2**20:.1f} MB.")


if __name__ == "__main__":
    main()
