__lazy_modules__ = [
    "annotationlib",
    "collections.abc",
    "types",
    "typing",
    "ty_extensions",
    "warnings",
]

import ast

import ty_extensions

from .. import AnnotationTransformer
from .pep_835 import PEP835Transformer



class TyTransformer(AnnotationTransformer):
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


class TyPEP835Transformer(PEP835Transformer, TyTransformer):
    """
    Type transformer that supports both PEP835 `@` syntax for Annotated
    and Ty's `&` and `~` syntax for intersection and negation.
    """
