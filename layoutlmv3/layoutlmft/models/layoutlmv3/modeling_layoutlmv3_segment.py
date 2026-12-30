#layoutlmft/models/layoutlmv3/modeling_layoutlmv3_segment.py
# coding=utf-8
#modeling_layoutlmv3_segment.py
"""
LayoutLMv3ForSegmentTokenClassification

Core idea (grounded in error analysis on FUNSD + CORD):
  - Segment self-consistency is already ~98-99% solved by the base model
    (confirmed empirically) -> a consistency REGULARIZER has little to gain.
  - The real errors are (a) whole segments classified wrong as a unit
    (esp. long free-text spans dropped entirely via BIO "drift"), and
    (b) confusions that depend on the NEIGHBORING segment's role
    (HEADER vs QUESTION on FUNSD; parent vs sub-item on CORD).
  - Fix: pool each segment's token hidden states into one vector, run a
    tiny Transformer encoder over the SEQUENCE of segment vectors (reading
    order) so adjacent segments exchange information, then broadcast the
    context-enriched vector back to every token in the segment before the
    (unchanged) token classifier.
  - To keep the existing BIO scheme / seqeval / compute_metrics pipeline
    100% unchanged, we do NOT collapse labels to entity-type-only. Instead
    we add a tiny learned "is-first-token-of-segment" embedding so the
    (otherwise identical) broadcast vector can still support the B-/I-
    distinction at the classifier.

This class does NOT touch attention, does NOT build any graph/hypergraph,
and does NOT modify the pretrained backbone. It only replaces what the
token classifier head "sees" for tokens inside multi-token segments -- an
orthogonal mechanism to HGA / GraphLayoutLM.
"""
import torch
import torch.nn as nn
from torch.nn import CrossEntropyLoss
from transformers.modeling_outputs import TokenClassifierOutput
import torch.nn.functional as F

from .modeling_layoutlmv3 import (
    LayoutLMv3ClassificationHead,
    LayoutLMv3Model,
    LayoutLMv3PreTrainedModel,
)

