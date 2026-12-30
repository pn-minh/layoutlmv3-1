#!/usr/bin/env python
# coding=utf-8
import inspect
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from datasets import ClassLabel, load_dataset
from seqeval.metrics import (
    accuracy_score as seqeval_accuracy_score,
    classification_report as seqeval_classification_report,
    f1_score as seqeval_f1_score,
    precision_score as seqeval_precision_score,
    recall_score as seqeval_recall_score,
)

import transformers
import torch
from layoutlmft.data import DataCollatorForKeyValueExtraction
from layoutlmft.metrics.sequence_diagnostics import compute_confusion_and_sequence_metrics
from transformers import (
    AutoConfig,
    AutoModelForTokenClassification,
    AutoTokenizer,
    HfArgumentParser,
    PreTrainedTokenizerFast,
    Trainer,
    TrainerCallback,
    TrainingArguments,
    set_seed,
)
from transformers.trainer_utils import get_last_checkpoint, is_main_process
from transformers.utils import check_min_version

# Will error if the minimal version of Transformers is not installed. Remove at your own risks.
check_min_version("4.5.0")

logger = logging.getLogger(__name__)
from layoutlmft.data.image_utils import RandomResizedCropAndInterpolationWithTwoPic, pil_loader, Compose

from timm.data.constants import \
    IMAGENET_DEFAULT_MEAN, IMAGENET_DEFAULT_STD, IMAGENET_INCEPTION_MEAN, IMAGENET_INCEPTION_STD
from torchvision import transforms
import torch

# Enable Ampere Tensor Core TF32 matrix multiplication and cuDNN convolution autotuner for A100 GPU acceleration
if torch.cuda.is_available():
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.benchmark = True

@dataclass
class ModelArguments:
    """
    Arguments pertaining to which model/config/tokenizer we are going to fine-tune from.
    """

    model_name_or_path: str = field(
        metadata={"help": "Path to pretrained model or model identifier from huggingface.co/models"}
    )
    config_name: Optional[str] = field(
        default=None, metadata={"help": "Pretrained config name or path if not the same as model_name"}
    )
    tokenizer_name: Optional[str] = field(
        default=None, metadata={"help": "Pretrained tokenizer name or path if not the same as model_name"}
    )
    cache_dir: Optional[str] = field(
        default=None,
        metadata={"help": "Where do you want to store the pretrained models downloaded from huggingface.co"},
    )
    model_revision: str = field(
        default="main",
        metadata={"help": "The specific model version to use (can be a branch name, tag name or commit id)."},
    )
    use_auth_token: bool = field(
        default=False,
        metadata={
            "help": "Will use the token generated when running `transformers-cli login` (necessary to use this script "
            "with private models)."
        },
    )
    use_hierarchical_position_encoding: bool = field(
        default=False,
        metadata={"help": "Enable Hierarchical Position Encoding (HPE)"}
    )
    max_line_position: int = field(
        default=50,
        metadata={"help": "Maximum number of lines in a document for HPE"}
    )
    max_block_position: int = field(
        default=20,
        metadata={"help": "Maximum number of blocks in a document for HPE"}
    )
    use_column_encoding: bool = field(
        default=False,
        metadata={"help": "Enable Column Position Encoding"}
    )
    max_column_position: int = field(
        default=10,
        metadata={"help": "Maximum number of columns in a document"}
    )
    use_intra_line_boundary: bool = field(
        default=False,
        metadata={"help": "Enable Intra-Line Boundary Transition Parsing"}
    )
    lambda_bound_init: float = field(
        default=0.1,
        metadata={"help": "Initial weight for boundary loss"}
    )
    use_semantic_geometry_disentangle: bool = field(
        default=False,
        metadata={"help": "Enable Semantic-Geometry Disentanglement"}
    )
    lambda_geo_init: float = field(
        default=0.1,
        metadata={"help": "Initial weight for geometry loss"}
    )
    lambda_orth_init: float = field(
        default=0.1,
        metadata={"help": "Initial weight for orthogonality loss"}
    )
    # Allow disabling Token-Segment pooling while keeping LayoutLMv3ForSegmentTokenClassification for ablation
    use_token_segment: bool = field(
        default=True,
        metadata={"help": "Enable Token-Segment pooling and Segment Context Module (SCM)"}
    )
    # Cross-Modal Contrastive Loss arguments for aligning text tokens with spatial image patches
    use_contrastive_loss: bool = field(
        default=False,
        metadata={"help": "Enable Cross-Modal Contrastive Loss between text tokens and visual patches"}
    )
    lambda_contrastive_init: float = field(
        default=0.03,
        metadata={"help": "Weight (lambda_cont) for Cross-Modal Contrastive Loss"}
    )
    contrastive_proj_dim: int = field(
        default=128,
        metadata={"help": "Shared projection dimension for text-image contrastive alignment"}
    )
    contrastive_temperature: float = field(
        default=0.10,
        metadata={"help": "InfoNCE temperature parameter (tau) for Cross-Modal Contrastive Loss"}
    )
    contrastive_use_mlp: bool = field(
        default=True,
        metadata={"help": "Use 2-layer LayerNorm+GELU MLP projectors instead of a single linear layer"}
    )
    contrastive_use_ioa: bool = field(
        default=True,
        metadata={"help": "Use continuous Intersection-over-Area (IoA) patch overlap weights instead of binary cell overlap"}
    )
    contrastive_sup_weight: float = field(
        default=0.0,
        metadata={"help": "Weight (gamma_sup) for intra-batch entity-type Supervised Contrastive regularization (SupCon)"}
    )
    contrastive_warmup_ratio: float = field(
        default=0.15,
        metadata={"help": "Fraction of training steps over which contrastive loss ramps linearly from 0 to 1"}
    )
    contrastive_entity_only: bool = field(
        default=False,
        metadata={"help": "Down-weight background 'O' tokens (0.25x) in cross-modal InfoNCE loss"}
    )
    contrastive_lr: float = field(
        default=1e-4,
        metadata={"help": "Dedicated learning rate for contrastive projection heads (gentler than SCM/classifier head_lr)"}
    )
    head_lr: float = field(
        default=5e-4,
        metadata={"help": "Learning rate for newly initialized non-backbone task/SCM/boundary heads"}
    )


