# coding=utf-8
from transformers.models.bert.configuration_bert import BertConfig
from transformers.utils import logging


logger = logging.get_logger(__name__)

LAYOUTLMV3_PRETRAINED_CONFIG_ARCHIVE_MAP = {
    "layoutlmv3-base": "https://huggingface.co/microsoft/layoutlmv3-base/resolve/main/config.json",
    "layoutlmv3-large": "https://huggingface.co/microsoft/layoutlmv3-large/resolve/main/config.json",
    # See all LayoutLMv3 models at https://huggingface.co/models?filter=layoutlmv3
}


class LayoutLMv3Config(BertConfig):
    model_type = "layoutlmv3"

    def __init__(
        self,
        pad_token_id=1,
        bos_token_id=0,
        eos_token_id=2,
        max_2d_position_embeddings=1024,
        coordinate_size=None,
        shape_size=None,
        has_relative_attention_bias=False,
        rel_pos_bins=32,
        max_rel_pos=128,
        has_spatial_attention_bias=False,
        rel_2d_pos_bins=64,
        max_rel_2d_pos=256,
        visual_embed=True,
        mim=False,
        wpa_task=False,
        discrete_vae_weight_path='',
        discrete_vae_type='dall-e',
        input_size=224,
        second_input_size=112,
        device='cuda',
        use_hierarchical_position_encoding: bool = False,
        max_line_position: int = 50,
        max_block_position: int = 20,
        use_column_encoding: bool = False,
        max_column_position: int = 10,
        use_intra_line_boundary: bool = False,
        lambda_bound_init: float = 0.1,
        use_semantic_geometry_disentangle: bool = False,
        lambda_geo_init: float = 0.1,
        lambda_orth_init: float = 0.1,
        # Toggle Token-Segment pooling/SCM independently for ablation studies (default True)
        use_token_segment: bool = True,
        # Toggle Cross-Modal Contrastive Loss aligning text tokens with visual image patches
        use_contrastive_loss: bool = False,
        lambda_contrastive_init: float = 0.03,
        contrastive_proj_dim: int = 128,
        contrastive_temperature: float = 0.10,
        contrastive_use_mlp: bool = True,
        contrastive_use_ioa: bool = True,
        contrastive_sup_weight: float = 0.0,
        contrastive_warmup_ratio: float = 0.15,
        contrastive_entity_only: bool = False,
        **kwargs
    ):
        """Constructs RobertaConfig."""
        super().__init__(pad_token_id=pad_token_id, bos_token_id=bos_token_id, eos_token_id=eos_token_id, **kwargs)
        self.max_2d_position_embeddings = max_2d_position_embeddings
        self.coordinate_size = coordinate_size
        self.shape_size = shape_size
        self.has_relative_attention_bias = has_relative_attention_bias
        self.rel_pos_bins = rel_pos_bins
        self.max_rel_pos = max_rel_pos
        self.has_spatial_attention_bias = has_spatial_attention_bias
        self.rel_2d_pos_bins = rel_2d_pos_bins
        self.max_rel_2d_pos = max_rel_2d_pos
        self.visual_embed = visual_embed
        self.mim = mim
        self.wpa_task = wpa_task
        self.discrete_vae_weight_path = discrete_vae_weight_path
        self.discrete_vae_type = discrete_vae_type
        self.input_size = input_size
        self.second_input_size = second_input_size
        self.device = device
        self.use_hierarchical_position_encoding = use_hierarchical_position_encoding
        self.max_line_position = max_line_position
        self.max_block_position = max_block_position
        self.use_column_encoding = use_column_encoding
        self.max_column_position = max_column_position
        self.use_intra_line_boundary = use_intra_line_boundary
        self.lambda_bound_init = lambda_bound_init
        self.use_semantic_geometry_disentangle = use_semantic_geometry_disentangle
        self.lambda_geo_init = lambda_geo_init
        self.lambda_orth_init = lambda_orth_init
        # Store use_token_segment flag on config object
        self.use_token_segment = use_token_segment
        # Store Cross-Modal Contrastive Loss hyperparameters on config object
        self.use_contrastive_loss = use_contrastive_loss
        self.lambda_contrastive_init = lambda_contrastive_init
        self.contrastive_proj_dim = contrastive_proj_dim
        self.contrastive_temperature = contrastive_temperature
        self.contrastive_use_mlp = contrastive_use_mlp
        self.contrastive_use_ioa = contrastive_use_ioa
        self.contrastive_sup_weight = contrastive_sup_weight
        self.contrastive_warmup_ratio = contrastive_warmup_ratio
        self.contrastive_entity_only = contrastive_entity_only