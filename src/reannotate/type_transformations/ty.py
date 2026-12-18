__lazy_modules__ = [
    "annotationlib",
    "collections.abc",
    "types",
    "typing",
    "ty_extensions",
]

import ast
import sys
import types

import ty_extensions

from . import (
    AnnotationTransformer,
    add_module_transformer,
    get_patched_annotate,
)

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

    def visit_Subscript(self, node):
        # Don't transform nodes that aren't the type in an `Annotated[T, other]`
        if (typing := sys.modules.get("typing")):
            name_node = node.value
            try:
                obj, _ = self.context.evaluate(name_node)
            except Exception:
                pass
            else:
                if obj is typing.Annotated:
                    node.slice.elts[0] = self.visit(node.slice.elts[0])
                    return node

        self.generic_visit(node)
        return node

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


def enable_ty_syntax(module_name: str | None = None) -> None:
    """
    Enable support for ty's intersection and negation syntax for all annotate functions
    within a module.

    Call this at the top of the module.
    """
    module = sys._getframemodulename(1) if module_name is None else module_name
    if module is not None:
        add_module_transformer(module, TyAnnotationTransformer)