@dataclass
class DataTrainingArguments:
    """
    Arguments pertaining to what data we are going to input our model for training and eval.
    """

    task_name: Optional[str] = field(default="ner", metadata={"help": "The name of the task (ner, pos...)."})
    dataset_name: Optional[str] = field(
        default='funsd', metadata={"help": "The name of the dataset to use (via the datasets library)."}
    )
    dataset_config_name: Optional[str] = field(
        default=None, metadata={"help": "The configuration name of the dataset to use (via the datasets library)."}
    )
    train_file: Optional[str] = field(
        default=None, metadata={"help": "The input training data file (a csv or JSON file)."}
    )
    validation_file: Optional[str] = field(
        default=None,
        metadata={"help": "An optional input evaluation data file to evaluate on (a csv or JSON file)."},
    )
    test_file: Optional[str] = field(
        default=None,
        metadata={"help": "An optional input test data file to predict on (a csv or JSON file)."},
    )
    overwrite_cache: bool = field(
        default=False, metadata={"help": "Overwrite the cached training and evaluation sets"}
    )
    preprocessing_num_workers: Optional[int] = field(
        default=None,
        metadata={"help": "The number of processes to use for the preprocessing."},
    )
    pad_to_max_length: bool = field(
        default=True,
        metadata={
            "help": "Whether to pad all samples to model maximum sentence length. "
            "If False, will pad the samples dynamically when batching to the maximum length in the batch. More "
            "efficient on GPU but very bad for TPU."
        },
    )
    max_train_samples: Optional[int] = field(
        default=None,
        metadata={
            "help": "For debugging purposes or quicker training, truncate the number of training examples to this "
            "value if set."
        },
    )
    max_val_samples: Optional[int] = field(
        default=None,
        metadata={
            "help": "For debugging purposes or quicker training, truncate the number of validation examples to this "
            "value if set."
        },
    )
    max_test_samples: Optional[int] = field(
        default=None,
        metadata={
            "help": "For debugging purposes or quicker training, truncate the number of test examples to this "
            "value if set."
        },
    )
    label_all_tokens: bool = field(
        default=False,
        metadata={
            "help": "Whether to put the label for one word on all tokens of generated by that word or just on the "
            "one (in which case the other tokens will have a padding index)."
        },
    )
    return_entity_level_metrics: bool = field(
        default=False,
        metadata={"help": "Whether to return all the entity levels during evaluation or just the overall ones."},
    )
    segment_level_layout: bool = field(default=True)
    visual_embed: bool = field(default=True)
    use_segment_head: bool = field(
        default=False,
        metadata={
            "help": "Use LayoutLMv3ForSegmentTokenClassification (segment-level pooling + "
            "inter-segment context head) instead of the vanilla per-token classification head."
        },
    )
    data_dir: Optional[str] = field(default=None)
    input_size: int = field(default=224, metadata={"help": "images input size for backbone"})
    second_input_size: int = field(default=112, metadata={"help": "images input size for discrete vae"})
    train_interpolation: str = field(
        default='bicubic', metadata={"help": "Training interpolation (random, bilinear, bicubic)"})
    second_interpolation: str = field(
        default='lanczos', metadata={"help": "Interpolation for discrete vae (random, bilinear, bicubic)"})
    imagenet_default_mean_and_std: bool = field(default=False, metadata={"help": ""})
    cache_dataset_in_vram: bool = field(
        default=True,
        metadata={
            "help": "Pre-load tokenized tensors and FP16 images directly into GPU HBM2e VRAM "
            "to eliminate Arrow float-list CPU deserialization and slow PCIe transfers on CMP 170HX."
        },
    )
    skip_batch_debug: bool = field(
        default=False,
        metadata={"help": "Skip the initial 2-sample batch debug print during automated runs."},
    )
    use_heldout_val: bool = field(
        default=False,
        metadata={
            "help": "Use leakage-free held-out validation split for checkpoint selection "
            "(CORD: official validation split; FUNSD/SROIE: train_test_split from train) and keep test untouched."
        },
    )
    val_split_ratio: float = field(
        default=0.15,
        metadata={"help": "Fraction of training split reserved for validation when no official validation split exists."},
    )
    val_split_seed: int = field(
        default=42,
        metadata={"help": "Deterministic seed used for train/val splitting when use_heldout_val=True."},
    )
    save_best_checkpoint: bool = field(
        default=False,
        metadata={"help": "Persist the best-validation checkpoint under output_dir/best_model for stress testing."},
    )


