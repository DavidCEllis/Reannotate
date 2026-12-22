__lazy_modules__ = ["typing", "warnings"]

import ast
import sys
import typing
import warnings

from .. import AnnotationTransformer


class PEP835Transformer(AnnotationTransformer):
    __slots__ = ()

    @classmethod
    def enable(cls, module_name: str | None = None) -> None:
        module_name = sys._getframemodulename(1) if module_name is None else module_name
        warnings.warn(
            "PEP 835 syntax support is experimental and will be removed if the PEP is rejected",
            category=DeprecationWarning,
        )
        super().enable(module_name)

    def _unpack_chain_annotated(self, node: ast.expr) -> list[ast.expr]:
        # Annotated itself doesn't handle nested instances that contain stringifiers
        # in order for chained annotate `@` syntax to work with forward references
        # we need to unpack manually.
        result = []
        while isinstance(node, ast.BinOp) and isinstance(node.op, ast.MatMult):
            result.append(node.right)
            node = node.left
        # Only visit the last remaining left node as the 'type'.
        node = self.visit(node)
        result.append(node)
        result.reverse()
        return result

    def visit_BinOp(self, node):
        if isinstance(node.op, ast.MatMult):
            self.extra_names["__typing_annotated"] = typing.Annotated

            # Transform the left node, which is either the type or another binop
            # to transform. The right node is not a type and should be ignored.
            left_nodes = self._unpack_chain_annotated(node.left)
            new_node = ast.Subscript(
                value=ast.Name(id="__typing_annotated"),
                slice=ast.Tuple(elts=[*left_nodes, node.right])
            )
            return new_node
        return super().visit_BinOp(node)
