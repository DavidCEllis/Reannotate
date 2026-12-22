import typing as t

from annotationlib import get_annotations, Format, ForwardRef

from examples_for_pep835 import Example, ExampleUnion


class TestAnnotatedTransformation:
    def test_a_value(self):
        anno = get_annotations(Example, format=Format.FORWARDREF)['a']
        assert anno == t.Annotated[int, "Greater Than 3", "Less Than 5"]

    def test_b_value(self):
        anno = get_annotations(Example, format=Format.FORWARDREF)['b']
        assert anno == t.Annotated[str, "Lower Case"]

    def test_c_value(self):
        anno = get_annotations(Example, format=Format.FORWARDREF)['c']
        origin = t.get_origin(anno)
        args = t.get_args(anno)

        assert origin is t.Annotated
        assert args[0].evaluate(format=Format.STRING) == "unknown"
        assert args[1] == "Still Annotated"

    def test_resolvable_with_union(self):
        anno = get_annotations(ExampleUnion, format=Format.FORWARDREF)['a']
        assert anno == t.Annotated[str | None, "String with union"]

    def test_ref_with_union(self):
        anno = get_annotations(ExampleUnion, format=Format.FORWARDREF)['b']
        assert t.get_origin(anno) is t.Annotated

        annotated_args = t.get_args(anno)
        assert t.get_origin(annotated_args[0]) is t.Union
        assert annotated_args[1] == "Unknown with union"

        union_args = t.get_args(annotated_args[0])

        assert isinstance(union_args[0], ForwardRef) and union_args[0].__forward_arg__ == "Unknown"
        assert union_args[1] is type(None)  # Union converts None to NoneType?!
