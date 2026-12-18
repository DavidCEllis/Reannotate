# type: ignore
from annotationlib import call_evaluate_function, get_annotations, Format
from dataclasses import dataclass
from collections.abc import Hashable, Mapping
from typing import Annotated, ClassVar

from ty_extensions import Intersection, Not

from reannotate.type_transformations import initialize_transformer
from reannotate.type_transformations.ty import support_ty


initialize_transformer()


def test_basic_func():
    @support_ty
    def annotated(a: float & ~int): ...

    anno = get_annotations(annotated)['a']
    assert anno == Intersection[float, Not[int]]

    anno_str = get_annotations(annotated, format=Format.STRING)['a']
    assert anno_str == "float & ~int"


def test_basic_cls():
    @support_ty
    class Example:
        a: float & ~int

    anno = get_annotations(Example)['a']
    assert anno == Intersection[float, Not[int]]

    anno_str = get_annotations(Example, format=Format.STRING)['a']
    assert anno_str == "float & ~int"


def test_hashable_map():
    @support_ty
    class Example:
        a: Hashable & Mapping[str, str]

    assert get_annotations(Example)['a'] == Intersection[Hashable, Mapping[str, str]]



def test_triple_intersection():
    @support_ty
    class Example:
        a: int & float & complex

    assert get_annotations(Example)['a'] == Intersection[int, float, complex]


def test_annotated_cls():
    # Test that the syntax does not merge objects in 'Annotated' that are not the type
    @dataclass
    class Merge:
        val: str
        def __and__(self, other):
            return Merge(self.val + other.val)

    @support_ty
    class Example:
        a: Annotated[~int & float, Merge('abc') & Merge('def')]

    anno = get_annotations(Example)['a']

    assert anno == Annotated[Intersection[Not[int], float], Merge('abcdef')]


def test_undefined_subscript():
    # Test the annotations are still transformed even if the containing generic is unknown
    # when initially retrieved.
    @support_ty
    class Example:
        a: Unknown[float & ~int]

    anno = get_annotations(Example, format=Format.FORWARDREF)['a']

    Unknown = list
    assert anno.evaluate() == list[Intersection[float, Not[int]]]


def test_resolved_annotations_ignored():
    class Example:
        pass

    annos = {'a': list[str | int]}
    Example.__annotations__ = annos
    support_ty(Example)

    # The annotations have not been touched
    assert Example.__annotations__ is annos


def test_user_annotate():
    # User annotate functions should not be Broken
    class Example:
        pass

    annos = {'a': list[str | int]}
    def annotate(format, /):
        if format == Format.VALUE:
            return annos
        raise NotImplementedError(format)

    Example.__annotate__ = annotate
    support_ty(Example)

    # Annotations still work
    assert Example.__annotations__ == annos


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

    def test_not_doubled(self):
        # A test that reannotate callables are used directly without re-patching
        from examples_for_ty import NoDoublePatch
        assert get_annotations(NoDoublePatch)['a'] == Intersection[float, complex, Not[int]]

    def test_type_alias(self):
        from examples_for_ty import alias

        anno = call_evaluate_function(alias.evaluate_value, format=Format.VALUE)
        assert anno == Intersection[float, complex, Not[int]]

        anno_str = call_evaluate_function(alias.evaluate_value, format=Format.STRING)
        assert anno_str == "float & complex & ~int"
