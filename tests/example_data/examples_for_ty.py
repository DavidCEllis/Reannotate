from dataclasses import dataclass, InitVar
from typing import ClassVar

from reannotate.type_transformations.ty import enable_ty_syntax, support_ty

enable_ty_syntax()


type alias = float & complex & ~int


class BasicExample:
    a: float & complex & ~int


@dataclass
class DataclassExample:
    classvar: ClassVar[float & ~int]
    initvar: InitVar[float & ~int]


@support_ty
class NoDoublePatch:
    a: float & complex & ~int
