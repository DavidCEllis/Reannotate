from dataclasses import dataclass, InitVar
from typing import ClassVar

from reannotate.type_transformers.ty import TyTransformer

TyTransformer.enable()


type alias = float & complex & ~int


class BasicExample:
    a: float & complex & ~int


@dataclass
class DataclassExample:
    classvar: ClassVar[float & ~int]
    initvar: InitVar[float & ~int]


class UnionWithIntersection:
    a: str | (float & ~int)
