"""Finds faces in photos. Runs in an environment and a sandbox of its own, without a network: see `faces.py`.

Standard input: {"models": folder, "photos": [paths]}. Standard output: one line of JSON for each photo.
"""

import json
import sys

LONGEST = 1600


def main() -> None:
    import cv2  # only in the environment that scripts/install-faces.sh makes

    cv2.setNumThreads(4)
    given = json.load(sys.stdin)
    finder = cv2.FaceDetectorYN.create(f"{given['models']}/face_detection_yunet_2023mar.onnx", "", (320, 320), 0.85)
    reader = cv2.FaceRecognizerSF.create(f"{given['models']}/face_recognition_sface_2021dec.onnx", "")
    for path in given["photos"]:
        faces = None
        try:
            image = cv2.imread(path)
            if image is not None:
                high, wide = image.shape[:2]
                scale = min(1.0, LONGEST / max(high, wide))
                if scale < 1:
                    image = cv2.resize(image, (max(1, round(wide * scale)), max(1, round(high * scale))), interpolation=cv2.INTER_AREA)
                finder.setInputSize((image.shape[1], image.shape[0]))
                faces = []
                found = finder.detect(image)[1]
                for row in found if found is not None else []:
                    if min(row[2], row[3]) < 32:  # too small to tell people apart
                        continue
                    numbers = reader.feature(reader.alignCrop(image, row)).flatten()
                    faces.append({"left": round(float(row[0]) / image.shape[1], 4), "numbers": [round(float(each), 5) for each in numbers]})
                faces.sort(key=lambda each: each["left"])
        except cv2.error:
            faces = None
        print(json.dumps({"path": path, "faces": faces}), flush=True)


if __name__ == "__main__":
    main()
