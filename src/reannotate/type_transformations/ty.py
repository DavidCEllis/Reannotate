__lazy_modules__ = [
    "annotationlib",
    "collections.abc",
    "types",
    "typing",
    "ty_extensions",
    "warnings",
]

import ast
import sys
import types
import warnings

import ty_extensions

from . import (
    AnnotationTransformer,
    add_module_transformer,
    get_patched_annotate,
)

from .pep_835 import PEP835Transformer

from .. import (
    ReAnnotate,
)


class TyAnnotationTransformer(AnnotationTransformer):
    __slots__ = ()

    def visit_BinOp(self, node):
        if isinstance(node.op, ast.BitAnd):
            name = "__ty_intersection"
            self.extra_names[name] = ty_extensions.Intersection
            node = ast.Subscript(
                value=ast.Name(id=name),
                slice=ast.Tuple(elts=[node.left, node.right])
            )
            self.generic_visit(node)
            return node

        return super().visit_BinOp(node)

    def visit_UnaryOp(self, node):
        if isinstance(node.op, ast.Invert):
            name = "__ty_not"
            self.extra_names[name] = ty_extensions.Not
            node = ast.Subscript(
                value=ast.Name(id=name),
                slice=node.operand,
            )
            self.generic_visit(node)
            return node

        return super().visit_UnaryOp(node)


class TyPEP835Transformer(PEP835Transformer, TyAnnotationTransformer):
    """
    Type transformer that supports both PEP835 `@` syntax for Annotated
    and Ty's `&` and `~` syntax for intersection and negation.
    """


def support_ty[T: type | types.FunctionType](obj: T, /) -> T:
    """
    A Decorator for classes or functions to replace their annotate functions with
    ones that support ty's extended syntax for intersections and negations.

    This is necessary if you wish to avoid the module patching or you have something
    old that is still using `__annotations__`.
    """
    # Only replace annotations on objects with `__annotate__` functions
    annotate = getattr(obj, "__annotate__", None)
    if annotate and not isinstance(annotate, ReAnnotate):
        obj.__annotate__ = get_patched_annotate(annotate, TyAnnotationTransformer, owner=obj)

    # Apply the decorator to any interior annotated objects that have not already
    # been processed by reannotate.
    if isinstance(obj, type):
        for v in obj.__dict__.values():
            support_ty(v)

    return obj


def enable_ty_syntax(module_name: str | None = None, pep_835: bool = False) -> None:
    """
    Enable support for ty's intersection and negation syntax for all annotate functions
    within a module.

    Call this at the top of the module.
    """
    module = sys._getframemodulename(1) if module_name is None else module_name
    if module is not None:
        if pep_835:
            warnings.warn(
                "PEP 835 syntax support is experimental and will be removed if the PEP is rejected",
                category=DeprecationWarning,
            )
            add_module_transformer(module, TyPEP835Transformer)
        else:
            add_module_transformer(module, TyAnnotationTransformer)
