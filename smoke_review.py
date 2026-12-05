"""Run the separately trained MobileNetV3-Small checkpoint on local photographs."""

from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=2)
def load_model(checkpoint_path):
    import torch
    from torch import nn
    from torchvision.models import mobilenet_v3_small, MobileNet_V3_Small_Weights

    saved = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    classes = list(saved["classes"])
    if set(classes) != {"smoke", "no_smoke"}:
        raise ValueError("Checkpoint classes must be smoke and no_smoke")
    model = mobilenet_v3_small(weights=None)
    model.classifier = nn.Linear(model.classifier[0].in_features, len(classes))
    model.load_state_dict(saved["model_state"])
    model.eval()
    prepare = MobileNet_V3_Small_Weights[saved["preprocessing"]].transforms()
    return model, prepare, classes


def classify_images(paths, checkpoint_path):
    import torch
    from PIL import Image

    paths = [Path(p) for p in paths]
    if not paths:
        raise ValueError("Choose at least one photograph")
    model, prepare, classes = load_model(str(Path(checkpoint_path).resolve()))
    results = []
    for path in paths:
        with Image.open(path) as photo:
            image = prepare(photo.convert("RGB")).unsqueeze(0)
        with torch.inference_mode():
            index = int(model(image).argmax(dim=1).item())
        results.append({"file": str(path), "prediction": classes[index]})
    return results


def review_outcome(results):
    """Two smoke frames create a *possible* alert; one requires human review."""
    smoke_count = sum(r["prediction"] == "smoke" for r in results)
    if smoke_count >= 2:
        return "possible_fire"
    if smoke_count == 0 and len(results) >= 2:
        return "no_smoke_detected"
    return "review_required"
