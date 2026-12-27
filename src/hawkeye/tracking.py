"""Temporary, class-aware tracking within a single clip."""


def iou(a, b):
    w = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    intersection = w * h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - intersection
    return intersection / union if union > 0 else 0


class Tracker:
    # shortcut: IoU association can change IDs at occlusions, upgrade for crowded scenes.
    def __init__(self):
        self.active = {}
        self.next_id = 1

    def update(self, detections, timestamp):
        self.active = {key: obj for key, obj in self.active.items() if timestamp - obj["last"] <= 0.8}
        pairs = sorted(
            ((iou(det["box"], obj["box"]), index, key)
             for index, det in enumerate(detections) for key, obj in self.active.items()
             if det["label"] == obj["label"]), reverse=True
        )
        assigned, used = {}, set()
        for overlap, index, key in pairs:
            if overlap >= 0.25 and index not in assigned and key not in used:
                assigned[index] = key
                used.add(key)
        output = []
        for index, det in enumerate(detections):
            key = assigned.get(index)
            if key is None:
                key = self.next_id
                self.next_id += 1
            self.active[key] = {**det, "last": timestamp}
            output.append({**det, "track_id": key})
        return output
