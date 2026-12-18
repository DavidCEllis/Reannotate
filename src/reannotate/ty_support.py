__lazy_modules__ = [
    "annotationlib",
    "collections.abc",
    "types",
    "typing",
    "ty_extensions",
]

import annotationlib
import ast
import sys
import types
import typing as t

from annotationlib import Format
from collections.abc import Callable
from functools import wraps

import ty_extensions

from . import (
    DeferredAnnotation,
    ReAnnotate,
    call_annotate_deferred,
    call_evaluate_deferred,
)

TYPE_CHECKING = False

# This is a set of module names, if the module is in the set
# annotations from that module will be automatically transformed
TRANSFORM_MODULES = set()


if sys.version_info < (3, 15):  # cover-req-lt3.15
    frozendict = types.MappingProxyType


class _TyAnnotationTransformer(ast.NodeTransformer):
    def __init__(self, context):
        self.context = context
        self.extra_names = {}

        frozendict({
            "__ty_not": ty_extensions.Not,
            "__ty_intersection": ty_extensions.Intersection,
        })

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


def _transform_annotation(anno: DeferredAnnotation) -> DeferredAnnotation:
    if (context := anno.evaluation_context):
        transformer = _TyAnnotationTransformer(context)
        new_ast = transformer.visit(anno.as_ast)
        new_context = context.with_extra_names(transformer.extra_names)
        anno = anno.__replace__(obj=new_ast, evaluation_context=new_context)
    return anno


def _get_patched_annotate(
    annotate_func: t.Union[
        ReAnnotate,
        Callable[[Format], dict[str, t.Any]],
        Callable[[Format], t.Any]
    ],
    owner: object = None,
) -> ReAnnotate:
    annos = call_annotate_deferred(
        annotate_func,
        owner=owner,
    )
    transformed_annos = {k: _transform_annotation(v) for k, v in annos.items()}
    return ReAnnotate(transformed_annos)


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
        obj.__annotate__ = _get_patched_annotate(annotate, owner=obj)

    # Apply the decorator to any interior annotated objects that have not already
    # been processed by reannotate.
    if isinstance(obj, type):
        for v in obj.__dict__.values():
            support_ty(v)

    return obj


# Evil lurks here
# This logic replaces call_annotate_function in annotationlib with one that
# transforms annotate functions from modules that have been registered
_old_call_annotate = annotationlib.call_annotate_function

# Needs to be replaced for Format.VALUE in get_annotations
_old_get_dunder_annotations = annotationlib._get_dunder_annotations


@wraps(_old_call_annotate)
def _call_annotate_function(annotate, format, *, owner=None, _is_evaluate=False, **kwargs):
    if isinstance(annotate, ReAnnotate):
        return annotate(format)

    module = getattr(annotate, "__module__", None)
    if module in TRANSFORM_MODULES:
        if _is_evaluate:
            anno = _transform_annotation(call_evaluate_deferred(annotate))
            return anno.evaluate(format)
        else:
            new_annotate = _get_patched_annotate(annotate, owner=owner)
            if owner is not None:
                owner.__annotate__ = new_annotate
            return new_annotate(format)

    return _old_call_annotate(  # type: ignore
        annotate,
        format,
        owner=owner,
        _is_evaluate=_is_evaluate,
        **kwargs
    )


@wraps(_old_get_dunder_annotations)
def _get_dunder_annotations(obj):
    module = getattr(obj, "__module__", None)
    if module in TRANSFORM_MODULES:
        # return None to force it to use call_annotate_function
        # which has been replaced
        return None
    return _old_get_dunder_annotations(obj)


def initialize_transformer() -> None:
    """
    Initialize support for transformations.

    This is called automatically by `enable_ty_syntax`, but can be called manually
    before other modules may be imported to improve startup time as it traverses
    all existing modules to patch `call_annotate_function` if it has not already
    been replaced.
    """
    if annotationlib.call_annotate_function is not _call_annotate_function:
        annotationlib.call_annotate_function = _call_annotate_function
        annotationlib._get_dunder_annotations = _get_dunder_annotations
        # Attempt to replace all references in existing modules
        # Only for call_annotate_function as _get_dunder_annotations is private
        for name, module in sys.modules.items():
            if name == __name__:
                # Don't replace the function in this module
                continue

            module_dict = module.__dict__
            for k, v in module_dict.copy().items():
                if v is _old_call_annotate:
                    module_dict[k] = _call_annotate_function


def enable_ty_syntax(module_name: str | None = None) -> None:
    """
    Enable support for ty's intersection and negation syntax for all annotate functions
    within a module.

    Call this at the top of the module.
    """
    initialize_transformer()
    module = sys._getframemodulename(1) if module_name is None else module_name
    if module is not None:
        TRANSFORM_MODULES.add(module)
