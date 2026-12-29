# coding=utf-8
"""
SROIE (ICDAR 2019 Scanned Receipts OCR and Information Extraction) dataset builder.
Reference schema: darentang/sroie (626 train / 347 test, 9 BIO tags).
"""
import json
import os
from pathlib import Path

import datasets

from layoutlmft.data.image_utils import load_image, normalize_bbox


logger = datasets.logging.get_logger(__name__)

_CITATION = """\
@inproceedings{huang2019icdar2019,
  title={ICDAR2019 Competition on Scanned Receipt OCR and Information Extraction},
  author={Huang, Zheng and Chen, Kai and He, Jianhua and Bai, Xiang and Karatzas, Dimosthenis and Lu, Shijian and Jawahar, C. V.},
  booktitle={2019 International Conference on Document Analysis and Recognition (ICDAR)},
  pages={1516--1520},
  year={2019}
}
"""

_DESCRIPTION = "SROIE ICDAR 2019 Scanned Receipts dataset (COMPANY, DATE, ADDRESS, TOTAL)."

_SROIE_URL = "https://drive.usercontent.google.com/download?id=1ZyxAw1d-9UvhgNLGRvsJK4gBCMf0VpGD&export=download&confirm=t"

_NER_TAGS = [
    "O",
    "B-COMPANY",
    "I-COMPANY",
    "B-DATE",
    "I-DATE",
    "B-ADDRESS",
    "I-ADDRESS",
    "B-TOTAL",
    "I-TOTAL",
]


def _clamp_bbox(box):
    """Clamp normalized bounding box strictly into [0, 1000] and ensure x1 >= x0, y1 >= y0."""
    x0 = max(0, min(1000, int(box[0])))
    y0 = max(0, min(1000, int(box[1])))
    x1 = max(0, min(1000, int(box[2])))
    y1 = max(0, min(1000, int(box[3])))
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    return [x0, y0, x1, y1]


def _group_line_union_boxes(bboxes, y_overlap_thresh=0.5):
    """
    Assign horizontal-line union bounding boxes (matching FUNSD/CORD segment-level layout)
    to consecutive tokens whose vertical overlap exceeds y_overlap_thresh.
    """
    if not bboxes:
        return []
    line_boxes = []
    cur_group = [0]
    for i in range(1, len(bboxes)):
        prev = bboxes[cur_group[-1]]
        curr = bboxes[i]
        h_prev = max(prev[3] - prev[1], 1)
        h_curr = max(curr[3] - curr[1], 1)
        inter_y = min(prev[3], curr[3]) - max(prev[1], curr[1])
        overlap = inter_y / float(min(h_prev, h_curr))
        if overlap >= y_overlap_thresh:
            cur_group.append(i)
        else:
            xs = [bboxes[j][0] for j in cur_group] + [bboxes[j][2] for j in cur_group]
            ys = [bboxes[j][1] for j in cur_group] + [bboxes[j][3] for j in cur_group]
            union = _clamp_bbox([min(xs), min(ys), max(xs), max(ys)])
            line_boxes.extend([union] * len(cur_group))
            cur_group = [i]
    xs = [bboxes[j][0] for j in cur_group] + [bboxes[j][2] for j in cur_group]
    ys = [bboxes[j][1] for j in cur_group] + [bboxes[j][3] for j in cur_group]
    union = _clamp_bbox([min(xs), min(ys), max(xs), max(ys)])
    line_boxes.extend([union] * len(cur_group))
    return line_boxes


class SroieConfig(datasets.BuilderConfig):
    """BuilderConfig for SROIE."""

    def __init__(self, **kwargs):
        super(SroieConfig, self).__init__(**kwargs)


class Sroie(datasets.GeneratorBasedBuilder):
    """SROIE 2019 receipt entity extraction dataset."""

    BUILDER_CONFIGS = [
        SroieConfig(name="sroie", version=datasets.Version("1.0.0"), description="SROIE 2019 dataset"),
    ]

    def _info(self):
        return datasets.DatasetInfo(
            description=_DESCRIPTION,
            features=datasets.Features(
                {
                    "id": datasets.Value("string"),
                    "tokens": datasets.Sequence(datasets.Value("string")),
                    "bboxes": datasets.Sequence(datasets.Sequence(datasets.Value("int64"))),
                    "ner_tags": datasets.Sequence(datasets.features.ClassLabel(names=_NER_TAGS)),
                    "image": datasets.Array3D(shape=(3, 224, 224), dtype="uint8"),
                    "image_path": datasets.Value("string"),
                }
            ),
            supervised_keys=None,
            homepage="https://rrc.cvc.uab.es/?ch=13",
            citation=_CITATION,
        )

    def _resolve_root(self, dl_manager):
        local_sroie = Path(os.environ.get("SROIE_DATA_DIR", os.path.abspath("./datasets/sroie")))
        # Support either <local>/sroie/{train,test} or <local>/{train,test}
        for candidate in [local_sroie / "sroie", local_sroie]:
            if (candidate / "train" / "tagged").is_dir() and (candidate / "test" / "tagged").is_dir():
                return candidate
        downloaded = Path(dl_manager.download_and_extract(_SROIE_URL))
        if (downloaded / "sroie" / "train" / "tagged").is_dir():
            return downloaded / "sroie"
        return downloaded

    def _split_generators(self, dl_manager):
        root = self._resolve_root(dl_manager)
        return [
            datasets.SplitGenerator(name=datasets.Split.TRAIN, gen_kwargs={"filepath": str(root / "train")}),
            datasets.SplitGenerator(name=datasets.Split.TEST, gen_kwargs={"filepath": str(root / "test")}),
        ]

    def _generate_examples(self, filepath):
        logger.info("Generating SROIE examples from = %s", filepath)
        ann_dir = os.path.join(filepath, "tagged")
        img_dir = os.path.join(filepath, "images")
        use_word_boxes = os.environ.get("SROIE_WORD_LEVEL_BOXES", "0") == "1"

        for guid, fname in enumerate(sorted(os.listdir(ann_dir))):
            if not fname.endswith(".json"):
                continue
            ann_path = os.path.join(ann_dir, fname)
            with open(ann_path, "r", encoding="utf8") as f:
                data = json.load(f)

            stem = os.path.splitext(fname)[0]
            image_path = None
            for ext in [".png", ".jpg", ".jpeg", ".PNG", ".JPG"]:
                cand = os.path.join(img_dir, stem + ext)
                if os.path.isfile(cand):
                    image_path = cand
                    break
            if image_path is None:
                logger.warning("Missing image for SROIE annotation %s, skipping.", fname)
                continue

            image, size = load_image(image_path)
            raw_words = data.get("words", [])
            raw_bboxes = data.get("bbox", [])
            raw_labels = data.get("labels", [])

            tokens = []
            bboxes = []
            ner_tags = []
            for word, box, lbl in zip(raw_words, raw_bboxes, raw_labels):
                w_str = str(word).strip()
                if not w_str:
                    continue
                if lbl not in _NER_TAGS:
                    lbl = "O"
                norm_box = _clamp_bbox(normalize_bbox(box, size)) if max(box) > 1000 else _clamp_bbox(box)
                tokens.append(w_str)
                bboxes.append(norm_box)
                ner_tags.append(lbl)

            if not tokens:
                continue

            if not use_word_boxes:
                bboxes = _group_line_union_boxes(bboxes)

            yield str(guid), {
                "id": stem,
                "tokens": tokens,
                "bboxes": bboxes,
                "ner_tags": ner_tags,
                "image": image,
                "image_path": image_path,
            }
