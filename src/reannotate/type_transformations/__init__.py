"""
This module contains tools for creating type transformations that allow for some
syntactically valid expressions that don't currently work at runtime to be used
in annotations. This supports syntax such as `ty`'s `&` and `~` for intersection
and negation types.
"""

__lazy_modules__ = [
    "annotationlib",
    "collections.abc",
    "types",
    "typing",
]

import annotationlib
import ast
import sys
import types
import typing as t

from annotationlib import Format
from collections.abc import Callable
from functools import wraps


from .. import (
    DeferredAnnotation,
    EvaluationContext,
    ReAnnotate,
    call_annotate_deferred,
    call_evaluate_deferred,
)

TYPE_CHECKING = False
TRANSFORMERS: dict[str, TransformerType] = {}

type TransformerType = Callable[[EvaluationContext], AnnotationTransformer]


class AnnotationTransformer(ast.NodeTransformer):
    __slots__ = ("context", "extra_names")

    context: EvaluationContext
    extra_names: dict[str, object]

    def __init__(self, context: EvaluationContext):
        self.context = context
        self.extra_names = {}

    def visit_BinOp(self, node):
        if isinstance(node.op, ast.BitOr):
            self.extra_names["__typing_union"] = types.UnionType
            node = ast.Subscript(
                value=ast.Name(id="__typing_union"),
                slice=ast.Tuple(elts=[node.left, node.right]),
            )

        self.generic_visit(node)
        return node

    def visit_Subscript(self, node):
        # General support to prevent transformation of typing.Annotated
        if (typing := sys.modules.get("typing")):
            name_node = node.value
            obj = self.extra_names.get(name_node)

            if obj is None:
                try:
                    obj, _ = self.context.evaluate(name_node)
                except Exception:
                    pass

            if obj is typing.Annotated:
                node.slice.elts[0] = self.visit(node.slice.elts[0])
                return node

        self.generic_visit(node)
        return node

    def visit_UnaryOp(self, node):
        self.generic_visit(node)
        return node


def transform_annotation(
    anno: DeferredAnnotation,
    annotation_transformer: TransformerType,
) -> DeferredAnnotation:
    """
    Perform an AST trasformation on a DeferredAnnotation
    """
    if (context := anno.evaluation_context):
        transformer = annotation_transformer(context)
        new_ast = transformer.visit(anno.as_ast)
        new_context = context.with_extra_names(transformer.extra_names)
        anno = anno.__replace__(obj=new_ast, evaluation_context=new_context)
    return anno


def get_patched_annotate(
    annotate_func: t.Union[
        ReAnnotate,
        Callable[[Format], dict[str, t.Any]],
        Callable[[Format], t.Any],
    ],
    transformer: TransformerType,
    owner: object = None,
) -> ReAnnotate:
    annos = call_annotate_deferred(
        annotate_func,
        owner=owner,
    )
    transformed_annos = {k: transform_annotation(v, transformer) for k, v in annos.items()}
    return ReAnnotate(transformed_annos)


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
    if module and (transformer := TRANSFORMERS.get(module)):
        if _is_evaluate:
            anno = transform_annotation(
                call_evaluate_deferred(annotate),
                transformer,
            )
            return anno.evaluate(format)
        else:
            new_annotate = get_patched_annotate(
                annotate,
                transformer,
                owner=owner,
            )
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
    if module in TRANSFORMERS:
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


def add_module_transformer(module: str, transformer: TransformerType):
    initialize_transformer()
    TRANSFORMERS[module] = transformer
