import typing as t

from annotationlib import Format

from reannotate import get_deferred_annotations
from reannotate.type_transformations import (
    AnnotationTransformer,
    transform_annotation,
)

def test_union_unevaluated():
    class Example:
        a: A | B
        b: int | str
        c: int | B

    annos = get_deferred_annotations(Example)

    a_transformed = transform_annotation(annos['a'], AnnotationTransformer)
    b_transformed = transform_annotation(annos['b'], AnnotationTransformer)
    c_transformed = transform_annotation(annos['c'], AnnotationTransformer)

    assert t.get_origin(a_transformed.evaluate(format=Format.FORWARDREF)) is t.Union
    assert b_transformed.evaluate() == annos['b'].evaluate()
    assert t.get_origin(c_transformed.evaluate(format=Format.FORWARDREF)) is t.Union
