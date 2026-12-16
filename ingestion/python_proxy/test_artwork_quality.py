from io import BytesIO

import pytest
from PIL import Image

from auralis_backend.storage.artist_artwork import ARTWORK_SIZES, artwork_variant


def _png(width, height):
    data = BytesIO()
    Image.new("RGB", (width, height), "#ffcc99").save(data, "PNG")
    return data.getvalue()


@pytest.mark.parametrize("size", ARTWORK_SIZES)
def test_artwork_preserves_aspect_ratio(size):
    with Image.open(BytesIO(artwork_variant(_png(2048, 1024), size))) as result:
        assert result.size == (size, size // 2)
        assert result.format == "WEBP"


def test_small_original_is_never_enlarged():
    with Image.open(BytesIO(artwork_variant(_png(80, 100), 2048))) as result:
        assert result.size == (80, 100)


def test_unsupported_size_rejected_before_decode():
    with pytest.raises(ValueError, match="unsupported artwork size"):
        artwork_variant(b"", 4096)
