"""TB-R1/R2/R3: offline security and real-pipeline compatibility, no Hub weights.

Use the declared bundled interpreter. The worktree overlay precedes shared
packages; Hypothesis properties additionally use the existing isolated TA tools
via PYTHONPATH (see the Track B validation record). No test downloads a model.
"""
import tests._isolation  # noqa: F401 - must precede any backend import
from contextlib import ExitStack
import importlib.util
import math
import os
import socket
import unittest
from unittest.mock import patch

try:
    from hypothesis import given, settings, strategies as st
    HAVE_HYPOTHESIS = True
except ImportError:
    HAVE_HYPOTHESIS = False


# CI intentionally omits torch. A present but broken installation must still fail
# during the real import; only absence selects this explicitly limited profile.
HAVE_TORCH = importlib.util.find_spec("torch") is not None


@unittest.skipUnless(HAVE_TORCH, "requires PyTorch; CI omits it; bundled-runtime validation is separate")
class CustomGenerateAuthorization(unittest.TestCase):
    """Exercise the actual library method, replacing only external side effects."""

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {
            "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
        }))
        self.stack.enter_context(patch.object(
            socket.socket, "connect", side_effect=AssertionError("network forbidden")))
        from transformers.generation import utils
        self.utils = utils
        self.stack.enter_context(patch.object(utils, "has_file", return_value=True, create=True))
        self.cache = self.stack.enter_context(patch.object(
            utils, "get_cached_module_file", return_value="offline_cache/module.py"))
        self.stack.enter_context(patch.object(utils, "check_python_requirements"))
        self.loaded_function = object()
        self.loader = self.stack.enter_context(patch.object(
            utils, "get_class_in_module", return_value=self.loaded_function))

    def test_declined_trust_rejects_before_caching_code(self):
        # TB-R1: a consent error alone is insufficient if caching already occurred.
        with self.assertRaises(ValueError):
            self.utils.GenerationMixin.load_custom_generate(
                object(), "offline-fixture/model", trust_remote_code=False)
        self.cache.assert_not_called()
        self.loader.assert_not_called()

    def test_explicit_trust_allows_the_stubbed_loading_path(self):
        # Positive control: the negative test must not pass by disabling all paths.
        result = self.utils.GenerationMixin.load_custom_generate(
            object(), "offline-fixture/model", trust_remote_code=True)
        self.assertIs(result, self.loaded_function)
        self.cache.assert_called_once()
        self.loader.assert_called_once()


@unittest.skipUnless(HAVE_TORCH, "requires PyTorch; CI omits it; bundled-runtime validation is separate")
class RealOfflineClassificationPipeline(unittest.TestCase):
    """Real Transformers pipeline over a tiny local CPU model, not FinBERT weights."""

    @classmethod
    def setUpClass(cls):
        cls.stack = ExitStack()
        cls.addClassCleanup(cls.stack.close)
        cls.stack.enter_context(patch.dict(os.environ, {
            "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
        }))
        cls.stack.enter_context(patch.object(
            socket.socket, "connect", side_effect=AssertionError("network forbidden")))
        import torch
        cls.stack.enter_context(torch.random.fork_rng(devices=[]))
        from tokenizers import Tokenizer, models, pre_tokenizers, processors
        from transformers import (
            BertConfig, BertForSequenceClassification, PreTrainedTokenizerFast, pipeline,
        )
        from data import finbert_scorer
        cls.scorer = finbert_scorer
        if not finbert_scorer.HAS_TRANSFORMERS:
            raise AssertionError("real replacement pipeline import must be available")
        cls.pipeline_factory = staticmethod(pipeline)
        vocab = {token: i for i, token in enumerate([
            "[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "good", "bad", "stock",
        ])}
        backend = Tokenizer(models.WordPiece(vocab=vocab, unk_token="[UNK]"))
        backend.pre_tokenizer = pre_tokenizers.Whitespace()
        backend.post_processor = processors.TemplateProcessing(
            single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 2), ("[SEP]", 3)])
        cls.tokenizer = PreTrainedTokenizerFast(
            tokenizer_object=backend, unk_token="[UNK]", pad_token="[PAD]",
            cls_token="[CLS]", sep_token="[SEP]", mask_token="[MASK]", model_max_length=128)
        cls.model = BertForSequenceClassification(BertConfig(
            vocab_size=len(vocab), hidden_size=8, num_hidden_layers=1,
            num_attention_heads=2, intermediate_size=16, max_position_embeddings=128,
            num_labels=3, id2label={0: "negative", 1: "neutral", 2: "positive"},
            label2id={"negative": 0, "neutral": 1, "positive": 2},
        ))
        # Controlled probabilities: label order differs from descending score order.
        with torch.no_grad():
            for parameter in cls.model.parameters():
                parameter.zero_()
            cls.model.classifier.bias.copy_(torch.tensor([math.log(.1), math.log(.3), math.log(.6)]))
        cls.model.eval()
        cls.prior_cache = finbert_scorer._pipeline
        cls.addClassCleanup(setattr, finbert_scorer, "_pipeline", cls.prior_cache)

    def setUp(self):
        self.scorer._pipeline = None

    def real_local_factory(self, task, *, model, top_k, device):
        # Replace acquisition of pretrained objects only; pipeline execution is real.
        self.assertEqual((task, model, top_k, device), (
            "text-classification", "ProsusAI/finbert", None, -1))
        return self.pipeline_factory(
            task, model=self.model, tokenizer=self.tokenizer, top_k=top_k, device=device)

    def test_actual_pipeline_label_mapping_and_batch_mean(self):
        with patch.object(self.scorer, "_hf_pipeline", side_effect=self.real_local_factory):
            score = self.scorer.score_headlines([
                {"headline": "good stock"}, {"headline": "bad stock", "summary": "stock"},
            ])
        self.assertIsNotNone(score)
        self.assertAlmostEqual(score, .5, places=6)
        self.assertTrue(all(parameter.device.type == "cpu" for parameter in self.model.parameters()))

    def test_actual_pipeline_truncates_long_headlines(self):
        with patch.object(self.scorer, "_hf_pipeline", side_effect=self.real_local_factory):
            score = self.scorer.score_headlines([{"headline": "good stock " * 500}])
        self.assertIsNotNone(score)
        self.assertAlmostEqual(score, .5, places=6)


