"""Optional offline MediaPipe adapter. Import the resulting JSON in the 3D studio.

Install MediaPipe separately in a supported Python environment, and provide a local
Pose Landmarker .task model. This tool never downloads models or sends images away.
"""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="Local reference/previous last-frame image")
    parser.add_argument("--model", required=True, type=Path, help="Local MediaPipe pose_landmarker .task file")
    parser.add_argument("--output", required=True, type=Path, help="New pose JSON file; cannot overwrite an existing file")
    args = parser.parse_args()
    if not args.image.is_file() or not args.model.is_file():
        parser.error("image and model must exist locally")
    if args.output.exists():
        parser.error("output already exists; choose a new path")
    try:
        import mediapipe as mp
        from mediapipe.tasks import python
        from mediapipe.tasks.python import vision
    except ImportError:
        parser.error("MediaPipe is optional and not installed in this Python environment")
    options = vision.PoseLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=str(args.model)),
        running_mode=vision.RunningMode.IMAGE, num_poses=1,
    )
    with vision.PoseLandmarker.create_from_options(options) as landmarker:
        result = landmarker.detect(mp.Image.create_from_file(str(args.image)))
    if not result.pose_world_landmarks:
        parser.error("no pose detected; try a clearer full-body reference")
    pose = [{"x": p.x, "y": p.y, "z": p.z, "visibility": p.visibility}
            for p in result.pose_world_landmarks[0]]
    with args.output.open("x", encoding="utf-8") as file:
        json.dump({"worldLandmarks": [pose]}, file, ensure_ascii=False, indent=2)
    print(f"Saved local pose: {args.output}")


if __name__ == "__main__":
    main()
