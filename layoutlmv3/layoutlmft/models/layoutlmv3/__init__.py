from transformers import AutoConfig, AutoModel, AutoModelForTokenClassification, \
    AutoModelForQuestionAnswering, AutoModelForSequenceClassification, AutoTokenizer
from transformers.convert_slow_tokenizer import SLOW_TO_FAST_CONVERTERS, RobertaConverter

from .configuration_layoutlmv3 import LayoutLMv3Config
from .modeling_layoutlmv3 import (
    LayoutLMv3ForTokenClassification,
    LayoutLMv3ForQuestionAnswering,
    LayoutLMv3ForSequenceClassification,
    LayoutLMv3Model,
)
from .tokenization_layoutlmv3 import LayoutLMv3Tokenizer
from .tokenization_layoutlmv3_fast import LayoutLMv3TokenizerFast


def _register_compat(auto_cls, key, value):
    try:
        auto_cls.register(key, value, exist_ok=True)
    except TypeError:
        auto_cls.register(key, value)


_register_compat(AutoConfig, "layoutlmv3", LayoutLMv3Config)
_register_compat(AutoModel, LayoutLMv3Config, LayoutLMv3Model)
_register_compat(AutoModelForTokenClassification, LayoutLMv3Config, LayoutLMv3ForTokenClassification)
_register_compat(AutoModelForQuestionAnswering, LayoutLMv3Config, LayoutLMv3ForQuestionAnswering)
_register_compat(AutoModelForSequenceClassification, LayoutLMv3Config, LayoutLMv3ForSequenceClassification)
try:
    AutoTokenizer.register(
        LayoutLMv3Config,
        slow_tokenizer_class=LayoutLMv3Tokenizer,
        fast_tokenizer_class=LayoutLMv3TokenizerFast,
        exist_ok=True,
    )
except TypeError:
    AutoTokenizer.register(
        LayoutLMv3Config,
        slow_tokenizer_class=LayoutLMv3Tokenizer,
        fast_tokenizer_class=LayoutLMv3TokenizerFast,
    )
SLOW_TO_FAST_CONVERTERS.update({"LayoutLMv3Tokenizer": RobertaConverter})
