__lazy_modules__ = ["annotationlib", "types", "typing", "ty_extensions"]

import ast
import sys
import types
import typing as t

from annotationlib import Format

import ty_extensions

from . import DeferredAnnotation, ReAnnotate, call_evaluate_deferred, get_deferred_annotations

TYPE_CHECKING = False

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


def support_ty_extensions[T: type | types.FunctionType](obj: T, /) -> T:
    """
    A Decorator for classes or functions to replace their annotate functions with
    ones that support ty's extended syntax for intersections and negations.
    """
    # Only replace annotations on objects with `__annotate__` functions
    annotate = getattr(obj, "__annotate__", None)
    if annotate and not isinstance(annotate, ReAnnotate):
        annos = get_deferred_annotations(obj)
        transformed_annos = {}
        for k, v in annos.items():
            if (context := v.evaluation_context):
                transformer = _TyAnnotationTransformer(context)
                new_ast = transformer.visit(v.as_ast)
                new_context = context.with_extra_names(transformer.extra_names)
                transformed_annos[k] = v.__replace__(
                    obj=new_ast,
                    evaluation_context=new_context,
                )
            else:
                transformed_annos[k] = v
        new_annotate = ReAnnotate(transformed_annos)
        obj.__annotate__ = new_annotate

    # Apply the decorator to any interior annotated objects that have not already
    # been processed by reannotate.
    if isinstance(obj, type):
        for v in obj.__dict__.values():
            support_ty_extensions(v)

    return obj


class TyType:
    # TypeAliasType's .evaluate_value can't be replaced, so wrap the object
    __slots__ = ("_typealias", "_annotation_cache")
    _typealias: t.TypeAliasType
    _annotation_cache: DeferredAnnotation | None

    def __init__(self, typealias: t.TypeAliasType):
        self._typealias = typealias
        self._annotation_cache = None

        if not isinstance(typealias, t.TypeAliasType):
            raise TypeError("Expected 'TypeAliasType' received, {type(typealias)!r}")

    def __repr__(self):
        return repr(self._typealias)

    def evaluate_value(self, format: Format, /):
        if self._annotation_cache is None:
            anno = call_evaluate_deferred(self._typealias.evaluate_value)
            context = anno.evaluation_context
            # This can never be None if typealias is a true TypeAliasType
            assert context is not None

            transformer = _TyAnnotationTransformer(context)
            new_ast = transformer.visit(anno.as_ast)
            new_context = context.with_extra_names(transformer.extra_names)
            self._annotation_cache = anno.__replace__(obj=new_ast, evaluation_context=new_context)

        return self._annotation_cache.evaluate(format)

    @property
    def __value__(self):
        return self.evaluate_value(Format.VALUE)

    def __getattr__(self, name):
        return getattr(self._typealias, name)