class ScoringBoundaryProperties(unittest.TestCase):
    if HAVE_HYPOTHESIS:
        @settings(max_examples=200, deadline=None, database=None, derandomize=True)
        @given(st.integers(0, 1000), st.integers(0, 1000), st.permutations([0, 1, 2]))
        def test_score_is_probability_difference_independent_of_label_order(self, p, n, order):
            from data.finbert_scorer import _aggregate_per_article
            denominator = p + n + 1
            entries = [
                {"label": "positive", "score": p / denominator},
                {"label": "negative", "score": n / denominator},
                {"label": "neutral", "score": 1 / denominator},
            ]
            actual = _aggregate_per_article([entries[i] for i in order])
            self.assertAlmostEqual(actual, (p - n) / denominator, places=12)
            self.assertTrue(math.isfinite(actual) and -1 <= actual <= 1)

        @settings(max_examples=200, deadline=None, database=None, derandomize=True)
        @given(st.lists(st.tuples(st.integers(0, 1000), st.integers(0, 1000)),
                        min_size=1, max_size=8))
        def test_batch_score_is_the_mean_of_article_differences(self, probabilities):
            from data import finbert_scorer
            rows = [[
                {"label": "positive", "score": p / (p + n + 1)},
                {"label": "negative", "score": n / (p + n + 1)},
                {"label": "neutral", "score": 1 / (p + n + 1)},
            ] for p, n in probabilities]
            def local_pipe(texts, **kwargs):
                self.assertEqual(len(texts), len(rows))
                self.assertTrue(kwargs["truncation"])
                return rows
            with patch.object(finbert_scorer, "_get_pipeline", return_value=local_pipe):
                actual = finbert_scorer.score_headlines([
                    {"headline": f"article{i}"} for i in range(len(rows))])
            expected = math.fsum((p - n) / (p + n + 1) for p, n in probabilities) / len(rows)
            self.assertAlmostEqual(actual, expected, places=12)

        @settings(max_examples=100, deadline=None, database=None, derandomize=True)
        @given(st.text(max_size=2000), st.text(max_size=2000))
        def test_article_text_is_bounded_and_trims_whitespace(self, headline, summary):
            from data.finbert_scorer import _article_text, _MAX_INPUT_CHARS
            actual = _article_text({"headline": headline, "summary": summary})
            self.assertLessEqual(len(actual), _MAX_INPUT_CHARS)
            # Metamorphic contracts, not a second copy of the formatting algorithm.
            padded = _article_text({"headline": f" \t{headline}\n ",
                                    "summary": f" \t{summary}\n "})
            self.assertEqual(actual, padded)
            self.assertEqual(
                _article_text({"headline": headline, "summary": headline}),
                _article_text({"headline": headline, "summary": ""}))
    else:
        def test_properties_require_the_isolated_hypothesis_tools(self):
            self.skipTest("Hypothesis runs in the isolated TA tools layer, not the app runtime")


if __name__ == "__main__":
    unittest.main()
