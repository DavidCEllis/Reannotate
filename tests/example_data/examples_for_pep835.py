import warnings

from reannotate.type_transformations.pep_835 import enable_pep835_syntax

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    enable_pep835_syntax()

class Example:
    a: int @ "Greater Than 3" @ "Less Than 5"
    b: str @ "Lower Case"
    c: unknown @ "Still Annotated"
