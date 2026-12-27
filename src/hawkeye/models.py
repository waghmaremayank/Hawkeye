from pathlib import Path
from urllib.parse import urlparse

from hawkeye.settings import MODELS, AppError


def weight_specs():
    from torchvision.models.detection import SSDLite320_MobileNet_V3_Large_Weights
    from torchvision.models.video import R3D_18_Weights
    return SSDLite320_MobileNet_V3_Large_Weights.DEFAULT, R3D_18_Weights.DEFAULT


def weights_ready():
    return all((MODELS / "hub/checkpoints" / Path(urlparse(w.url).path).name).is_file() for w in weight_specs())


class Models:
    def __init__(self):
        self.detector = self.classifier = None

    def load(self):
        if self.detector is not None:
            return
        if not weights_ready():
            raise AppError("MODELS_MISSING", "Download the model weights using scripts/setup.ps1, then retry analysis.", 503)
        import torch
        from torchvision.models.detection import ssdlite320_mobilenet_v3_large
        from torchvision.models.video import r3d_18
        torch.set_num_threads(min(4, torch.get_num_threads()))
        self.detection_weights, self.action_weights = weight_specs()
        detector = ssdlite320_mobilenet_v3_large(weights=self.detection_weights).eval()
        classifier = r3d_18(weights=self.action_weights).eval()
        self.detector, self.classifier = detector, classifier

    def detect(self, rgb):
        import torch
        tensor = torch.from_numpy(rgb.copy()).permute(2, 0, 1).float() / 255
        with torch.inference_mode():
            prediction = self.detector([tensor])[0]
        height, width = rgb.shape[:2]
        items = []
        for box, label, score in zip(prediction["boxes"], prediction["labels"], prediction["scores"]):
            if float(score) < 0.45:
                continue
            values = box.tolist()
            normalized = [max(0.0, min(1.0, v / d)) for v, d in zip(values, [width, height, width, height])]
            items.append({"box": normalized, "label": self.detection_weights.meta["categories"][int(label)], "score": round(float(score), 4)})
        return items

    def classify(self, frames):
        import numpy as np
        import torch
        clip = torch.from_numpy(np.stack(frames)).permute(0, 3, 1, 2)
        tensor = self.action_weights.transforms()(clip).unsqueeze(0)
        with torch.inference_mode():
            values, indices = self.classifier(tensor).softmax(dim=1)[0].topk(3)
        return [{"label": self.action_weights.meta["categories"][i], "score": round(float(v), 4)} for v, i in zip(values, indices.tolist())]


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Prepare verified torchvision weights for local inference.")
    parser.add_argument("--download", action="store_true", required=True)
    parser.parse_args()
    for weights in weight_specs():
        weights.get_state_dict(progress=True, check_hash=True)
    print("Both model checkpoints are ready for offline inference.")
