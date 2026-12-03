from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app.services.preprocessing import (
    FRAME_INV_NAME,
    preprocess_file,
    preprocess_fish_image,
    preprocess_frame_array,
    remove_frame,
    resize_with_padding,
)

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


# ------------------------------------------------------------------ recette en service (FRAME_INV)
def test_remove_frame_clears_border_lines_only():
    img = np.full((100, 200), 240, dtype=np.uint8)
    img[2, :] = 0        # trait de cadre en haut
    img[:, 197] = 0      # trait de cadre à droite
    img[50, :] = 0       # trait au centre : c'est le poisson, il doit rester
    out = remove_frame(img)
    assert (out[2] == 255).all() and (out[:, 197] == 255).all()
    assert (out[50, 30:170] == 0).all()                  # le trait central survit hors des bords
    assert img[2].max() == 0                             # l'entrée n'est pas modifiée


def test_frame_recipe_whitens_grain_and_fits_canvas():
    img = np.full((100, 200), 210, dtype=np.uint8)       # grain de papier au-dessus du seuil
    img[40:60, 80:120] = 30                              # poisson
    out = preprocess_frame_array(np.stack([img] * 3, axis=-1), (160, 256))
    assert out.shape == (160, 256) and out.dtype == np.uint8
    assert (out == 255).mean() > 0.8                     # le grain du papier est devenu blanc pur
    assert out.min() < 60                                # le poisson reste sombre

    uni = preprocess_frame_array(np.full((100, 200, 3), 210, dtype=np.uint8), (160, 256))
    assert (uni == 255).all()                            # image de grain seul : entièrement blanchie


def test_frame_recipe_on_a_real_lot_image():
    out = preprocess_file(str(next(LOT0.glob("*.png"))), FRAME_INV_NAME, (160, 256))
    assert out.shape == (160, 256) and out.dtype == np.uint8
    assert (out == 255).mean() > 0.3                     # fond blanc pur majoritaire
    assert out[:3, :].min() > 200 and out[:, :3].min() > 200   # plus de cadre sombre sur les bords


def test_lot_images_go_through_the_frame_recipe_inverted():
    torch = pytest.importorskip("torch")
    from app.core.candidates import candidate_hparams
    from app.services.dataset import FRAME_INV, build_transform, load_input

    assert all(candidate_hparams(a)["preprocess"] == FRAME_INV
               for a in ("cnn1_vgg", "cnn2_resnet", "cnn3_mobile", "cnn4_inception", "cnn5_oeil_dents"))

    inp = load_input(str(next(LOT0.glob("*.png"))), FRAME_INV)
    assert inp.mode == "L" and inp.size == (256, 160)    # PIL : (largeur, hauteur)
    x = build_transform(False, preprocess=FRAME_INV)(inp)
    assert x.shape == (1, 160, 256)
    assert torch.isclose(x.min(), torch.tensor(0.0))     # inversion : le fond blanc tombe à 0
    assert x.max() > 0.5                                 # et les traits du poisson montent


def test_scratch_model_accepts_one_channel(monkeypatch):
    torch = pytest.importorskip("torch")
    from app.models.cnn import build_model

    model = build_model("cnn4_inception", in_channels=1, preprocess="fish_gray_crop_v1").eval()
    with torch.no_grad():
        out = model(torch.randn(2, 1, 160, 256))
    assert out["tail_type"].shape == (2, 6) and model.preprocess == "fish_gray_crop_v1"
