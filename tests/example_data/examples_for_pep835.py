import warnings

from reannotate.type_transformers.pep_835 import PEP835Transformer

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    PEP835Transformer.enable()

class Example:
    a: int @ "Greater Than 3" @ "Less Than 5"
    b: str @ "Lower Case"
    c: unknown @ "Still Annotated"


class ExampleUnion:
    a: (str | None) @ "String with union"
    b: (Unknown | None) @ "Unknown with union"