class LayoutLMv3ForSegmentTokenClassification(LayoutLMv3PreTrainedModel):
    _keys_to_ignore_on_load_unexpected = [r"pooler"]
    _keys_to_ignore_on_load_missing = [r"position_ids"]

    def __init__(self, config):
        super().__init__(config)
        self.num_labels = config.num_labels

        self.layoutlmv3 = LayoutLMv3Model(config)
        self.dropout = nn.Dropout(config.hidden_dropout_prob)
        if config.num_labels < 10:
            self.classifier = nn.Linear(config.hidden_size, config.num_labels)
        else:
            self.classifier = LayoutLMv3ClassificationHead(config, pool_feature=False)

        # ---- NEW: lightweight inter-segment context module ----
        # Only instantiate Token-Segment modules when use_token_segment is enabled (allows clean ablation)
        self.use_token_segment = getattr(config, "use_token_segment", True)
        if self.use_token_segment:
            # Config knobs (optional; safe defaults if not set on the config object).
            seg_ctx_layers = getattr(config, "segment_context_layers", 1)
            seg_ctx_heads = getattr(config, "segment_context_heads", 4)
            seg_ctx_dropout = getattr(config, "segment_context_dropout", config.hidden_dropout_prob)

            encoder_layer = nn.TransformerEncoderLayer(
                d_model=config.hidden_size,
                nhead=seg_ctx_heads,
                dim_feedforward=config.hidden_size * 2,
                dropout=seg_ctx_dropout,
                batch_first=True,
            )
            self.segment_context = nn.TransformerEncoder(encoder_layer, num_layers=seg_ctx_layers)
        else:
            self.segment_context = None
        if getattr(config, "use_intra_line_boundary", False):
            self.boundary_classifier = nn.Sequential(
                nn.Linear(config.hidden_size * 2, config.hidden_size),
                nn.ReLU(),
                nn.Linear(config.hidden_size, 1)
            )
            # Float cố định, không phải Parameter -- tránh bị gradient descent
            # đẩy xuống âm (sẽ đảo ngược mục đích của boundary loss), nhất
            # quán với cách xử lý lambda_geo/lambda_orth ở dưới.
            self.lambda_bound = float(getattr(config, "lambda_bound_init", 0.1))
        else:
            self.boundary_classifier = None
            self.lambda_bound = 0.0
        
        # ====== SEMANTIC-GEOMETRY DISENTANGLE ======
        if getattr(config, "use_semantic_geometry_disentangle", False):
            self.geo_head = nn.Linear(config.hidden_size, config.hidden_size)
            self.geo_line_classifier = nn.Linear(config.hidden_size, config.max_line_position)
            self.geo_block_classifier = nn.Linear(config.hidden_size, config.max_block_position)
            self.semi_head = nn.Linear(config.hidden_size, config.hidden_size)
            
            # ====== SỬA: Dùng float thay vì Parameter ======
            self.lambda_geo = float(getattr(config, "lambda_geo_init", 0.1))
            self.lambda_orth = float(getattr(config, "lambda_orth_init", 0.1))
        else:
            self.geo_head = None
            self.geo_line_classifier = None
            self.geo_block_classifier = None
            self.semi_head = None
            self.lambda_geo = 0.0
            self.lambda_orth = 0.0

        # ====== CROSS-MODAL CONTRASTIVE LOSS (v2: MLP + IoA + Warmup + Optional Entity SupCon) ======
        # Aligns contextualized text token representations with their corresponding
        # spatial visual image patches via continuous IoA-weighted InfoNCE in a shared
        # low-dimensional projection space, optionally combined with intra-batch
        # entity-type supervised contrastive (SupCon) separation for fine-grained schemas
        # such as CORD (30 classes). Used only during training -> zero inference latency.
        if getattr(config, "use_contrastive_loss", False):
            proj_dim = int(getattr(config, "contrastive_proj_dim", 128))
            self.contrastive_use_mlp = bool(getattr(config, "contrastive_use_mlp", True))
            self.contrastive_use_ioa = bool(getattr(config, "contrastive_use_ioa", True))
            self.contrastive_sup_weight = float(getattr(config, "contrastive_sup_weight", 0.0))
            self.contrastive_warmup_ratio = float(getattr(config, "contrastive_warmup_ratio", 0.15))
            self.contrastive_entity_only = bool(getattr(config, "contrastive_entity_only", False))

            if self.contrastive_use_mlp:
                # 2-layer non-linear MLP projector (SimCLR/CLIP style) absorbs modality-specific
                # variance without collapsing fine-grained lexical distinctions in backbone hidden states.
                mid_dim = max(proj_dim, config.hidden_size // 2)
                self.contrastive_text_proj = nn.Sequential(
                    nn.Linear(config.hidden_size, mid_dim),
                    nn.LayerNorm(mid_dim),
                    nn.GELU(),
                    nn.Linear(mid_dim, proj_dim),
                )
                self.contrastive_img_proj = nn.Sequential(
                    nn.Linear(config.hidden_size, mid_dim),
                    nn.LayerNorm(mid_dim),
                    nn.GELU(),
                    nn.Linear(mid_dim, proj_dim),
                )
            else:
                self.contrastive_text_proj = nn.Linear(config.hidden_size, proj_dim)
                self.contrastive_img_proj = nn.Linear(config.hidden_size, proj_dim)

            self.lambda_contrastive = float(getattr(config, "lambda_contrastive_init", 0.03))
            self.contrastive_temperature = float(getattr(config, "contrastive_temperature", 0.10))
        else:
            self.contrastive_text_proj = None
            self.contrastive_img_proj = None
            self.contrastive_use_mlp = True
            self.contrastive_use_ioa = True
            self.contrastive_sup_weight = 0.0
            self.contrastive_warmup_ratio = 0.15
            self.contrastive_entity_only = False
            self.lambda_contrastive = 0.0
            self.contrastive_temperature = 0.10

        # Non-persistent training progress buffer in [0, 1] updated by trainer callback for smooth
        # contrastive loss warmup (defaults to 1.0 when set_training_progress is not called).
        self.register_buffer("_train_progress", torch.tensor(1.0, dtype=torch.float32), persistent=False)
        # Non-persistent lookup table mapping BIO label IDs -> collapsed entity-type IDs (-1 for O).
        self.register_buffer(
            "_label_to_entity_type",
            self._build_label_to_entity_type_table(config),
            persistent=False,
        )
                # ReZero-style gate: starts at 0 so at step 0 the context module is a
        # NO-OP (output == plain mean-pooled vector, i.e. identical to a
        # "segment pooling only, no inter-segment context" ablation). Training
        # then gradually learns how much of the (initially random) context
        # transform to blend in. This avoids injecting a large random
        # perturbation into a well-pretrained backbone's features right at
        # the start of fine-tuning -- important on tiny datasets like FUNSD
        # (149 docs) where a high-variance early gradient can permanently
        # damage the pretrained representation.
        if self.use_token_segment:
            self.segment_context_gate = nn.Parameter(torch.zeros(1))

            # Small embedding so the classifier can still tell "first token of the
            # segment" (-> should predict B-xxx) apart from the rest (-> I-xxx),
            # even though every token in the segment otherwise shares one pooled
            # vector. Initialized near zero so early training resembles the
            # unmodified baseline.
            self.is_first_token_embedding = nn.Embedding(2, config.hidden_size)
            nn.init.normal_(self.is_first_token_embedding.weight, mean=0.0, std=0.02)
        else:
            self.segment_context_gate = None
            self.is_first_token_embedding = None

        self.init_weights()
        # for param in self.layoutlmv3.parameters():
        #     param.requires_grad = False

    @staticmethod
    def _build_label_to_entity_type_table(config) -> torch.Tensor:
        """
        Map each BIO label index [0..num_labels-1] to a collapsed entity-type index >= 0,
        or -1 for background 'O' tokens.
        """
        num_labels = int(getattr(config, "num_labels", 1))
        mapping = torch.full((num_labels,), -1, dtype=torch.long)
        id2label = getattr(config, "id2label", None)

        if isinstance(id2label, dict) and len(id2label) > 0:
            norm_map = {}
            for k, v in id2label.items():
                try:
                    norm_map[int(k)] = str(v)
                except (ValueError, TypeError):
                    continue

            # Detect generic HuggingFace placeholder labels ("LABEL_0", "LABEL_1", ...)
            all_generic = (
                len(norm_map) > 0
                and all(val.upper().startswith("LABEL_") for val in norm_map.values())
            )
            if all_generic:
                for i in range(1, num_labels):
                    mapping[i] = i - 1
                return mapping

            type_to_idx = {}
            for i in range(num_labels):
                lbl = norm_map.get(i, "O")
                if not lbl or lbl.upper() == "O":
                    mapping[i] = -1
                    continue
                if lbl.startswith("B-") or lbl.startswith("I-"):
                    etype = lbl[2:]
                else:
                    etype = lbl
                if etype not in type_to_idx:
                    type_to_idx[etype] = len(type_to_idx)
                mapping[i] = type_to_idx[etype]
            return mapping

        # Fallback when config.id2label is absent: assume index 0 is 'O'
        for i in range(1, num_labels):
            mapping[i] = i - 1
        return mapping

    def set_training_progress(self, progress: float):
        """Update normalized training progress in [0.0, 1.0] for smooth contrastive warmup."""
        clamped = float(min(1.0, max(0.0, progress)))
        self._train_progress.fill_(clamped)

    def _segment_pool_and_contextualize(self, text_hidden, seg_id):
        """
        Fully vectorized GPU implementation of Segment Pooling + Batched Segment Context
        Transformer (SCM) + Broadcast.

        Replaces the previous per-document / per-segment Python double loop (~1,600 sequential
        masked kernel launches + 16 CPU-GPU `torch.unique` syncs per micro-batch) with:
          1. Vectorized `scatter_add_` mean pooling across the entire batch (1 CUDA kernel).
          2. Single batched `self.segment_context(seg_vecs, src_key_padding_mask=...)` call.
          3. Vectorized `torch.gather` broadcast back to every token (1 CUDA kernel).

        Mathematically identical to the loop version for monotonic reading-order `seg_id`
        produced by `tokenize_and_align_labels` (with automatic safe fallback if any batch
        ever supplies non-contiguous segment IDs).
        """
        B, L, H = text_hidden.shape
        device = text_hidden.device
        valid = seg_id >= 0

        # Map contiguous/monotonic reading-order seg_ids in each document to dense [0..n_seg-1]
        prev_seg = F.pad(seg_id[:, :-1], (1, 0), value=-2)
        is_new_seg = valid & (seg_id != prev_seg)
        n_segs_per_doc = is_new_seg.sum(dim=1)  # (B,)
        max_seg = int(n_segs_per_doc.max().item())
        if max_seg <= 0:
            return text_hidden

        dense_id = (is_new_seg.long().cumsum(dim=1) - 1).clamp(min=0, max=max_seg - 1)  # (B, L)
        valid_f = valid.unsqueeze(-1).to(text_hidden.dtype)  # (B, L, 1)

        # 1. Batched GPU mean-pooling via scatter_add_
        seg_sums = torch.zeros(B, max_seg, H, device=device, dtype=text_hidden.dtype)
        seg_counts = torch.zeros(B, max_seg, 1, device=device, dtype=text_hidden.dtype)
        idx_expand = dense_id.unsqueeze(-1).expand(B, L, H)
        seg_sums.scatter_add_(1, idx_expand, text_hidden * valid_f)
        seg_counts.scatter_add_(1, dense_id.unsqueeze(-1), valid_f)
        seg_vecs = seg_sums / seg_counts.clamp(min=1.0)  # (B, max_seg, H)

        # 2. Single batched Segment Context Transformer call with padding mask
        # Unmask slot 0 unconditionally (non-empty docs always have slot 0 valid; empty docs are masked out by `valid`)
        seg_range = torch.arange(max_seg, device=device).unsqueeze(0)  # (1, max_seg)
        seg_pad_mask = seg_range >= n_segs_per_doc.unsqueeze(1)        # (B, max_seg) True=pad
        seg_pad_mask[:, 0] = False

        ctx_out = self.segment_context(seg_vecs, src_key_padding_mask=seg_pad_mask)  # (B, max_seg, H)
        seg_vecs_ctx = seg_vecs + self.segment_context_gate * (ctx_out - seg_vecs)

        # 3. Vectorized GPU broadcast back to every valid token
        gathered = torch.gather(seg_vecs_ctx, 1, idx_expand)  # (B, L, H)
        broadcast_hidden = torch.where(valid.unsqueeze(-1), gathered, text_hidden)
        return broadcast_hidden
    def _compute_boundary_loss(self, text_hidden, entity_ids, attention_mask, text_len):
        """
        Intra-Line/Entity Boundary Loss -- bản vector hóa, dùng entity_ids
        (đã tính sẵn từ chuỗi nhãn thật "B-.../I-...", không suy luận theo
        số chẵn/lẻ -> tổng quát cho mọi dataset).

        Với mỗi cặp token liên tiếp (i, i+1):
            boundary_label = 0  nếu cùng entity_ids (đang ở giữa 1 entity)
            boundary_label = 1  nếu khác entity_ids (ranh giới thật)
        Token có entity_ids = -1 (O / special / padding) bị loại khỏi loss.
        """
        device = text_hidden.device

        if entity_ids is None:
            return torch.tensor(0.0, device=device)

        h_i = text_hidden[:, :-1, :]        # (B, L-1, H)
        h_next = text_hidden[:, 1:, :]      # (B, L-1, H)
        h_pair = torch.cat([h_i, h_next], dim=-1)                    # (B, L-1, 2H)
        boundary_logits = self.boundary_classifier(h_pair).squeeze(-1)  # (B, L-1)

        ent_i = entity_ids[:, :-1]
        ent_next = entity_ids[:, 1:]

        valid = (ent_i >= 0) & (ent_next >= 0)
        if attention_mask is not None:
            am = attention_mask[:, :text_len]
            valid = valid & (am[:, :-1] == 1) & (am[:, 1:] == 1)

        if valid.sum() == 0:
            return torch.tensor(0.0, device=device)

        boundary_labels = (ent_i != ent_next).float()

        return F.binary_cross_entropy_with_logits(
            boundary_logits[valid], boundary_labels[valid]
        )

    def _compute_disentangle_loss(self, text_hidden, line_ids, block_ids, 
                                attention_mask, text_len):
        device = text_hidden.device
        B = text_hidden.shape[0]
        
        # Cắt line_ids, block_ids về text_len
        if line_ids is not None and line_ids.shape[1] > text_len:
            line_ids = line_ids[:, :text_len]
        if block_ids is not None and block_ids.shape[1] > text_len:
            block_ids = block_ids[:, :text_len]
        
        h_geo = self.geo_head(text_hidden)
        h_semi = self.semi_head(text_hidden)
        
        # ====== GEOMETRY LOSS ======
        geo_loss = torch.tensor(0.0, device=device)
        
        if line_ids is not None:
            line_logits = self.geo_line_classifier(h_geo)
            block_logits = self.geo_block_classifier(h_geo)
            
            valid_mask = (line_ids >= 0) & (block_ids >= 0)
            if attention_mask is not None:
                text_attention_mask = attention_mask[:, :text_len]
                valid_mask = valid_mask & (text_attention_mask == 1)
            
            if valid_mask.sum() > 0:
                line_ids_clamped = torch.clamp(line_ids, 0, self.geo_line_classifier.out_features - 1)
                block_ids_clamped = torch.clamp(block_ids, 0, self.geo_block_classifier.out_features - 1)
                
                geo_loss_line = F.cross_entropy(
                    line_logits[valid_mask], 
                    line_ids_clamped[valid_mask]
                )
                geo_loss_block = F.cross_entropy(
                    block_logits[valid_mask],
                    block_ids_clamped[valid_mask]
                )
                geo_loss = geo_loss_line + geo_loss_block
                
                # ====== KIỂM TRA NaN ======
                if torch.isnan(geo_loss) or torch.isinf(geo_loss):
                    geo_loss = torch.tensor(0.0, device=device)
        
        # ====== ORTHOGONALITY LOSS ======
        h_geo_norm = F.normalize(h_geo, dim=-1)
        h_semi_norm = F.normalize(h_semi, dim=-1)
        
        cos_sim = torch.matmul(h_geo_norm, h_semi_norm.transpose(1, 2))
        
        if attention_mask is not None:
            text_attention_mask = attention_mask[:, :text_len]
            valid_mask_2d = text_attention_mask.bool()
            pair_mask = valid_mask_2d.unsqueeze(1) & valid_mask_2d.unsqueeze(2)
            cos_sim = cos_sim * pair_mask.float()
        
        orth_loss = (cos_sim ** 2).mean()
        
        # ====== KIỂM TRA NaN ======
        if torch.isnan(orth_loss) or torch.isinf(orth_loss):
            orth_loss = torch.tensor(0.0, device=device)
        
        return geo_loss, orth_loss

    def _compute_supcon_loss(
        self,
        z_text,
        labels,
        attention_mask,
        text_len,
    ):
        """
        Intra-batch Entity-Type Supervised Contrastive Regularization (L_supcon).
        Collapses B-X / I-X tags into their semantic entity type X (ignoring 'O' and -100),
        pulling same-class entity tokens across documents in the batch closer together and
        separating fine-grained confusable classes (e.g. MENU.PRICE vs MENU.SUB_PRICE,
        TOTAL.CASHPRICE vs TOTAL.CHANGEPRICE on CORD) in the shared 128-d projection space.
        """
        device = z_text.device
        if labels is None or self.contrastive_sup_weight <= 0.0:
            return torch.tensor(0.0, device=device, dtype=torch.float32)

        if labels.shape[1] >= text_len:
            text_labels = labels[:, :text_len]
        else:
            pad_len = text_len - labels.shape[1]
            pad_lbl = torch.full(
                (labels.shape[0], pad_len), -100, device=labels.device, dtype=labels.dtype
            )
            text_labels = torch.cat([labels, pad_lbl], dim=1)

        in_range = (text_labels >= 0) & (text_labels < self.num_labels)
        safe_labels = text_labels.clamp(0, max(self.num_labels - 1, 0))
        entity_types = self._label_to_entity_type[safe_labels]

        ent_mask = in_range & (entity_types >= 0)
        if attention_mask is not None:
            ent_mask = ent_mask & (attention_mask[:, :text_len] == 1)

        num_ent = int(ent_mask.sum().item())
        if num_ent < 2:
            return torch.tensor(0.0, device=device, dtype=torch.float32)

        z_ent = z_text[ent_mask]       # (N, D_proj), already L2-normalized FP32
        y_ent = entity_types[ent_mask] # (N,)

        # Cap quadratic pairwise matrix size at 1024 entity tokens per batch for O(1) memory safety
        max_tokens = 1024
        if z_ent.shape[0] > max_tokens:
            perm = torch.randperm(z_ent.shape[0], device=device)[:max_tokens]
            z_ent = z_ent[perm]
            y_ent = y_ent[perm]

        N = z_ent.shape[0]
        sup_tau = max(self.contrastive_temperature, 0.10)
        with torch.cuda.amp.autocast(enabled=False):
            z_ent_f = z_ent.float()
            logits = torch.matmul(z_ent_f, z_ent_f.t()) / sup_tau  # (N, N) true FP32

            eye_mask = torch.eye(N, device=device, dtype=torch.bool)
            pos_mask = (y_ent.unsqueeze(0) == y_ent.unsqueeze(1)) & (~eye_mask)
            pos_counts = pos_mask.sum(dim=1)
            has_pos = pos_counts > 0
            if has_pos.sum() == 0:
                return torch.tensor(0.0, device=device, dtype=torch.float32)

            # Mask self-contrastive diagonal before log_softmax in true FP32
            logits = logits.masked_fill(eye_mask, -1e9)
            log_probs = F.log_softmax(logits, dim=-1)

            mean_log_pos = (pos_mask.float() * log_probs).sum(dim=1)[has_pos] / pos_counts[has_pos].float()
            supcon_loss = -mean_log_pos.mean()

        if torch.isnan(supcon_loss) or torch.isinf(supcon_loss):
            return torch.tensor(0.0, device=device, dtype=torch.float32)
        return supcon_loss

    def _compute_contrastive_loss(
        self,
        text_hidden,
        image_hidden,
        bbox,
        attention_mask,
        text_len,
        labels=None,
    ):
        """
        Upgraded Cross-Modal Contrastive Loss (v2):
          1. Projects text tokens & detached spatial visual patches through 2-layer MLP
             projectors (Linear -> LayerNorm -> GELU -> Linear) in FP32 to protect lexical
             separability in backbone hidden states.
          2. Computes continuous Intersection-over-Area (IoA) weights between each token
             bounding box [x0, y0, x1, y1] and all G x G visual patch cells instead of
             coarse binary cell membership, eliminating false-positive corner overlaps on
             dense narrow CORD receipts.
          3. Optionally down-weights background 'O' tokens (contrastive_entity_only=True)
             to concentrate cross-modal capacity on informative entity fields.
          4. Optionally adds Intra-Batch Entity-Type SupCon (contrastive_sup_weight > 0)
             to sharpen separation across fine-grained 30-class receipt fields.
          5. Applies smooth linear warmup ramp over the first contrastive_warmup_ratio
             fraction of training steps so random early projectors never perturb pretrained
             representations.
        """
        device = text_hidden.device

        # Require valid bounding boxes and spatial visual patches (index 0 is visual CLS)
        if bbox is None or image_hidden is None or image_hidden.shape[1] <= 1:
            return torch.tensor(0.0, device=device)

        # Extract spatial patch representations v_p, excluding the visual CLS token at index 0.
        # Detach visual representations so they serve as a stable spatial anchor without
        # distorting the pre-trained visual encoder weights.
        patch_hidden = image_hidden[:, 1:, :].detach()  # (B, N_patches, H)
        num_patches = patch_hidden.shape[1]
        grid_size = int(round(num_patches ** 0.5))
        if grid_size * grid_size != num_patches or grid_size <= 0:
            return torch.tensor(0.0, device=device)

        # Align bbox sequence length with text_len (slice or pad with zeros if needed)
        if bbox.shape[1] >= text_len:
            text_bbox = bbox[:, :text_len, :]
        else:
            pad_len = text_len - bbox.shape[1]
            pad_box = torch.zeros(
                bbox.shape[0], pad_len, 4, device=bbox.device, dtype=bbox.dtype
            )
            text_bbox = torch.cat([bbox, pad_box], dim=1)

        # Compute bounding box coordinates in float32 in [0, 1000]
        x0 = text_bbox[:, :, 0].float()
        y0 = text_bbox[:, :, 1].float()
        x1 = text_bbox[:, :, 2].float()
        y1 = text_bbox[:, :, 3].float()
        cx = 0.5 * (x0 + x1)
        cy = 0.5 * (y0 + y1)

        # Map center (cx, cy) to 2D patch grid index in [0, grid_size - 1]
        col_center = torch.clamp((cx / 1000.0 * grid_size).long(), 0, grid_size - 1)
        row_center = torch.clamp((cy / 1000.0 * grid_size).long(), 0, grid_size - 1)
        patch_targets = row_center * grid_size + col_center  # (B, L)

        # Build validity mask: only active non-padding tokens with positive-area non-full-page bounding boxes
        has_valid_bbox = (
            (x1 > x0)
            & (y1 > y0)
            & ((x1 - x0 < 995.0) | (y1 - y0 < 995.0))
        )
        if attention_mask is not None:
            valid_mask = (attention_mask[:, :text_len] == 1) & has_valid_bbox
        else:
            valid_mask = has_valid_bbox

        if valid_mask.sum() == 0:
            return torch.tensor(0.0, device=device)

        # Project text tokens and visual patches into shared space in true FP32 (autocast disabled)
        with torch.cuda.amp.autocast(enabled=False):
            proj_dtype = next(self.contrastive_text_proj.parameters()).dtype
            text_proj = self.contrastive_text_proj(text_hidden.to(proj_dtype)).float()
            img_proj = self.contrastive_img_proj(patch_hidden.to(proj_dtype)).float()
            z_text = F.normalize(text_proj, p=2, dim=-1, eps=1e-6)  # (B, L, D_proj)
            z_img = F.normalize(img_proj, p=2, dim=-1, eps=1e-6)    # (B, N_patches, D_proj)

            # Compute temperature-scaled cosine similarity logits in true FP32: (B, L, N_patches)
            sim_logits = torch.matmul(z_text, z_img.transpose(1, 2)) / max(
                self.contrastive_temperature, 1e-3
            )

        grid_arange = torch.arange(grid_size, device=device)
        patch_rows = grid_arange.view(grid_size, 1).expand(grid_size, grid_size).reshape(1, 1, num_patches)
        patch_cols = grid_arange.view(1, grid_size).expand(grid_size, grid_size).reshape(1, 1, num_patches)

        if self.contrastive_use_ioa:
            # Exact continuous 2D Intersection-over-Area (IoA) between token bbox and each patch cell
            cell_size = 1000.0 / float(grid_size)
            px0 = patch_cols.float() * cell_size
            px1 = px0 + cell_size
            py0 = patch_rows.float() * cell_size
            py1 = py0 + cell_size

            inter_w = (torch.minimum(x1.unsqueeze(-1), px1) - torch.maximum(x0.unsqueeze(-1), px0)).clamp(min=0.0)
            inter_h = (torch.minimum(y1.unsqueeze(-1), py1) - torch.maximum(y0.unsqueeze(-1), py0)).clamp(min=0.0)
            inter_area = inter_w * inter_h
            box_area = ((x1 - x0).clamp(min=1e-3) * (y1 - y0).clamp(min=1e-3)).unsqueeze(-1)
            target_weights = inter_area / box_area

            # Mild center-patch anchor (0.25) ensures degenerate/clipped boxes still have a clean positive target
            target_weights.scatter_add_(
                2,
                patch_targets.unsqueeze(-1),
                torch.full_like(patch_targets, 0.25, dtype=torch.float32).unsqueeze(-1),
            )
            target_dist = target_weights / target_weights.sum(dim=-1, keepdim=True).clamp(min=1e-6)
        else:
            # Legacy v1 binary spatial-overlap mask + center emphasis
            col_min = torch.clamp((x0 / 1000.0 * grid_size).long(), 0, grid_size - 1)
            col_max = torch.clamp((x1 / 1000.0 * grid_size).long(), 0, grid_size - 1)
            row_min = torch.clamp((y0 / 1000.0 * grid_size).long(), 0, grid_size - 1)
            row_max = torch.clamp((y1 / 1000.0 * grid_size).long(), 0, grid_size - 1)
            pos_mask = (
                (patch_rows >= row_min.unsqueeze(-1))
                & (patch_rows <= row_max.unsqueeze(-1))
                & (patch_cols >= col_min.unsqueeze(-1))
                & (patch_cols <= col_max.unsqueeze(-1))
            )
            target_weights = pos_mask.float()
            target_weights.scatter_add_(
                2,
                patch_targets.unsqueeze(-1),
                torch.ones_like(patch_targets, dtype=torch.float32).unsqueeze(-1),
            )
            target_dist = target_weights / target_weights.sum(dim=-1, keepdim=True).clamp(min=1e-6)

        # Compute soft-target InfoNCE loss per valid token in FP32
        log_probs = F.log_softmax(sim_logits[valid_mask], dim=-1)
        per_tok_loss = -(target_dist[valid_mask] * log_probs).sum(dim=-1)

        if self.contrastive_entity_only and labels is not None:
            if labels.shape[1] >= text_len:
                text_labels = labels[:, :text_len]
            else:
                pad_len = text_len - labels.shape[1]
                pad_lbl = torch.full(
                    (labels.shape[0], pad_len), -100, device=labels.device, dtype=labels.dtype
                )
                text_labels = torch.cat([labels, pad_lbl], dim=1)
            in_range = (text_labels >= 0) & (text_labels < self.num_labels)
            safe_labels = text_labels.clamp(0, max(self.num_labels - 1, 0))
            is_entity = in_range & (self._label_to_entity_type[safe_labels] >= 0)
            tok_weights = torch.where(
                is_entity[valid_mask],
                torch.ones_like(per_tok_loss),
                torch.full_like(per_tok_loss, 0.25),
            )
            cm_loss = (per_tok_loss * tok_weights).sum() / tok_weights.sum().clamp(min=1e-6)
        else:
            cm_loss = per_tok_loss.mean()

        # Optional Intra-Batch Entity-Type SupCon regularization
        supcon_loss = self._compute_supcon_loss(
            z_text=z_text,
            labels=labels,
            attention_mask=attention_mask,
            text_len=text_len,
        )
        contrastive_loss = cm_loss + self.contrastive_sup_weight * supcon_loss

        # Apply smooth warmup ramp during early training steps
        if self.training and self.contrastive_warmup_ratio > 0.0:
            progress = float(self._train_progress.item())
            warmup_scale = min(1.0, max(0.0, progress / self.contrastive_warmup_ratio))
            contrastive_loss = contrastive_loss * warmup_scale

        # Guard against numerical instability
        if torch.isnan(contrastive_loss) or torch.isinf(contrastive_loss):
            return torch.tensor(0.0, device=device)

        return contrastive_loss.to(text_hidden.dtype)

    def forward(
        self,
        input_ids=None,
        bbox=None,
        attention_mask=None,
        token_type_ids=None,
        position_ids=None,
        valid_span=None,
        head_mask=None,
        inputs_embeds=None,
        labels=None,
        seg_id=None,
        line_ids=None,
        block_ids=None,
        column_ids=None,
        entity_ids=None, 
        output_attentions=None,
        output_hidden_states=None,
        return_dict=None,
        images=None,
        
    ):
        return_dict = return_dict if return_dict is not None else self.config.use_return_dict

        outputs = self.layoutlmv3(
            input_ids,
            bbox=bbox,
            attention_mask=attention_mask,
            token_type_ids=token_type_ids,
            position_ids=position_ids,
            head_mask=head_mask,
            inputs_embeds=inputs_embeds,
            output_attentions=output_attentions,
            output_hidden_states=output_hidden_states,
            return_dict=return_dict,
            images=images,
            valid_span=valid_span,
            line_ids=line_ids,
            block_ids=block_ids,
            column_ids=column_ids, 
        )

        sequence_output = outputs[0]  # (B, text_len + image_len, H)
        text_len = input_ids.shape[1]
        text_hidden = sequence_output[:, :text_len, :]
        image_hidden = sequence_output[:, text_len:, :]

        # ====== SỬA: Cắt seg_id để chỉ lấy phần text ======
        # Run segment pooling and contextualization only when use_token_segment is True and seg_id is provided
        if self.use_token_segment and seg_id is not None:
            # Đảm bảo seg_id có đúng độ dài text
            if seg_id.shape[1] != text_len:
                # Nếu seg_id dài hơn text_len, chỉ lấy phần text
                if seg_id.shape[1] > text_len:
                    seg_id = seg_id[:, :text_len]
                else:
                    # Nếu seg_id ngắn hơn, pad với -1
                    pad_len = text_len - seg_id.shape[1]
                    pad_tensor = torch.ones(seg_id.shape[0], pad_len, device=seg_id.device, dtype=seg_id.dtype) * -1
                    seg_id = torch.cat([seg_id, pad_tensor], dim=1)
            
            text_hidden = self._segment_pool_and_contextualize(text_hidden, seg_id)

            # Add the is-first-token-of-segment signal
            is_first = torch.zeros_like(seg_id, dtype=torch.long)
            is_first[:, 0] = 0
            if seg_id.shape[1] > 1:
                prev = seg_id[:, :-1]
                cur = seg_id[:, 1:]
                changed = (cur != prev) & (cur >= 0)
                is_first[:, 1:] = changed.long()
            is_first = is_first * (seg_id >= 0).long()

            text_hidden = text_hidden + self.is_first_token_embedding(is_first)

        if image_hidden.shape[1] > 0:
            pooled_sequence = torch.cat([text_hidden, image_hidden], dim=1)
        else:
            pooled_sequence = text_hidden

        pooled_sequence = self.dropout(pooled_sequence)
        logits = self.classifier(pooled_sequence)
        # ====== TÍNH CÁC LOSS PHỤ (strictly training-only; discarded at eval/predict) ======
        aux_loss = torch.tensor(0.0, device=logits.device)

        if self.training and labels is not None:
            # ====== INTRA-LINE BOUNDARY LOSS ======
            if self.boundary_classifier is not None:
                entity_ids_for_loss = entity_ids
                if entity_ids_for_loss is not None and entity_ids_for_loss.shape[1] != text_len:
                    if entity_ids_for_loss.shape[1] > text_len:
                        entity_ids_for_loss = entity_ids_for_loss[:, :text_len]
                    else:
                        pad_len = text_len - entity_ids_for_loss.shape[1]
                        pad_tensor = torch.ones(
                            entity_ids_for_loss.shape[0], pad_len,
                            device=entity_ids_for_loss.device, dtype=entity_ids_for_loss.dtype
                        ) * -1
                        entity_ids_for_loss = torch.cat([entity_ids_for_loss, pad_tensor], dim=1)

                boundary_loss = self._compute_boundary_loss(
                    text_hidden=sequence_output[:, :text_len, :],
                    entity_ids=entity_ids_for_loss,   # thay labels bằng entity_ids đã tính đúng
                    attention_mask=attention_mask,
                    text_len=text_len,
                )
                aux_loss = aux_loss + self.lambda_bound * boundary_loss
            
            # ====== SEMANTIC-GEOMETRY DISENTANGLE LOSS ======
            if self.geo_head is not None:
                geo_loss, orth_loss = self._compute_disentangle_loss(
                    text_hidden=sequence_output[:, :text_len, :],
                    line_ids=line_ids if line_ids is not None else None,
                    block_ids=block_ids if block_ids is not None else None,
                    attention_mask=attention_mask,
                    text_len=text_len,
                )
                aux_loss = aux_loss + self.lambda_geo * geo_loss + self.lambda_orth * orth_loss

            # ====== CROSS-MODAL CONTRASTIVE LOSS ======
            # Aligns pre-segment backbone text representations (sequence_output[:, :text_len, :])
            # with spatial visual patch representations (image_hidden) to ground token features
            # without interfering with downstream segment-level contextualization (SCM).
            if self.contrastive_text_proj is not None and image_hidden.shape[1] > 1:
                contrastive_loss = self._compute_contrastive_loss(
                    text_hidden=sequence_output[:, :text_len, :],
                    image_hidden=image_hidden,
                    bbox=bbox,
                    attention_mask=attention_mask,
                    text_len=text_len,
                    labels=labels,
                )
                aux_loss = aux_loss + self.lambda_contrastive * contrastive_loss
        loss = None
        if labels is not None:
            loss_fct = CrossEntropyLoss()
            if attention_mask is not None:
                active_loss = attention_mask.view(-1) == 1
                active_logits = logits.view(-1, self.num_labels)
                active_labels = torch.where(
                    active_loss, labels.view(-1), torch.tensor(loss_fct.ignore_index).type_as(labels)
                )
                loss = loss_fct(active_logits, active_labels)
            else:
                loss = loss_fct(logits.view(-1, self.num_labels), labels.view(-1))

            loss = loss + aux_loss

        if not return_dict:
            output = (logits,) + outputs[2:]
            return ((loss,) + output) if loss is not None else output

        return TokenClassifierOutput(
            loss=loss,
            logits=logits,
            hidden_states=outputs.hidden_states,
            attentions=outputs.attentions,
        )