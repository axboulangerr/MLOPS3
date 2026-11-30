from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app.services.preprocessing import preprocess_fish_image, resize_with_padding

LOT0 = Path(__file__).resolve().parents[1] / "app" / "data" / "lot0"


def test_resize_with_padding_keeps_ratio_and_pads_white():
    img = np.zeros((50, 200), dtype=np.uint8)           # bande noire 4:1
    out = resize_with_padding(img, (160, 256))
    assert out.shape == (160, 256)
    assert out[0].min() == 255 and out[-1].min() == 255  # marges blanches en haut et en bas
    assert out[80].max() == 0                            # contenu centré


def test_preprocess_removes_frame_and_background():
    out = preprocess_fish_image(str(next(LOT0.glob("*.png"))), (160, 256))
    assert out.shape == (160, 256) and out.dtype == np.uint8
    assert (out == 255).mean() > 0.5                     # fond blanc pur
    assert out[:, :3].min() > 200 or out[:3, :].min() > 200  # plus de cadre sombre sur les bords


def test_scratch_model_accepts_one_channel(monkeypatch):
    torch = pytest.importorskip("torch")
    from app.models.cnn import build_model

    model = build_model("cnn4_inception", in_channels=1, preprocess="fish_gray_crop_v1").eval()
    with torch.no_grad():
        out = model(torch.randn(2, 1, 160, 256))
    assert out["tail_type"].shape == (2, 6) and model.preprocess == "fish_gray_crop_v1"
