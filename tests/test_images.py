import io

from PIL import Image

from app.images import MAX_IMAGE_EDGE, release_memory, shrink


def _jpeg(size: tuple[int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, format="JPEG")
    return buf.getvalue()


def test_phone_photo_shrinks_to_the_model_size_keeping_proportions():
    small = shrink(_jpeg((4032, 3024)))

    with Image.open(io.BytesIO(small)) as img:
        assert img.format == "JPEG"
        assert img.size == (MAX_IMAGE_EDGE, 1176)


def test_portrait_photo_keeps_its_orientation():
    with Image.open(io.BytesIO(shrink(_jpeg((2268, 4032))))) as img:
        assert img.size == (882, MAX_IMAGE_EDGE)


def test_small_photo_keeps_its_size():
    with Image.open(io.BytesIO(shrink(_jpeg((800, 600))))) as img:
        assert img.size == (800, 600)


def test_not_an_image_is_left_to_the_caller():
    assert shrink(b"not-an-image") is None


def test_release_memory_is_safe_anywhere():
    release_memory()
