import typing as t

from annotationlib import get_annotations, Format

from examples_for_pep835 import Example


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
