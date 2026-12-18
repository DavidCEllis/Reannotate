from dataclasses import dataclass, InitVar
from typing import ClassVar

from reannotate.ty_support import support_ty_syntax_in_module, support_ty

support_ty_syntax_in_module()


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
