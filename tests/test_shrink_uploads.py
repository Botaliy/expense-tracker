import importlib.util
import sys
from pathlib import Path

from PIL import Image

from app.config import get_settings
from app import database
from app.images import MAX_IMAGE_EDGE
from app.models import Receipt, ReceiptStatus

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "shrink_uploads.py"


def _run(monkeypatch, *args: str) -> None:
    spec = importlib.util.spec_from_file_location("shrink_uploads", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(sys, "argv", ["shrink_uploads.py", *args])
    module.main()


def _receipt_with_photo(name: str, size: tuple[int, int]) -> int:
    Image.new("RGB", size, "white").save(get_settings().upload_path / name)
    with database.SessionLocal() as db:
        receipt = Receipt(image_path=name, status=ReceiptStatus.PROCESSED)
        db.add(receipt)
        db.commit()
        return receipt.id


def test_old_photo_is_replaced_by_a_shrunk_jpeg(client, monkeypatch):
    receipt_id = _receipt_with_photo("old.png", (4032, 3024))

    _run(monkeypatch)

    upload_path = get_settings().upload_path
    with database.SessionLocal() as db:
        name = db.get(Receipt, receipt_id).image_path
    assert name.endswith(".jpg")
    assert not (upload_path / "old.png").exists()
    with Image.open(upload_path / name) as img:
        assert max(img.size) == MAX_IMAGE_EDGE


def test_dry_run_and_small_photos_change_nothing(client, monkeypatch):
    big = _receipt_with_photo("big.png", (4032, 3024))
    small = _receipt_with_photo("small.jpg", (800, 600))

    _run(monkeypatch, "--dry-run")
    _run(monkeypatch)

    with database.SessionLocal() as db:
        assert db.get(Receipt, small).image_path == "small.jpg"
        assert db.get(Receipt, big).image_path != "big.png"
    assert (get_settings().upload_path / "small.jpg").exists()