def main():
    # Enable Ampere TF32 Tensor Cores for faster matmul/convolutions on A100 GPUs
    import torch
    if torch.cuda.is_available():
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True

    # See all possible arguments in layoutlmft/transformers/training_args.py
    # or by passing the --help flag to this script.
    # We now keep distinct sets of args, for a cleaner separation of concerns.

    parser = HfArgumentParser((ModelArguments, DataTrainingArguments, TrainingArguments))
    if len(sys.argv) == 2 and sys.argv[1].endswith(".json"):
        # If we pass only one argument to the script and it's the path to a json file,
        # let's parse it to get our arguments.
        model_args, data_args, training_args = parser.parse_json_file(json_file=os.path.abspath(sys.argv[1]))
    else:
        model_args, data_args, training_args = parser.parse_args_into_dataclasses()

    # Detecting last checkpoint.
    last_checkpoint = None
    if os.path.isdir(training_args.output_dir) and training_args.do_train and not training_args.overwrite_output_dir:
        last_checkpoint = get_last_checkpoint(training_args.output_dir)
        if last_checkpoint is None and len(os.listdir(training_args.output_dir)) > 0:
            raise ValueError(
                f"Output directory ({training_args.output_dir}) already exists and is not empty. "
                "Use --overwrite_output_dir to overcome."
            )
        elif last_checkpoint is not None:
            logger.info(
                f"Checkpoint detected, resuming training at {last_checkpoint}. To avoid this behavior, change "
                "the `--output_dir` or add `--overwrite_output_dir` to train from scratch."
            )

    # Setup logging
    logging.basicConfig(
        format="%(asctime)s - %(levelname)s - %(name)s -   %(message)s",
        datefmt="%m/%d/%Y %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    logger.setLevel(logging.INFO if is_main_process(training_args.local_rank) else logging.WARN)

    # Log on each process the small summary:
    logger.warning(
        f"Process rank: {training_args.local_rank}, device: {training_args.device}, n_gpu: {training_args.n_gpu}"
        + f"distributed training: {bool(training_args.local_rank != -1)}, 16-bits training: {training_args.fp16}"
    )
    # Set the verbosity to info of the Transformers logger (on main process only):
    if is_main_process(training_args.local_rank):
        transformers.utils.logging.set_verbosity_info()
        transformers.utils.logging.enable_default_handler()
        transformers.utils.logging.enable_explicit_format()
    logger.info(f"Training/evaluation parameters {training_args}")

    # Set seed before initializing model.
    set_seed(training_args.seed)

    # Pre-tokenized RAM-disk .pt cache (eliminates redundant single-thread PNG decoding across 84 seeds!)
    pt_dir = os.environ.get("PRETOKENIZED_PT_DIR", "").strip()
    build_pt_cache = (os.environ.get("BUILD_PRETOKENIZED_PT", "0") == "1") and bool(pt_dir)
    exit_after_pt_cache = (os.environ.get("EXIT_AFTER_PT_CACHE", "0") == "1")
    val_ratio_tag = f"{data_args.val_split_ratio:.2f}" if data_args.dataset_name != "cord" else "official"
    pt_cache_file = (
        os.path.join(
            pt_dir,
            f"{data_args.dataset_name}_hv{int(data_args.use_heldout_val)}_r{val_ratio_tag}"
            f"_s{data_args.val_split_seed}_pad{int(data_args.pad_to_max_length)}"
            f"_sz{data_args.input_size}_lat{int(data_args.label_all_tokens)}.pt",
        )
        if pt_dir
        else ""
    )
    use_pt_cache = (
        bool(pt_cache_file)
        and os.path.isfile(pt_cache_file)
        and not data_args.overwrite_cache
        and data_args.max_train_samples is None
        and data_args.max_val_samples is None
        and data_args.max_test_samples is None
    )

    if use_pt_cache:
        t_pt = time.time()
        try:
            blob = torch.load(pt_cache_file, map_location="cpu", weights_only=False)
        except TypeError:
            blob = torch.load(pt_cache_file, map_location="cpu")
        label_list = blob["label_list"]
        num_labels = len(label_list)
        train_dataset = blob["train"]
        eval_dataset = blob["eval"]
        test_dataset = blob["test"]
        print(
            f"[PT-CACHE] Fast-loaded {data_args.dataset_name} from {pt_cache_file} "
            f"(train={len(train_dataset)}, eval={len(eval_dataset)}, test={len(test_dataset)}) "
            f"in {time.time() - t_pt:.2f}s",
            flush=True,
        )
    else:
        _ld_kwargs = {"cache_dir": model_args.cache_dir}
        if "trust_remote_code" in inspect.signature(load_dataset).parameters:
            _ld_kwargs["trust_remote_code"] = True

        if data_args.dataset_name == 'funsd':
            import layoutlmft.data.funsd
            datasets = load_dataset(os.path.abspath(layoutlmft.data.funsd.__file__), **_ld_kwargs)
        elif data_args.dataset_name == 'cord':
            import layoutlmft.data.cord
            datasets = load_dataset(os.path.abspath(layoutlmft.data.cord.__file__), **_ld_kwargs)
        elif data_args.dataset_name == 'sroie':
            import layoutlmft.data.sroie
            datasets = load_dataset(os.path.abspath(layoutlmft.data.sroie.__file__), **_ld_kwargs)
        else:
            raise NotImplementedError(f"Unsupported dataset_name: {data_args.dataset_name}")

        # Leakage-free validation split creation (strictly BEFORE tokenization and model selection).
        # - CORD keeps its official `validation` split (100 docs).
        # - FUNSD (149 train) and SROIE (626 train) deterministically split train -> (train, validation).
        # - The official `test` split is NEVER touched during checkpoint or hyperparameter selection.
        if data_args.use_heldout_val:
            if "validation" in datasets and len(datasets["validation"]) > 0:
                logger.info(
                    f"[CLEAN-VAL] Using official validation split for {data_args.dataset_name}: "
                    f"train={len(datasets['train'])}, val={len(datasets['validation'])}, test={len(datasets['test'])}"
                )
            else:
                split_ratio = float(data_args.val_split_ratio)
                if not (0.0 < split_ratio < 0.5):
                    raise ValueError(f"Invalid val_split_ratio={split_ratio}; expected (0, 0.5)")
                split_res = datasets["train"].train_test_split(
                    test_size=split_ratio, seed=int(data_args.val_split_seed), shuffle=True
                )
                datasets["train"] = split_res["train"]
                datasets["validation"] = split_res["test"]
                logger.info(
                    f"[CLEAN-VAL] Created held-out split for {data_args.dataset_name} "
                    f"(ratio={split_ratio}, seed={data_args.val_split_seed}): "
                    f"train={len(datasets['train'])}, val={len(datasets['validation'])}, test={len(datasets['test'])}"
                )

        if training_args.do_train:
            column_names = datasets["train"].column_names
            features = datasets["train"].features
        else:
            column_names = datasets["test"].column_names
            features = datasets["test"].features

        text_column_name = "words" if "words" in column_names else "tokens"

        label_column_name = (
            f"{data_args.task_name}_tags" if f"{data_args.task_name}_tags" in column_names else column_names[1]
        )

        remove_columns = column_names

        # In the event the labels are not a `Sequence[ClassLabel]`, we will need to go through the dataset to get the
        # unique labels.
        def get_label_list(labels):
            unique_labels = set()
            for label in labels:
                unique_labels = unique_labels | set(label)
            label_list = list(unique_labels)
            label_list.sort()
            return label_list

        if isinstance(features[label_column_name].feature, ClassLabel):
            label_list = features[label_column_name].feature.names
            # No need to convert the labels since they are already ints.
            label_to_id = {i: i for i in range(len(label_list))}
        else:
            label_list = get_label_list(datasets["train"][label_column_name])
            label_to_id = {l: i for i, l in enumerate(label_list)}
        num_labels = len(label_list)

    # Re-seed right before model initialization so per-seed weights/shuffling are deterministic
    set_seed(training_args.seed)

    # Load pretrained model and tokenizer
    #
    # Distributed training:
    # The .from_pretrained methods guarantee that only one local process can concurrently
    # download model & vocab.
    from layoutlmft.models.layoutlmv3.configuration_layoutlmv3 import LayoutLMv3Config
    from layoutlmft.models.layoutlmv3.modeling_layoutlmv3 import LayoutLMv3ForTokenClassification
    from layoutlmft.models.layoutlmv3.tokenization_layoutlmv3_fast import LayoutLMv3TokenizerFast

    config = LayoutLMv3Config.from_pretrained(
        model_args.config_name if model_args.config_name else model_args.model_name_or_path,
        num_labels=num_labels,
        id2label={i: l for i, l in enumerate(label_list)},
        label2id={l: i for i, l in enumerate(label_list)},
        finetuning_task=data_args.task_name,
        cache_dir=model_args.cache_dir,
        revision=model_args.model_revision,
        input_size=data_args.input_size,
        use_auth_token=True if model_args.use_auth_token else None,
        use_hierarchical_position_encoding=model_args.use_hierarchical_position_encoding,
        max_line_position=model_args.max_line_position,
        max_block_position=model_args.max_block_position,
        use_column_encoding=model_args.use_column_encoding,
        max_column_position=model_args.max_column_position,
        use_intra_line_boundary=model_args.use_intra_line_boundary,
        lambda_bound_init=model_args.lambda_bound_init,
        use_semantic_geometry_disentangle=model_args.use_semantic_geometry_disentangle,
        lambda_geo_init=model_args.lambda_geo_init,
        lambda_orth_init=model_args.lambda_orth_init,
        # Pass use_token_segment into config so LayoutLMv3ForSegmentTokenClassification can toggle SCM
        use_token_segment=model_args.use_token_segment,
        # Pass Cross-Modal Contrastive Loss v2 settings into config
        use_contrastive_loss=model_args.use_contrastive_loss,
        lambda_contrastive_init=model_args.lambda_contrastive_init,
        contrastive_proj_dim=model_args.contrastive_proj_dim,
        contrastive_temperature=model_args.contrastive_temperature,
        contrastive_use_mlp=model_args.contrastive_use_mlp,
        contrastive_use_ioa=model_args.contrastive_use_ioa,
        contrastive_sup_weight=model_args.contrastive_sup_weight,
        contrastive_warmup_ratio=model_args.contrastive_warmup_ratio,
        contrastive_entity_only=model_args.contrastive_entity_only,
    )
    tokenizer = LayoutLMv3TokenizerFast.from_pretrained(
        model_args.tokenizer_name if model_args.tokenizer_name else model_args.model_name_or_path,
        tokenizer_file=None,  # avoid loading from a cached file of the pre-trained model in another machine
        cache_dir=model_args.cache_dir,
        use_fast=True,
        add_prefix_space=True,
        revision=model_args.model_revision,
        use_auth_token=True if model_args.use_auth_token else None,
    )
    if getattr(data_args, "use_segment_head", False):
        # NEW: segment-level pooling + inter-segment context head.
        # See modeling_layoutlmv3_segment.py for the full design rationale.
        from layoutlmft.models.layoutlmv3.modeling_layoutlmv3_segment import (
            LayoutLMv3ForSegmentTokenClassification,
        )
        model = LayoutLMv3ForSegmentTokenClassification.from_pretrained(
            model_args.model_name_or_path,
            from_tf=bool(".ckpt" in model_args.model_name_or_path),
            config=config,
            cache_dir=model_args.cache_dir,
            revision=model_args.model_revision,
            use_auth_token=True if model_args.use_auth_token else None,
            ignore_mismatched_sizes=True,
        )
    else:
        model = LayoutLMv3ForTokenClassification.from_pretrained(
            model_args.model_name_or_path,
            from_tf=bool(".ckpt" in model_args.model_name_or_path),
            config=config,
            cache_dir=model_args.cache_dir,
            revision=model_args.model_revision,
            use_auth_token=True if model_args.use_auth_token else None,
            ignore_mismatched_sizes=True,
        )

    # Tokenizer check: this script requires a fast tokenizer.
    if not isinstance(tokenizer, PreTrainedTokenizerFast):
        raise ValueError(
            "This example script only works for models that have a fast tokenizer. Checkout the big table of models "
            "at https://huggingface.co/transformers/index.html#bigtable to find the model types that meet this "
            "requirement"
        )

    # Preprocessing the dataset
    # Padding strategy: True = dynamic per-batch longest padding (huge speedup with group_by_length)
    padding = "max_length" if data_args.pad_to_max_length else True

    if data_args.visual_embed:
        imagenet_default_mean_and_std = data_args.imagenet_default_mean_and_std
        mean = IMAGENET_INCEPTION_MEAN if not imagenet_default_mean_and_std else IMAGENET_DEFAULT_MEAN
        std = IMAGENET_INCEPTION_STD if not imagenet_default_mean_and_std else IMAGENET_DEFAULT_STD
        common_transform = Compose([
            # transforms.ColorJitter(0.4, 0.4, 0.4),
            # transforms.RandomHorizontalFlip(p=0.5),
            RandomResizedCropAndInterpolationWithTwoPic(
                size=data_args.input_size, interpolation=data_args.train_interpolation),
        ])
        import torch
        patch_transform = transforms.Compose([
            transforms.ToTensor(),
            transforms.Normalize(
                mean=torch.tensor(mean),
                std=torch.tensor(std))
        ])

    # Tokenize all texts and align the labels with them.
    def tokenize_and_align_labels(examples, augmentation=False):
        tokenized_inputs = tokenizer(
            examples[text_column_name],
            padding=False,
            truncation=True,
            return_overflowing_tokens=True,
            is_split_into_words=True,
        )

        labels = []
        bboxes = []
        images = []
        seg_ids = []
        line_ids_all = []    # NEW
        block_ids_all = []   # NEW
        column_ids_all = []
        entity_ids_all = []

        # Thêm vào tokenize_and_align_labels, cùng chỗ tính label_ids
        def compute_entity_ids(label_ids_aligned, label_list):
            """Gán 1 ID duy nhất cho mỗi entity liên tục, dựa trên chuỗi nhãn thật
            (không suy luận theo số chẵn/lẻ) -> tổng quát cho mọi dataset/label order."""
            entity_ids = []
            current_id = -1
            prev_type = None  # None nghĩa là đang ở "O" hoặc đầu chuỗi
            for lid in label_ids_aligned:
                if lid == -100:
                    entity_ids.append(-1)
                    continue
                label_str = label_list[lid]
                if label_str == "O":
                    entity_ids.append(-1)
                    prev_type = None
                    continue
                prefix, etype = label_str.split("-", 1)  # "B"/"I", "QUESTION"/...
                if prefix == "B" or etype != prev_type:
                    current_id += 1
                entity_ids.append(current_id)
                prev_type = etype
            return entity_ids
        
        # Helper function để tính line_ids từ bbox
        def compute_line_ids(bboxes, y_threshold=10):
            """Gom các token có y_center gần nhau thành cùng 1 dòng"""
            if not bboxes:
                return []
            # Tính y_center của mỗi bbox
            y_centers = [(box[1] + box[3]) / 2 for box in bboxes]
            # Sắp xếp và gom cụm
            lines = []
            current_line = 0
            lines.append(current_line)
            for i in range(1, len(y_centers)):
                if abs(y_centers[i] - y_centers[i-1]) > y_threshold:
                    current_line += 1
                lines.append(current_line)
            return lines
        
        # Helper function để tính block_ids từ bbox
        def compute_block_ids(bboxes, x_threshold=50, y_threshold=30):
            """Gom các token gần nhau thành cùng 1 block (dựa trên khoảng cách XY)"""
            if not bboxes:
                return []
            # Tính center của mỗi bbox
            centers = [((box[0] + box[2]) / 2, (box[1] + box[3]) / 2) for box in bboxes]
            # Gán block ID đơn giản: các token có khoảng cách <= threshold
            blocks = []
            current_block = 0
            blocks.append(current_block)
            for i in range(1, len(centers)):
                # Tính khoảng cách từ token hiện tại đến token trước
                dx = centers[i][0] - centers[i-1][0]
                dy = centers[i][1] - centers[i-1][1]
                if abs(dx) > x_threshold or abs(dy) > y_threshold:
                    current_block += 1
                blocks.append(current_block)
            return blocks
        def compute_column_ids(bboxes, x_threshold=50):
            """Gom các token theo cột dựa trên x_center"""
            if not bboxes:
                return []
            # Tính x_center của mỗi token
            x_centers = [(box[0] + box[2]) / 2 for box in bboxes]
            
            # Sắp xếp các token theo x_center
            columns = []
            current_col = 0
            columns.append(current_col)
            
            for i in range(1, len(x_centers)):
                # Nếu khoảng cách x lớn hơn ngưỡng → cột mới
                if abs(x_centers[i] - x_centers[i-1]) > x_threshold:
                    current_col += 1
                columns.append(current_col)
            return columns
        
        for batch_index in range(len(tokenized_inputs["input_ids"])):
            word_ids = tokenized_inputs.word_ids(batch_index=batch_index)
            org_batch_index = tokenized_inputs["overflow_to_sample_mapping"][batch_index]

            label = examples[label_column_name][org_batch_index]
            bbox = examples["bboxes"][org_batch_index]

            # NEW: Tính line_ids và block_ids cho các token gốc
            line_ids_orig = compute_line_ids(bbox)
            block_ids_orig = compute_block_ids(bbox)
            column_ids_orig = compute_column_ids(bbox, x_threshold=50)

            # NEW: recover segment boundaries (always compute when building shared .pt cache)
            word_seg_id = None
            if getattr(data_args, "use_segment_head", False) or build_pt_cache:
                word_seg_id = []
                seg_counter = -1
                prev_bbox_tuple = None
                for wb in bbox:
                    wb_tuple = tuple(wb)
                    if wb_tuple != prev_bbox_tuple:
                        seg_counter += 1
                        prev_bbox_tuple = wb_tuple
                    word_seg_id.append(seg_counter)

            previous_word_idx = None
            label_ids = []
            bbox_inputs = []
            seg_id_inputs = []
            line_ids_aligned = []    # NEW
            block_ids_aligned = []   # NEW
            column_ids_aligned = []
            
            for word_idx in word_ids:
                if word_idx is None:
                    # Special tokens
                    label_ids.append(-100)
                    bbox_inputs.append([0, 0, 0, 0])
                    if word_seg_id is not None:
                        seg_id_inputs.append(-1)
                    line_ids_aligned.append(-1)     # NEW
                    block_ids_aligned.append(-1)    # NEW
                    column_ids_aligned.append(-1)
                elif word_idx != previous_word_idx:
                    # First token of a word
                    label_ids.append(label_to_id[label[word_idx]])
                    bbox_inputs.append(bbox[word_idx])
                    if word_seg_id is not None:
                        seg_id_inputs.append(word_seg_id[word_idx])
                    line_ids_aligned.append(line_ids_orig[word_idx])     # NEW
                    block_ids_aligned.append(block_ids_orig[word_idx])   # NEW
                    column_ids_aligned.append(column_ids_orig[word_idx])
                else:
                    # Subsequent tokens of the same word
                    label_ids.append(label_to_id[label[word_idx]] if data_args.label_all_tokens else -100)
                    bbox_inputs.append(bbox[word_idx])
                    if word_seg_id is not None:
                        seg_id_inputs.append(word_seg_id[word_idx])
                    line_ids_aligned.append(line_ids_orig[word_idx])     # NEW
                    block_ids_aligned.append(block_ids_orig[word_idx])   # NEW
                    column_ids_aligned.append(column_ids_orig[word_idx])
                previous_word_idx = word_idx
                
            labels.append(label_ids)
            bboxes.append(bbox_inputs)
            if word_seg_id is not None:
                seg_ids.append(seg_id_inputs)
            line_ids_all.append(line_ids_aligned)     # NEW
            block_ids_all.append(block_ids_aligned)   # NEW
            column_ids_all.append(column_ids_aligned)

            entity_ids_aligned = compute_entity_ids(label_ids, label_list)  # NEW
            entity_ids_all.append(entity_ids_aligned)

            if data_args.visual_embed:
                ipath = examples["image_path"][org_batch_index]
                img = pil_loader(ipath)
                for_patches, _ = common_transform(img, augmentation=augmentation)
                patch = patch_transform(for_patches)
                images.append(patch)

        tokenized_inputs["labels"] = labels
        tokenized_inputs["bbox"] = bboxes
        tokenized_inputs["line_ids"] = line_ids_all    # NEW
        tokenized_inputs["block_ids"] = block_ids_all  # NEW
        tokenized_inputs["column_ids"] = column_ids_all
        tokenized_inputs["entity_ids"] = entity_ids_all  # NEW

        if getattr(data_args, "use_segment_head", False) or build_pt_cache:
            tokenized_inputs["seg_id"] = seg_ids
        if data_args.visual_embed:
            tokenized_inputs["images"] = images

        return tokenized_inputs

    if not use_pt_cache:
        if training_args.do_train:
            if "train" not in datasets:
                raise ValueError("--do_train requires a train dataset")
            train_dataset = datasets["train"]
            if data_args.max_train_samples is not None:
                train_dataset = train_dataset.select(range(data_args.max_train_samples))
            train_dataset = train_dataset.map(
                tokenize_and_align_labels,
                batched=True,
                remove_columns=remove_columns,
                num_proc=data_args.preprocessing_num_workers,
                load_from_cache_file=not data_args.overwrite_cache,
            )

        if training_args.do_eval:
            if data_args.use_heldout_val and "validation" in datasets:
                validation_name = "validation"
            elif "validation" in datasets and data_args.use_heldout_val:
                validation_name = "validation"
            else:
                validation_name = "test"
            if validation_name not in datasets:
                raise ValueError(f"--do_eval requires a '{validation_name}' dataset")
            eval_dataset = datasets[validation_name]
            if data_args.max_val_samples is not None:
                eval_dataset = eval_dataset.select(range(data_args.max_val_samples))
            eval_dataset = eval_dataset.map(
                tokenize_and_align_labels,
                batched=True,
                remove_columns=remove_columns,
                num_proc=data_args.preprocessing_num_workers,
                load_from_cache_file=not data_args.overwrite_cache,
            )

        if training_args.do_predict:
            if "test" not in datasets:
                raise ValueError("--do_predict requires a test dataset")
            if (
                training_args.do_eval
                and not data_args.use_heldout_val
                and data_args.max_val_samples == data_args.max_test_samples
            ):
                # Legacy mode: eval already mapped datasets["test"] identically -> reuse
                test_dataset = eval_dataset
            else:
                test_dataset = datasets["test"]
                if data_args.max_test_samples is not None:
                    test_dataset = test_dataset.select(range(data_args.max_test_samples))
                test_dataset = test_dataset.map(
                    tokenize_and_align_labels,
                    batched=True,
                    remove_columns=remove_columns,
                    num_proc=data_args.preprocessing_num_workers,
                    load_from_cache_file=not data_args.overwrite_cache,
                )

        if build_pt_cache and not os.path.isfile(pt_cache_file):
            os.makedirs(pt_dir, exist_ok=True)
            keep_pt_keys = [
                "input_ids",
                "attention_mask",
                "bbox",
                "labels",
                "line_ids",
                "block_ids",
                "column_ids",
                "seg_id",
                "entity_ids",
                "images",
            ]

            def _to_tensor_list(hf_ds):
                out_list = []
                for idx in range(len(hf_ds)):
                    row = hf_ds[idx]
                    item = {}
                    for k in keep_pt_keys:
                        if k not in row:
                            continue
                        dt = torch.float16 if k == "images" else torch.long
                        item[k] = torch.as_tensor(row[k], dtype=dt)
                    out_list.append(item)
                return out_list

            t_save = time.time()
            blob = {
                "label_list": list(label_list),
                "train": _to_tensor_list(train_dataset) if training_args.do_train else [],
                "eval": _to_tensor_list(eval_dataset) if training_args.do_eval else [],
                "test": _to_tensor_list(test_dataset) if training_args.do_predict else [],
            }
            tmp_pt = pt_cache_file + ".tmp"
            torch.save(blob, tmp_pt)
            os.replace(tmp_pt, pt_cache_file)
            mb = os.path.getsize(pt_cache_file) / (1024.0 * 1024.0)
            print(
                f"[PT-CACHE] Saved {pt_cache_file} ({mb:.1f} MB, "
                f"train={len(blob['train'])}, eval={len(blob['eval'])}, test={len(blob['test'])}) "
                f"in {time.time() - t_save:.2f}s",
                flush=True,
            )
            if exit_after_pt_cache:
                return

    # GPU-VRAM-resident dataset cache + fast HBM2e collator for high-VRAM / narrow-PCIe GPUs (e.g. CMP 170HX 64GB)
    use_vram_cache = (
        bool(data_args.cache_dataset_in_vram)
        and torch.cuda.is_available()
        and training_args.n_gpu == 1
    )

    if use_vram_cache:
        valid_fwd_keys = set(inspect.signature(model.forward).parameters.keys())
        cache_device = training_args.device

        class GPUCachedDataset(torch.utils.data.Dataset):
            def __init__(self, hf_dataset, device, keep_keys, split_name=""):
                t0 = time.time()
                self.samples = []
                # Read default Arrow rows directly (100% compatible with both NumPy 1.x and NumPy 2.x)
                n = len(hf_dataset)
                for idx in range(n):
                    row = hf_dataset[idx]
                    sample = {}
                    for k in keep_keys:
                        if k not in row:
                            continue
                        val = row[k]
                        if k == "images":
                            if isinstance(val, torch.Tensor):
                                t = val.to(device=device, dtype=torch.float16, non_blocking=True)
                            else:
                                arr = np.asarray(val, dtype=np.float16)
                                t = torch.from_numpy(arr).to(device=device, non_blocking=True)
                        else:
                            if isinstance(val, torch.Tensor):
                                t = val.to(device=device, dtype=torch.long, non_blocking=True)
                            else:
                                arr = np.asarray(val, dtype=np.int64)
                                t = torch.from_numpy(arr).to(device=device, non_blocking=True)
                        sample[k] = t
                    self.samples.append(sample)
                torch.cuda.synchronize(device)
                vram_mb = sum(
                    t.element_size() * t.nelement()
                    for s in self.samples
                    for t in s.values()
                ) / (1024.0 * 1024.0)
                print(
                    f"[VRAM-CACHE] Loaded {split_name} ({n} docs) directly into {device} HBM2e: "
                    f"{vram_mb:.1f} MB in {time.time() - t0:.2f}s",
                    flush=True,
                )

            def __len__(self):
                return len(self.samples)

            def __getitem__(self, idx):
                return self.samples[idx]

        class GPUFastCollator:
            def __init__(
                self,
                pad_token_id: int,
                pad_to_max_length: bool = False,
                max_length: int = 512,
                pad_to_multiple_of: Optional[int] = 8,
            ):
                self.pad_token_id = int(pad_token_id)
                self.pad_to_max_length = bool(pad_to_max_length)
                self.max_length = int(max_length)
                self.pad_to_multiple_of = pad_to_multiple_of

            def __call__(self, features):
                B = len(features)
                dev = features[0]["input_ids"].device
                raw_max = max(int(f["input_ids"].shape[0]) for f in features)
                if self.pad_to_max_length:
                    seq_len = self.max_length
                else:
                    seq_len = raw_max
                    if self.pad_to_multiple_of:
                        m = self.pad_to_multiple_of
                        seq_len = ((seq_len + m - 1) // m) * m
                    seq_len = min(self.max_length, seq_len)

                batch = {}
                keys = features[0].keys()
                neg_one_keys = {"line_ids", "block_ids", "column_ids", "seg_id", "entity_ids"}

                for k in keys:
                    if k == "images":
                        # Stored as FP16 in VRAM (2x smaller); cast to FP32 in HBM2e (~12us) for AMP/non-AMP safety
                        batch["images"] = torch.stack([f["images"] for f in features], dim=0).float()
                    elif k == "bbox":
                        out = torch.zeros((B, seq_len, 4), dtype=torch.long, device=dev)
                        for i, f in enumerate(features):
                            L = min(int(f["bbox"].shape[0]), seq_len)
                            out[i, :L] = f["bbox"][:L]
                        batch["bbox"] = out
                    else:
                        if k == "input_ids":
                            pad_val = self.pad_token_id
                        elif k == "labels":
                            pad_val = -100
                        elif k in neg_one_keys:
                            pad_val = -1
                        else:
                            pad_val = 0
                        out = torch.full((B, seq_len), pad_val, dtype=torch.long, device=dev)
                        for i, f in enumerate(features):
                            L = min(int(f[k].shape[0]), seq_len)
                            out[i, :L] = f[k][:L]
                        batch[k] = out

                if "images" in batch:
                    img_size = int(batch["images"].shape[-1])
                    image_len = (img_size // 16) * (img_size // 16) + 1
                    if "attention_mask" in batch:
                        vis_mask = torch.ones((B, image_len), dtype=torch.long, device=dev)
                        batch["attention_mask"] = torch.cat([batch["attention_mask"], vis_mask], dim=1)
                    if "labels" in batch:
                        vis_lbl = torch.full((B, image_len), -100, dtype=torch.long, device=dev)
                        batch["labels"] = torch.cat([batch["labels"], vis_lbl], dim=1)
                    for nk in neg_one_keys:
                        if nk in batch:
                            vis_neg = torch.full((B, image_len), -1, dtype=torch.long, device=dev)
                            batch[nk] = torch.cat([batch[nk], vis_neg], dim=1)

                return batch

        if training_args.do_train:
            train_dataset = GPUCachedDataset(train_dataset, cache_device, valid_fwd_keys, split_name="train")
        if training_args.do_eval:
            eval_dataset = GPUCachedDataset(eval_dataset, cache_device, valid_fwd_keys, split_name="eval")
        if training_args.do_predict:
            if (
                training_args.do_eval
                and not data_args.use_heldout_val
                and data_args.max_val_samples == data_args.max_test_samples
            ):
                test_dataset = eval_dataset
            else:
                test_dataset = GPUCachedDataset(test_dataset, cache_device, valid_fwd_keys, split_name="test")

        data_collator = GPUFastCollator(
            pad_token_id=tokenizer.pad_token_id if tokenizer.pad_token_id is not None else 1,
            pad_to_max_length=data_args.pad_to_max_length,
            max_length=512,
            pad_to_multiple_of=8 if training_args.fp16 else None,
        )
        # CUDA-resident tensors must use single-process DataLoader (zero IPC / zero PCIe transfer!)
        training_args.dataloader_num_workers = 0
        training_args.dataloader_pin_memory = False
    else:
        # Standard CPU Data collator fallback
        data_collator = DataCollatorForKeyValueExtraction(
            tokenizer,
            pad_to_multiple_of=8 if training_args.fp16 else None,
            padding=padding,
            max_length=512,
        )

    # ====== KIỂM TRA BATCH DATA ======
    if training_args.do_train and not data_args.skip_batch_debug:
        from torch.utils.data import DataLoader
        temp_dataloader = DataLoader(
            train_dataset,
            batch_size=2,
            collate_fn=data_collator,
            shuffle=False
        )

        # Lấy 1 batch
        batch = next(iter(temp_dataloader))

        # Kiểm tra các keys trong batch
        print("=" * 50)
        print("KEYS IN BATCH:", batch.keys())
        print("=" * 50)

        # Kiểm tra line_ids và block_ids có tồn tại không
        if "line_ids" in batch:
            print(f"✅ line_ids shape: {batch['line_ids'].shape}")
            print(f"   line_ids sample: {batch['line_ids'][0][:10]}")  # 10 token đầu
        else:
            print("❌ line_ids NOT FOUND in batch!")

        if "block_ids" in batch:
            print(f"✅ block_ids shape: {batch['block_ids'].shape}")
            print(f"   block_ids sample: {batch['block_ids'][0][:10]}")
        else:
            print("❌ block_ids NOT FOUND in batch!")

        # Kiểm tra seg_id có bị xóa không
        if "seg_id" in batch:
            print(f"✅ seg_id shape: {batch['seg_id'].shape}")
        else:
            print("⚠️ seg_id NOT FOUND (có thể bị xóa trong data_collator)")

        print("=" * 50)
    # ====== KẾT THÚC KIỂM TRA ======

    # Offline seqeval metrics (zero GitHub/HuggingFace network dependency; identical to load_metric('seqeval'))
    last_eval_diagnostics = {"data": None}

    def _compute_seqeval_offline(predictions_list, references_list):
        report = seqeval_classification_report(
            references_list,
            predictions_list,
            output_dict=True,
            zero_division=0,
        )
        scores = {}
        for k, v in report.items():
            if isinstance(v, dict) and k not in ("micro avg", "macro avg", "weighted avg"):
                scores[k] = {
                    "precision": float(v["precision"]),
                    "recall": float(v["recall"]),
                    "f1": float(v["f1-score"]),
                    "number": int(v["support"]),
                }
        scores["overall_precision"] = float(seqeval_precision_score(references_list, predictions_list, zero_division=0))
        scores["overall_recall"] = float(seqeval_recall_score(references_list, predictions_list, zero_division=0))
        scores["overall_f1"] = float(seqeval_f1_score(references_list, predictions_list, zero_division=0))
        scores["overall_accuracy"] = float(seqeval_accuracy_score(references_list, predictions_list))
        return scores

    def compute_metrics(p):
        predictions, labels = p
        predictions = np.argmax(predictions, axis=2)

        # Remove ignored index (special tokens)
        true_predictions = [
            [label_list[p] for (p, l) in zip(prediction, label) if l != -100]
            for prediction, label in zip(predictions, labels)
        ]
        true_labels = [
            [label_list[l] for (p, l) in zip(prediction, label) if l != -100]
            for prediction, label in zip(predictions, labels)
        ]

        results = _compute_seqeval_offline(true_predictions, true_labels)
        diag = compute_confusion_and_sequence_metrics(
            true_labels=true_labels,
            true_predictions=true_predictions,
            label_list=label_list,
            dataset_name=data_args.dataset_name or "",
        )
        last_eval_diagnostics["data"] = diag

        final_results = {
            "precision": results["overall_precision"],
            "recall": results["overall_recall"],
            "f1": results["overall_f1"],
            "accuracy": results["overall_accuracy"],
        }
        # Merge sequence-task accuracy scalars (micro/entity/doc/exact/positional quartiles)
        final_results.update(diag["flat_scalars"])

        if data_args.return_entity_level_metrics:
            # Unpack nested per-class dictionaries while preserving top-level precision/recall/f1/accuracy
            for key, value in results.items():
                if isinstance(value, dict):
                    for n, v in value.items():
                        final_results[f"{key}_{n}"] = v
                else:
                    final_results[key] = value
        return final_results
    import torch
    # CustomTrainer with 3-tier LR separation (backbone / contrastive projectors / task+SCM heads)
    # and proper LayerNorm/bias weight-decay exclusion.
    class CustomTrainer(Trainer):
        def create_optimizer(self):
            if self.optimizer is None:
                no_decay = ["bias", "LayerNorm.weight", "layer_norm.weight"]
                wd = self.args.weight_decay

                def split_decay(named_params):
                    decay_p = [p for n, p in named_params if not any(nd in n for nd in no_decay)]
                    nodecay_p = [p for n, p in named_params if any(nd in n for nd in no_decay)]
                    return decay_p, nodecay_p

                backbone_named = [
                    (n, p) for n, p in self.model.named_parameters()
                    if "layoutlmv3" in n and p.requires_grad
                ]
                contrastive_named = [
                    (n, p) for n, p in self.model.named_parameters()
                    if "layoutlmv3" not in n and "contrastive_" in n and p.requires_grad
                ]
                head_named = [
                    (n, p) for n, p in self.model.named_parameters()
                    if "layoutlmv3" not in n and "contrastive_" not in n and p.requires_grad
                ]

                optimizer_grouped_parameters = []
                for named_group, group_lr in [
                    (backbone_named, self.args.learning_rate),
                    (contrastive_named, model_args.contrastive_lr),
                    (head_named, model_args.head_lr),
                ]:
                    dec, nodec = split_decay(named_group)
                    if dec:
                        optimizer_grouped_parameters.append(
                            {"params": dec, "lr": group_lr, "weight_decay": wd}
                        )
                    if nodec:
                        optimizer_grouped_parameters.append(
                            {"params": nodec, "lr": group_lr, "weight_decay": 0.0}
                        )

                adamw_kwargs = {
                    "betas": (self.args.adam_beta1, self.args.adam_beta2),
                    "eps": self.args.adam_epsilon,
                }
                if torch.cuda.is_available() and "fused" in inspect.signature(torch.optim.AdamW).parameters:
                    adamw_kwargs["fused"] = True
                self.optimizer = torch.optim.AdamW(optimizer_grouped_parameters, **adamw_kwargs)
            return self.optimizer

    # Callback to print real-time step progress, loss, and estimated time to finish (ETA),
    # drive contrastive loss warmup progress, and retain the best eval_f1 state in RAM.
    class RealTimeETACallback(TrainerCallback):
        def __init__(self):
            self.start_time = None
            self.best_f1 = -1.0
            self.best_step = 0
            self.best_state_dict = None
            self.last_state_dict = None

        def on_train_begin(self, args, state, control, model=None, **kwargs):
            self.start_time = time.time()
            target_model = model.module if hasattr(model, "module") else model
            if target_model is not None and hasattr(target_model, "set_training_progress"):
                target_model.set_training_progress(0.0)
            print(f"[REALTIME] Training started | max_steps={state.max_steps}", flush=True)

        def on_step_begin(self, args, state, control, model=None, **kwargs):
            target_model = model.module if hasattr(model, "module") else model
            if target_model is not None and hasattr(target_model, "set_training_progress"):
                progress = float(state.global_step + 1) / float(max(state.max_steps, 1))
                target_model.set_training_progress(progress)

        def on_step_end(self, args, state, control, **kwargs):
            if state.global_step % 20 == 0 or state.global_step == state.max_steps:
                elapsed = time.time() - self.start_time
                steps_done = max(state.global_step, 1)
                sec_per_step = elapsed / steps_done
                remaining_sec = max(0.0, (state.max_steps - steps_done) * sec_per_step)
                pct = 100.0 * steps_done / max(state.max_steps, 1)
                print(
                    f"[REALTIME] Step {steps_done}/{state.max_steps} ({pct:.1f}%) | "
                    f"Elapsed: {elapsed:.1f}s | ETA: {remaining_sec:.1f}s ({remaining_sec/60.0:.2f} min)",
                    flush=True,
                )

        def on_evaluate(self, args, state, control, metrics=None, model=None, **kwargs):
            if metrics and model is not None and "eval_f1" in metrics:
                cur_f1 = float(metrics["eval_f1"])
                if cur_f1 >= self.best_f1:
                    self.best_f1 = cur_f1
                    self.best_step = state.global_step
                    # Keep best weights in GPU HBM2e on >=30GB GPUs (e.g. 64GB CMP 170HX) to avoid slow PCIe copies
                    keep_on_gpu = (
                        torch.cuda.is_available()
                        and (torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)) >= 30.0
                    )
                    if keep_on_gpu:
                        self.best_state_dict = {
                            k: v.detach().clone() for k, v in model.state_dict().items()
                        }
                        loc = "GPU VRAM"
                    else:
                        self.best_state_dict = {
                            k: v.detach().cpu().clone() for k, v in model.state_dict().items()
                        }
                        loc = "CPU RAM"
                    print(
                        f"[BEST-CHECKPOINT] Step {self.best_step}: eval_f1={self.best_f1*100:.2f}% cached in {loc}",
                        flush=True,
                    )

        def on_train_end(self, args, state, control, model=None, **kwargs):
            # Preserve exact final-step (T_max) weights so we can also report zero-selection test metrics
            if model is not None and data_args.use_heldout_val:
                keep_on_gpu = (
                    torch.cuda.is_available()
                    and (torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)) >= 30.0
                )
                if keep_on_gpu:
                    self.last_state_dict = {k: v.detach().clone() for k, v in model.state_dict().items()}
                else:
                    self.last_state_dict = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            if self.best_state_dict is not None and model is not None:
                model.load_state_dict(self.best_state_dict)
                print(
                    f"[BEST-RAM-CHECKPOINT] Restored best model from step {self.best_step} (eval_f1={self.best_f1*100:.2f}%)",
                    flush=True,
                )
                self.best_state_dict = None

    eta_callback = RealTimeETACallback()

    # Khởi tạo Trainer bằng CustomTrainer vừa tạo thay vì Trainer mặc định
    trainer = CustomTrainer(
        model=model,
        args=training_args,
        train_dataset=train_dataset if training_args.do_train else None,
        eval_dataset=eval_dataset if training_args.do_eval else None,
        tokenizer=tokenizer,
        data_collator=data_collator,
        compute_metrics=compute_metrics,
        callbacks=[eta_callback],
    )

    # Training
    if training_args.do_train:
        checkpoint = last_checkpoint if last_checkpoint else None
        train_result = trainer.train(resume_from_checkpoint=checkpoint)
        metrics = train_result.metrics
        if data_args.save_best_checkpoint and trainer.is_world_process_zero():
            best_dir = os.path.join(training_args.output_dir, "best_model")
            trainer.save_model(best_dir)
            logger.info(f"[BEST-CHECKPOINT] Saved best-val model to {best_dir}")
        elif os.environ.get("SKIP_SAVE_MODEL_BIN", "1") != "1":
            trainer.save_model()  # Saves the tokenizer too for easy upload

        max_train_samples = (
            data_args.max_train_samples if data_args.max_train_samples is not None else len(train_dataset)
        )
        metrics["train_samples"] = min(max_train_samples, len(train_dataset))
        metrics["best_val_step"] = int(eta_callback.best_step)
        metrics["best_val_f1"] = float(eta_callback.best_f1)

        trainer.log_metrics("train", metrics)
        trainer.save_metrics("train", metrics)
        trainer.save_state()

    # Evaluation (on validation split when use_heldout_val=True)
    if training_args.do_eval:
        logger.info("*** Evaluate ***")

        metrics = trainer.evaluate()

        max_val_samples = data_args.max_val_samples if data_args.max_val_samples is not None else len(eval_dataset)
        metrics["eval_samples"] = min(max_val_samples, len(eval_dataset))
        metrics["best_val_step"] = int(eta_callback.best_step)

        trainer.log_metrics("eval", metrics)
        trainer.save_metrics("eval", metrics)

        if trainer.is_world_process_zero() and last_eval_diagnostics["data"] is not None:
            val_diag_name = "val_confusion_and_sequence_metrics.json" if data_args.use_heldout_val else "confusion_and_sequence_metrics.json"
            diag_path = os.path.join(training_args.output_dir, val_diag_name)
            with open(diag_path, "w", encoding="utf-8") as df:
                json.dump(last_eval_diagnostics["data"], df, indent=2)
            logger.info(f"Saved confusion matrix & sequence accuracy diagnostics to {diag_path}")

    # Predict (untouched test split)
    if training_args.do_predict:
        logger.info("*** Predict (Best-Val Checkpoint) ***")

        predictions, labels, metrics = trainer.predict(test_dataset)
        predictions = np.argmax(predictions, axis=2)

        # Remove ignored index (special tokens)
        true_predictions = [
            [label_list[p] for (p, l) in zip(prediction, label) if l != -100]
            for prediction, label in zip(predictions, labels)
        ]
        true_labels = [
            [label_list[l] for (p, l) in zip(prediction, label) if l != -100]
            for prediction, label in zip(predictions, labels)
        ]

        metrics["test_samples"] = len(test_dataset)
        metrics["best_val_step"] = int(eta_callback.best_step)
        metrics["best_val_f1"] = float(eta_callback.best_f1)
        trainer.log_metrics("test", metrics)
        trainer.save_metrics("test", metrics)

        # Save predictions, aligned gold labels (matches sliding windows 1:1), and untouched test diagnostics
        output_test_predictions_file = os.path.join(training_args.output_dir, "test_predictions.txt")
        output_test_gold_file = os.path.join(training_args.output_dir, "test_gold_labels.txt")
        if trainer.is_world_process_zero():
            with open(output_test_predictions_file, "w") as writer:
                for prediction in true_predictions:
                    writer.write(" ".join(prediction) + "\n")
            with open(output_test_gold_file, "w") as gwriter:
                for gold_seq in true_labels:
                    gwriter.write(" ".join(gold_seq) + "\n")
            test_diag = compute_confusion_and_sequence_metrics(
                true_labels=true_labels,
                true_predictions=true_predictions,
                label_list=label_list,
                dataset_name=data_args.dataset_name or "",
            )
            for out_name in ["confusion_and_sequence_metrics.json", "test_confusion_and_sequence_metrics.json"]:
                diag_path = os.path.join(training_args.output_dir, out_name)
                with open(diag_path, "w", encoding="utf-8") as df:
                    json.dump(test_diag, df, indent=2)

        # Optional secondary untouched-test evaluation at final step T_max (zero checkpoint selection)
        if data_args.use_heldout_val and eta_callback.last_state_dict is not None:
            logger.info("*** Predict (Fixed Final-Step T_max Checkpoint) ***")
            model.load_state_dict(eta_callback.last_state_dict)
            eta_callback.last_state_dict = None
            _, _, last_metrics = trainer.predict(test_dataset)
            if trainer.is_world_process_zero():
                last_out_path = os.path.join(training_args.output_dir, "test_final_step_results.json")
                with open(last_out_path, "w", encoding="utf-8") as lf:
                    json.dump(last_metrics, lf, indent=2)
                logger.info(f"[CLEAN-VAL] Saved final-step T_max test metrics to {last_out_path}")


def _mp_fn(index):
    # For xla_spawn (TPUs)
    main()


if __name__ == "__main__":
    main()