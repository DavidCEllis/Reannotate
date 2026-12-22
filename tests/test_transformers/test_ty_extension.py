# type: ignore
from annotationlib import call_evaluate_function, get_annotations, Format
from typing import ClassVar, Union

from ty_extensions import Intersection, Not

from reannotate import get_deferred_annotations
from reannotate.type_transformers.ty import TyTransformer


class TestTyModule:
    def test_basic(self):
        from examples_for_ty import BasicExample
        assert get_annotations(BasicExample)['a'] == Intersection[float, complex, Not[int]]

    def test_dataclass(self):
        from dataclasses import fields
        from examples_for_ty import DataclassExample

        # ClassVar and InitVar identified and not kept in fields
        assert len(fields(DataclassExample)) == 0

        inner_fields = DataclassExample.__dataclass_fields__
        assert inner_fields["classvar"].type == ClassVar[Intersection[float, Not[int]]]
        assert inner_fields["initvar"].type.type == Intersection[float, Not[int]]

    def test_type_alias(self):
        from examples_for_ty import alias

        anno = call_evaluate_function(alias.evaluate_value, format=Format.VALUE)
        assert anno == Intersection[float, complex, Not[int]]

        anno_str = call_evaluate_function(alias.evaluate_value, format=Format.STRING)
        assert anno_str == "float & complex & ~int"

    def test_intersection_with_union(self):
        from examples_for_ty import UnionWithIntersection

        anno = get_annotations(UnionWithIntersection)['a']

        assert anno == Union[str, Intersection[float, Not[int]]]


def test_not_negation():
    # Test that unary operations that are not `~` are not modified
    val = 42
    class Example:
        a: +val  # type: ignore

    anno = get_deferred_annotations(Example)['a'].replace_transformer(TyTransformer)

    result = anno.evaluate()

    assert result == 42
