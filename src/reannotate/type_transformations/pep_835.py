__lazy_modules__ = ["typing", "warnings"]

import ast
import sys
import typing
import warnings

from . import (AnnotationTransformer, add_module_transformer)


class PEP835Transformer(AnnotationTransformer):
    __slots__ = ()

    def visit_BinOp(self, node):
        if isinstance(node.op, ast.MatMult):
            self.extra_names["__typing_annotated"] = typing.Annotated

            # Transform the left node, which is either the type or another binop
            # to transform. The right node is not a type and should be ignored.
            left_node = self.visit(node.left)
            new_node = ast.Subscript(
                value=ast.Name(id="__typing_annotated"),
                slice=ast.Tuple(elts=[left_node, node.right])
            )
            return new_node
        return super().visit_BinOp(node)


def enable_pep835_syntax(module_name: str | None = None) -> None:
    """
    Enable support for ty's intersection and negation syntax for all annotate functions
    within a module.

    Call this at the top of the module.
    """
    warnings.warn(
        "PEP 835 syntax support is experimental and will be removed if the PEP is rejected",
        category=DeprecationWarning,
    )
    module = sys._getframemodulename(1) if module_name is None else module_name
    if module is not None:
        add_module_transformer(module, PEP835Transformer)
