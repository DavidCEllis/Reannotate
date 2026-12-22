import typing as t

from annotationlib import Format, ForwardRef
from unittest.mock import patch

import pytest

from reannotate import call_annotate_deferred, get_deferred_annotations, AnnotationTransformer


def test_call_custom_annotate_no_module():
    def annotate(format, /):
        if format == Format.VALUE:
            return {'a': str}
        raise NotImplementedError(format)

    del annotate.__module__

    annos = call_annotate_deferred(annotate)

    assert annos['a'].evaluate() is str


def test_annotated_subscript():
    # u1 | u2 should be split into a union, u3 | u4 should still be a ForwardRef
    class Example:
        a: t.Annotated[u1 | u2, u3 | u4]

    anno = get_deferred_annotations(Example)['a'].replace_transformer(AnnotationTransformer)

    result = anno.evaluate(format=Format.FORWARDREF)

    assert t.get_origin(result) is t.Annotated

    args = t.get_args(result)

    assert t.get_origin(args[0]) is t.Union
    assert t.get_args(args[0])[0].__forward_arg__ == "u1"
    assert t.get_args(args[0])[1].__forward_arg__ == "u2"

    assert isinstance(args[1], ForwardRef)
    assert args[1].__forward_arg__ == "u3 | u4"


def test_ignore_unknown_subscript():
    # Unknown subscript objects should not be converted
    class Example:
        a: Unknown[str]

    anno = get_deferred_annotations(Example)['a'].replace_transformer(AnnotationTransformer)
    result = anno.evaluate(format=Format.FORWARDREF)

    assert result.evaluate(format=Format.STRING) == "Unknown[str]"

class TestUnionTransformations:
    def test_union_unevaluated(self):
        class Example:
            a: A | B
            b: int | str
            c: int | B

        annos = get_deferred_annotations(Example)

        a_transformed = annos['a'].replace_transformer(AnnotationTransformer)
        b_transformed = annos['b'].replace_transformer(AnnotationTransformer)
        c_transformed = annos['c'].replace_transformer(AnnotationTransformer)

        assert t.get_origin(a_transformed.evaluate(format=Format.FORWARDREF)) is t.Union
        assert b_transformed.evaluate() == annos['b'].evaluate()
        assert t.get_origin(c_transformed.evaluate(format=Format.FORWARDREF)) is t.Union


    def test_string_annotation_not_transformed(self):
        class Example:
            a: A | B

        Example.__annotations__ = {'a': "A | B"}

        annos = get_deferred_annotations(Example)

        a_transformed = annos['a'].replace_transformer(AnnotationTransformer)

        assert a_transformed.evaluate() == "A | B"

    def test_bad_annotation(self):
        obj = object()

        class Example:
            a: A | obj.fail

        anno = get_deferred_annotations(Example)['a'].replace_transformer(AnnotationTransformer)

        # Should still return something and not fail
        result = anno.evaluate(format=Format.FORWARDREF)

        assert isinstance(result, ForwardRef)
        assert result.evaluate(format=Format.STRING) == "typing.Union[A, obj.fail]"

def test_no_module_name_error():
    with patch("sys._getframemodulename") as MockFunc:
        MockFunc.return_value = None
        with pytest.raises(ValueError):
            AnnotationTransformer.enable()
