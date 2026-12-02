from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from io import BytesIO
from typing import Any, Sequence

from PIL import Image

from app.config import Settings
from app.services.visual_regions import RegionBox, additional_region_boxes, dark_object_boxes, image_region_boxes

from .base import EmbeddingResult, EmbeddingUsage


SIGLIP2_NAME = "google/siglip2-base-patch16-224"
SIGLIP2_REVISION = "75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2"
SIGLIP2_DIMENSIONS = 768
CATEGORY_PROMPTS = {
    "tops": (
        "a photo of a polo shirt",
        "a photo of a hoodie sweatshirt",
        "a photo of a sleeveless tank top",
        "a photo of an athletic t-shirt",
        "a photo of a running jacket",
        "upper body sportswear shirt as the main subject",
    ),
    "bottoms": (
        "a photo focused on cycling bib shorts",
        "a photo focused on athletic shorts",
        "a close-up photo of running shorts",
        "a photo of sports leggings",
        "a photo of track pants",
        "lower body sportswear shorts as the main subject",
    ),
    "uniforms": (
        "a handball player wearing a team uniform",
        "rugby players wearing team uniforms",
        "a field hockey player wearing a team uniform",
        "an American football player in protective uniform",
        "a soccer player wearing a numbered jersey and matching shorts",
        "a full team sports kit worn by an athlete",
    ),
    "shoes": (
        "a close-up photo of running shoes",
        "a product photo of athletic sneakers",
        "a close-up photo of football boots with studs",
        "a close-up photo of basketball shoes",
        "sports footwear as the main subject",
    ),
    "accessories": (
        "a close-up photo of soccer shin guards",
        "a close-up photo of sports socks",
        "a sports water bottle as the main object",
        "a close-up photo of athletic wristbands",
        "a small wearable sports accessory as the main object",
    ),
    "unknown": (
        "a table lamp as the main object",
        "a book as the main object",
        "an apple fruit as the main object",
        "a bicycle as the main object",
        "a photo without sportswear or sports equipment",
    ),
}


class Siglip2ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class QueryRegionEmbedding:
    box: RegionBox
    vector: tuple[float, ...]
    object_aligned: bool
    primary: bool
    kit: bool


def l2_normalize(values: Sequence[float], expected_dimensions: int) -> tuple[float, ...]:
    vector = tuple(float(value) for value in values)
    if len(vector) != expected_dimensions:
        raise ValueError(f"Expected {expected_dimensions} dimensions, got {len(vector)}")
    if not all(math.isfinite(value) for value in vector):
        raise ValueError("Embedding contains a non-finite value")
    norm = math.sqrt(sum(value * value for value in vector))
    if norm <= 1e-12:
        raise ValueError("Embedding has zero L2 norm")
    return tuple(value / norm for value in vector)


def category_probabilities(
    query: Sequence[float], prototypes: dict[str, Sequence[float]], temperature: float = 10.0
) -> dict[str, float]:
    """Return stable zero-shot category probabilities from normalized embeddings."""
    if not prototypes:
        return {}
    logits = {
        category: temperature * sum(left * right for left, right in zip(query, prototype, strict=True))
        for category, prototype in prototypes.items()
    }
    offset = max(logits.values())
    exponentials = {category: math.exp(value - offset) for category, value in logits.items()}
    total = sum(exponentials.values()) or 1.0
    return {category: value / total for category, value in exponentials.items()}


