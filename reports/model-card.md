# Model card

This milestone runs pretrained inference. It does not train a model or claim validated surveillance accuracy.

| Component | Configuration | Known limit |
|---|---|---|
| Detector | Torchvision 0.25.0 SSDLite320 MobileNetV3 Large, COCO weights | Generic object classes, no calibration on the supplied footage |
| Tracking | Greedy class-aware IoU matching, 0.25 overlap, 0.8-second lifetime | Fast motion, overlap, and occlusion can split tracks or switch IDs |
| Scene classifier | R3D-18 KINETICS400_V1, official weight transforms, 16-frame windows at 15 fps | Generic activity labels can be inappropriate for CCTV or fisheye footage |
| Runtime | Torch 2.10.0 CPU, one inference worker, up to four threads | Processing time varies with resolution, clip length, and CPU |

Tracking IDs are temporary per clip. Multiple IDs can describe one physical object. Detection scores, scene softmax scores, and track counts serve different purposes and are never combined into a threat score.

The UI explicitly marks scene output experimental and reports low scores as uncertain. No violence classifier, face recognition, identity inference, or cross-camera matching is implemented.

The local demonstration is a functionality check. Precision, recall, tracking accuracy, identity switches, and end-to-end latency distributions have not been evaluated against annotated ground truth.