class Siglip2EmbeddingProvider:
    """Pinned local SigLIP2 query embedder for the V2 image index."""

    def __init__(self, settings: Settings, *, category_prompts: dict[str, tuple[str, ...]] | None = None) -> None:
        self.settings = settings
        self._category_prompts = category_prompts
        self._torch: Any | None = None
        self._processor: Any | None = None
        self._model: Any | None = None
        self._category_prototypes: dict[str, tuple[float, ...]] | None = None

    async def prepare(self) -> None:
        """Load the pinned model before the application accepts traffic."""
        await asyncio.to_thread(self._load)
        if self.settings.visual_search_pilot_v4_enabled and self.settings.visual_search_auto_region_enabled:
            await asyncio.to_thread(self._category_scores, (0.0,) * SIGLIP2_DIMENSIONS)

    async def embed_document(self, image: bytes, text: str | None = None) -> EmbeddingResult:
        return await self.embed_query(image)

    async def embed_query(self, image: bytes) -> EmbeddingResult:
        if not image:
            raise ValueError("image is required")
        try:
            vector, pixels = await asyncio.to_thread(self._encode, image)
        except (ValueError, RuntimeError):
            raise
        except Exception as exc:
            raise Siglip2ProviderError("SigLIP2 failed to embed the image") from exc
        return EmbeddingResult(
            vector=vector,
            model=SIGLIP2_NAME,
            dimensions=SIGLIP2_DIMENSIONS,
            usage=EmbeddingUsage(image_pixels=pixels),
        )

    async def category_scores(self, image_vector: Sequence[float]) -> dict[str, float]:
        return await asyncio.to_thread(self._category_scores, image_vector)

    async def embed_query_regions(
        self, image: bytes,
    ) -> list[QueryRegionEmbedding]:
        return await asyncio.to_thread(self._encode_regions, image)

    def _load(self) -> None:
        if self._model is not None:
            return
        try:
            import torch
            from transformers import AutoModel, AutoProcessor
        except ImportError as exc:
            raise RuntimeError(
                "Install requirements-embeddings.txt before enabling local SigLIP2"
            ) from exc

        device = self.settings.visual_embedding_device
        if device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        if device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA was requested but is not available")
        dtype = torch.float16 if device == "cuda" else torch.float32
        model_args = {
            "revision": self.settings.visual_embedding_revision,
            "cache_dir": self.settings.visual_embedding_cache_dir or None,
        }
        self._torch = torch
        self._processor = AutoProcessor.from_pretrained(SIGLIP2_NAME, use_fast=False, **model_args)
        self._model = AutoModel.from_pretrained(
            SIGLIP2_NAME,
            dtype=dtype,
            low_cpu_mem_usage=True,
            **model_args,
        ).to(device)
        self._model.eval()

    def _image_features(self, images: Image.Image | list[Image.Image]):
        inputs = self._processor(images=images, return_tensors="pt")
        inputs = {
            key: (
                value.to(device=self._model.device, dtype=self._model.dtype)
                if value.is_floating_point()
                else value.to(device=self._model.device)
            )
            for key, value in inputs.items()
        }
        with self._torch.inference_mode():
            return self._model.get_image_features(**inputs).float().cpu().tolist()

    def _encode(self, image_bytes: bytes) -> tuple[tuple[float, ...], int]:
        self._load()
        with Image.open(BytesIO(image_bytes)) as source:
            image = source.convert("RGB")
            pixels = image.width * image.height
            features = self._image_features(image)
        return l2_normalize(features[0], SIGLIP2_DIMENSIONS), pixels

    def _encode_regions(self, image_bytes: bytes) -> list[QueryRegionEmbedding]:
        self._load()
        with Image.open(BytesIO(image_bytes)) as source:
            image = source.convert("RGB")
            object_boxes = dark_object_boxes(image)
            primary_boxes = dict.fromkeys([*object_boxes, *image_region_boxes(image)])
            additional_boxes = dict(additional_region_boxes(image))
            boxes = list(primary_boxes | additional_boxes)
        if not boxes:
            return []
        features = self._image_features([image.crop(box) for box in boxes])
        embeddings = []
        for box, vector in zip(boxes, features, strict=True):
            left, top, right, bottom = box
            embeddings.append(QueryRegionEmbedding(
                box=(left / image.width, top / image.height, right / image.width, bottom / image.height),
                vector=l2_normalize(vector, SIGLIP2_DIMENSIONS),
                object_aligned=box in object_boxes,
                primary=box in primary_boxes,
                kit=additional_boxes.get(box, False),
            ))
        return embeddings

    def _category_scores(self, image_vector: Sequence[float]) -> dict[str, float]:
        self._load()
        if self._category_prototypes is None:
            bank = self._category_prompts if self._category_prompts is not None else CATEGORY_PROMPTS
            prompts = [prompt for group in bank.values() for prompt in group]
            inputs = self._processor(
                text=prompts,
                padding="max_length",
                truncation=True,
                max_length=64,
                return_tensors="pt",
            )
            inputs = {key: value.to(device=self._model.device) for key, value in inputs.items()}
            with self._torch.inference_mode():
                features = self._model.get_text_features(**inputs).float().cpu().tolist()
            normalized = [l2_normalize(row, SIGLIP2_DIMENSIONS) for row in features]
            prototypes: dict[str, tuple[float, ...]] = {}
            offset = 0
            for category, category_prompts in bank.items():
                rows = normalized[offset:offset + len(category_prompts)]
                offset += len(category_prompts)
                mean = [sum(row[index] for row in rows) / len(rows) for index in range(SIGLIP2_DIMENSIONS)]
                prototypes[category] = l2_normalize(mean, SIGLIP2_DIMENSIONS)
            self._category_prototypes = prototypes
        return category_probabilities(image_vector, self._category_prototypes)
