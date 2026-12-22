"""
This module extends some parts of Python 3.14+ `annotationlib`

This adds a way to extract annotations as `DeferredAnnotation` objects
which can be individually evaluated at a later point.

It also includes a helper `ReAnnotate` class to be used to act as the new
`__annotate__` callable on objects.
"""

__lazy_modules__ = [
    "reannotate._version",
    "collections.abc",
    "typing",
]

import ast
import builtins
import sys
import types

# This requires the use of some private functions and classes from annotationlib
# The alternative would be vendoring their implementations.
import annotationlib  # Needed for patching
from annotationlib import (
    _get_dunder_annotations,  # type: ignore
    Format,
    ForwardRef,
    type_repr,
)

try:
    from _collections_abc import Callable
except ImportError:  # pragma: no cover
    from collections.abc import Callable


from ._version import __version__ as __version__, __version_tuple__ as __version_tuple__


# I want this to be well typed, but I **really** don't want to waste time
# importing modules purely for typing at runtime
if sys.version_info >= (3, 15):  # cover-req-ge3.15
    from collections.abc import Callable as Callable, Mapping as Mapping
    import typing as t
else:  # cover-req-lt3.15
    # Hacks for imports prior to Python 3.15
    from _collections_abc import Callable as Callable, Mapping as Mapping
    from ._lazy_import_314 import typing as t

    frozendict = types.MappingProxyType

# These objects from "typing" are used at runtime
TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import (
        ParamSpec as _ParamSpec,
        overload as _overload,
    )
else:
    # Unlike the real overload, this does not register functions
    # Just return None so the function is unusable
    def _overload(func):
        return None

    # _ParamSpec appears to be from typing but isn't really
    # Obtain it without importing typing
    def _f[**P](spec: P): ...

    _ParamSpec = type(_f.__annotations__["spec"])


# I would like to use a new-style sentinel here for 3.15,
# but the type checker doesn't understand them yet.
class _Sentinel:
    # Sentinel object for the case where None is valid
    def __repr__(self) -> str:
        return "<Sentinel Object>"


_sentinel = _Sentinel()
TRANSFORMERS: dict[str, TransformerType] = {}  # This holds the dict of currently active transformations

type TransformerType = Callable[[EvaluationContext], AnnotationTransformer]


class AnnotationTransformer(ast.NodeTransformer):
    """
    A basic class for annotation transformations.

    This supports union syntax for forward references and avoiding transformations
    for `Annotated` objects that are not the type hint.
    """
    __slots__ = ("context", "extra_names")

    context: EvaluationContext
    extra_names: dict[str, object]

    def __init__(self, context: EvaluationContext):
        self.context = context

        # extra_names starts empty but should be unique to the transformer class
        # this is done to defer imports if the annotation types are not needed
        self.extra_names = {}

    @classmethod
    def enable(cls, module_name: str | None = None):
        module_name = sys._getframemodulename(1) if module_name is None else module_name
        if module_name is None:
            raise ValueError(
                "Enabling type transformations requires a module name and one could not be found"
            )
        patch_annotationlib()
        TRANSFORMERS[module_name] = cls

    def visit_BinOp(self, node):
        if isinstance(node.op, ast.BitOr):
            self.extra_names["__typing_union"] = types.UnionType
            node = ast.Subscript(
                value=ast.Name(id="__typing_union"),
                slice=ast.Tuple(elts=[node.left, node.right]),
            )

        self.generic_visit(node)
        return node

    def visit_Subscript(self, node):
        # General support to prevent transformation of typing.Annotated
        if (typing := sys.modules.get("typing")):
            name_node = node.value
            obj = self.extra_names.get(name_node)

            if obj is None:
                try:
                    obj, _ = self.context.evaluate(name_node)
                except Exception:
                    pass

            if obj is typing.Annotated:
                node.slice.elts[0] = self.visit(node.slice.elts[0])
                return node

        self.generic_visit(node)
        return node

    def visit_UnaryOp(self, node):
        self.generic_visit(node)
        return node


class _NameReplacer(ast.NodeTransformer):
    """
    This class is used to 'fix' names from ForwardRef objects to hide the internals
    """
    _names: Mapping[str, t.Any]

    def __init__(self, names: Mapping[str, t.Any]) -> None:
        self._names = names

    def visit_Name(self, node: ast.Name) -> ast.Name:
        if (new_name := self._names.get(node.id, _sentinel)) is not _sentinel:
            node = ast.Name(id=type_repr(new_name))
        return node


class EvaluationContext:
    # This class handles creating a "locals" dictionary for the evaluation
    # of annotations.
    # The class namespace, cells and type parameters are merged into one
    # dict for evaluation only when evaluation occurs in order to propagate
    # changes that occur *after* the annotation is retrieved.

    __slots__ = (
        "globals",
        "_locals",
        "_owner",
        "_is_class",
        "_cells",
        "_type_params",
        "_extra_names",  # Needed for ForwardRef evaluation in some cases
    )

    globals: dict[str, t.Any]
    _locals: Mapping[str, t.Any] | None
    _owner: object
    _is_class: bool
    _cells: Mapping[str, t.Any] | None
    _type_params: tuple[t.TypeVar | t.ParamSpec | t.TypeVarTuple, ...] | None
    _extra_names: dict[str, t.Any] | None

    def __init__(
        self,
        *,
        globals: dict[str, t.Any],
        locals: Mapping[str, t.Any] | None = None,
        owner: object = None,
        is_class: bool = False,
        cells: Mapping[str, t.Any] | None = None,
        type_params: tuple[t.TypeVar | t.ParamSpec | t.TypeVarTuple, ...] | None = None,
        extra_names: dict[str, t.Any] | None = None,
    ):
        self.globals = globals
        self._locals = locals
        self._owner = owner
        self._is_class = is_class
        self._cells = cells
        self._type_params = type_params
        self._extra_names = extra_names

    def __repr__(self):
        return f"<EvaluationContext global_keys={list(self.globals)!r}, local_keys={list(self.locals)!r}>"

    @classmethod
    def _from_forwardref(cls, ref: ForwardRef) -> t.Self:
        # Get the globals and locals contexts for reference evaluation
        # The globals logic is from annotationlib and covers some additional cases that are uncovered here
        owner = ref.__owner__

        globals = None

        if ref.__forward_module__ is not None:  # pragma: no cover
            globals = getattr(
                sys.modules.get(ref.__forward_module__, None), "__dict__", None
            )
        if globals is None:
            globals = ref.__globals__
        if globals is None:  # pragma: no cover
            if isinstance(owner, type):
                module_name = getattr(owner, "__module__", None)
                if module_name:
                    module = sys.modules.get(module_name, None)
                    if module:
                        globals = getattr(module, "__dict__", None)
            elif isinstance(owner, types.ModuleType):
                globals = getattr(owner, "__dict__", None)
            elif callable(owner):
                globals = getattr(owner, "__globals__", None)

        # If we pass None to eval() below, the globals of this module are used.
        if globals is None:  # pragma: no cover
            globals = {}

        # Convert a single `cell` into a dict
        # The context may evaluate additional names
        if isinstance(ref.__cell__, types.CellType):
            cells = {ref.__forward_arg__: ref.__cell__}
        else:
            cells = ref.__cell__

        return cls(
            globals=globals,
            owner=owner,
            is_class=ref.__forward_is_class__,
            cells=cells,
            extra_names=ref.__extra_names__,
        )

    def _compare_cells(self, other: EvaluationContext) -> bool:
        # Needed for `__eq__`
        if self._cells is other._cells:
            return True
        elif self._cells is None or other._cells is None:
            return False

        # fmt: off
        return (
            self._cells.keys() == other._cells.keys()
            and all(self._cells[k] is other._cells[k] for k in self._cells)
        )
        # fmt: on

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, EvaluationContext):
            return NotImplemented

        # Contexts are only equal if they hold the same references
        # not if the references happen to be equal when checked
        return (
            self.globals is other.globals
            and self._locals is other._locals
            and self._owner is other._owner
            and self._is_class == other._is_class
            and self._type_params is other._type_params
            and self._compare_cells(other)
        )

    @property
    def locals(self) -> dict[str, t.Any]:
        if self._locals is None:
            locals: dict[str, t.Any] = {}
            if isinstance(self._owner, type):
                locals.update(vars(self._owner))
        else:
            locals = dict(self._locals)

        # Handle type params
        if self._type_params is None and self._owner is not None:
            type_params = getattr(self._owner, "__type_params__", None)
        else:
            type_params = self._type_params

        # "Inject" type parameters into the local namespace
        # (unless they are shadowed by assignments *in* the local namespace),
        # as a way of emulating annotation scopes when calling `eval()`
        if type_params is not None:
            for param in type_params:
                locals.setdefault(param.__name__, param)

        # Add cell contents
        if isinstance(self._cells, dict):
            for cell_name, cell in self._cells.items():
                try:
                    cell_value = cell.cell_contents
                except ValueError:
                    pass
                else:
                    locals.setdefault(cell_name, cell_value)

        if self._extra_names is not None:
            locals.update(self._extra_names)

        return locals

    def evaluate(
        self,
        obj: object,
        use_forwardref: bool = False,
        extra_names: dict[str, t.Any] | None = None,
    ) -> tuple[t.Any, bool]:
        # returns the evaluated value and a boolean to indicate if ForwardRef was required
        if isinstance(obj, ast.expr):
            expr = ast.fix_missing_locations(ast.Expression(body=obj))
            code = compile(expr, "<annotate>", "eval")
        elif isinstance(obj, str):
            code = compile(obj, "<annotate>", "eval")
        elif isinstance(obj, types.CodeType):
            code = obj
        elif isinstance(obj, ForwardRef):
            code = obj.__forward_code__
        else:
            raise TypeError(
                "'obj' must be a string, ast expression, ForwardRef or code object"
            )

        locals = self.locals  # No need to copy as the property makes a new copy
        if extra_names is not None:
            locals |= extra_names

        try:
            return eval(code, globals=self.globals, locals=locals), False
        except Exception:
            if not use_forwardref:
                raise

        new_locals = annotationlib._StringifierDict(
            {**builtins.__dict__, **self.globals, **locals},
            globals=self.globals,
            owner=self._owner,
            is_class=self._is_class,
            format=Format.FORWARDREF,
        )

        result = eval(code, globals=self.globals, locals=new_locals)
        new_locals.transmogrify(self._cells)
        return result, True


class DeferredAnnotation:
    """
    This exists to handle evaluating objects that have already been evaluated
    in the required formats.

    'obj' can be any object

    Internally if obj is a string or an AST object and an evaluation context
    is provided, the context can be used to evaluate the annotation later.

    If obj is a ForwardRef, the evaluation context can be retrieved from the reference
    and does not need to be provided separately.

    Otherwise the object is treated as having already been evaluated, trying to
    evaluate as VALUE or FORWARDREF will return the original object, STRING will
    return type_repr of the object.
    """

    __slots__ = (
        "_obj",
        "_evaluation_context",
        "_as_str",
        "_resolved_value",
        "_origin",
        "_args",
        "_transformer",
    )

    _obj: object
    _evaluation_context: EvaluationContext | None
    _as_str: str | None
    _resolved_value: _Sentinel | t.Any

    # Origin and args for generics
    _origin: _Sentinel | None | DeferredAnnotation
    _args: None | tuple[DeferredAnnotation, ...]

    # AST Transformer for transforming annotations
    _transformer: AnnotationTransformer | None

    def __init__(
        self,
        obj: object,
        *,
        evaluation_context: EvaluationContext | None = None,
        resolved_value: _Sentinel | t.Any = _sentinel,
        resolved_string: None | str = None,
        transformer: AnnotationTransformer | None = None
    ) -> None:
        self._obj = obj
        self._evaluation_context = evaluation_context
        self._resolved_value = resolved_value
        self._as_str = resolved_string

        self._origin = _sentinel
        self._args = None

        self._transformer = transformer

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, DeferredAnnotation):
            return NotImplemented

        # AST expressions need to be compared as strings for equality
        self_obj = self._obj if not isinstance(self._obj, ast.expr) else self.as_str
        other_obj = other._obj if not isinstance(other._obj, ast.expr) else other.as_str

        # Compare property to correctly handle ForwardRef cases
        return (
            self_obj == other_obj
            and self.evaluation_context == other.evaluation_context
        )

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}({self.as_str!r})"

    def __replace__(
        self,
        *,
        obj=_sentinel,
        evaluation_context=None,
        resolved_value=_sentinel,
        resolved_string=None,
        transformer=None,
    ):
        if obj is _sentinel:
            if isinstance(self._obj, ast.expr):
                # Recreate the AST expression to make a new copy to prevent mutating the original
                obj = self.as_ast
            else:
                obj = self._obj

        if evaluation_context is None:
            evaluation_context = self.evaluation_context

        # resolved_value is not carried to a new annotation as the object or context will have changed
        # The string value on the other hand is kept from the original annotation
        return type(self)(
            obj=obj,
            evaluation_context=evaluation_context,
            resolved_value=resolved_value,
            resolved_string=self.as_str if resolved_string is None else resolved_string,
            transformer=self.transformer if transformer is None else transformer
        )

    def replace_transformer(self, transformer_type: TransformerType):
        """
        A simplified replace to change the transformer type for a class.

        If the instance does not have a context and so does not support transformations,
        this returns a copy of the original object without a transformer.
        """
        if context := self.evaluation_context:
            return self.__replace__(transformer=transformer_type(context))
        return self.__replace__()

    @property
    def is_resolved(self) -> bool:
        return self._resolved_value is not _sentinel

    @property
    def _raw_string(self) -> str:
        # Get the un-fixed string
        # This doesn't replace any extra_names
        if isinstance(self._obj, ast.expr):
            s = ast.unparse(self._obj)
        elif isinstance(self._obj, ForwardRef):
            s = self._obj.__forward_arg__
        elif isinstance(self._obj, str):
            s = self._obj
        else:
            s = type_repr(self._obj)
        return s

    @property
    def as_str(self) -> str:
        """
        Get a resolved representation of the annotation as a string
        This includes replacing any 'extra_names' from forward references

        :return: annotation as string
        """
        if self._as_str is None:
            self._as_str = self._raw_string

            # Replace any extra names for standard evaluation
            if self.evaluation_context and (names := self.evaluation_context._extra_names):
                # Skip AST work if the string is an identifier
                if self._raw_string.isidentifier():
                    if (name_obj := names.get(self._raw_string, _sentinel)) is not _sentinel:
                        self._as_str = type_repr(name_obj)
                else:
                    visitor = _NameReplacer(names)
                    ast_expr = ast.parse(self._raw_string, mode="eval").body
                    node = visitor.visit(ast_expr)
                    self._as_str = ast.unparse(node)

        return self._as_str

    @property
    def as_ast(self) -> ast.expr:
        """
        Get a raw representation of the annotation as an AST expression
        This does *not* include replacing any 'extra_names' from forward references.

        This is always reconstructed from a string to avoid users mutating the original AST

        :return: annotation as ast expression
        """
        return ast.parse(self._raw_string, mode="eval").body

    @property
    def evaluation_context(self) -> EvaluationContext | None:
        """
        Get the associated context which the annotation will use for evaluation
        This will be None if this was created from a resolved object or string
        annotation.

        :return: The context object, or None
        """
        if self._evaluation_context is None and isinstance(self._obj, ForwardRef):
            self._evaluation_context = EvaluationContext._from_forwardref(self._obj)
        return self._evaluation_context

    @property
    def transformer(self) -> AnnotationTransformer | None:
        return self._transformer

    @_overload
    def evaluate(
        self,
        format: t.Literal[Format.STRING],
        extra_names: dict[str, t.Any] | None = ...,
    ) -> str: ...

    @_overload
    def evaluate(
        self,
        format: Format = ...,
        extra_names: dict[str, t.Any] | None = ...,
    ) -> t.Any: ...

    def evaluate(
        self,
        format: Format = Format.VALUE,
        extra_names: dict[str, t.Any] | None = None,
    ) -> t.Any | str:
        """
        Attempt to evaluate the annotation

        :param format: A Format enum value from annotationlib,
                       defaults to Format.VALUE
        :param extra_names: A dictionary of additional names to use
                            when resolving or None, defaults to None
        :return: The annotation evaluated in the provided format
        """
        match format:
            case Format.VALUE | Format.FORWARDREF:
                if self._resolved_value is not _sentinel:
                    return self._resolved_value

                # Forward references don't have an evaluation context
                # As such they need to be handled separately
                use_forwardref = format == Format.FORWARDREF
                if isinstance(self._obj, ForwardRef):
                    try:
                        result = self._obj.evaluate(format=Format.VALUE)
                    except Exception:
                        if not use_forwardref:
                            raise
                        result = self._obj.evaluate(format=Format.FORWARDREF)
                    else:
                        self._resolved_value = result

                    return result

                # fmt: off
                if (
                    (context := self.evaluation_context)
                    and (isinstance(self._obj, (str, ast.expr)))
                ):
                    extra_names = dict(extra_names) if extra_names else {}
                    # Perform AST transformations if there is a transformer
                    if transformer := self.transformer:
                        eval_obj = transformer.visit(self.as_ast)
                        if transformer.extra_names:
                            extra_names |= transformer.extra_names
                    else:
                        eval_obj = self._obj

                    #fmt: on
                    try:
                        result = context.evaluate(
                            eval_obj,
                            use_forwardref,
                            extra_names,
                        )
                    except Exception:
                        if not use_forwardref:
                            raise
                    else:
                        if not result[1]:
                            self._resolved_value = result[0]
                        return result[0]

                    # Evaluation failed, try to construct a forwardref
                    # Needs to be the original or transformed string with original names
                    if isinstance(eval_obj, ast.expr) and self.transformer:
                        ref_str = ast.unparse(eval_obj)
                    else:
                        ref_str = self._raw_string

                    ref = ForwardRef(
                        ref_str,
                        owner=context._owner,
                        is_class=context._is_class,
                    )
                    # Patch in cell/globals/extra names
                    ref.__globals__ = context.globals
                    ref.__cell__ = context._cells
                    ref.__extra_names__ = extra_names

                    return ref

                elif isinstance(self._obj, ast.expr):
                    # AST object with no evaluation context - return as string
                    self._resolved_value = self.as_str
                    return self.as_str

                self._resolved_value = self._obj
                return self._obj
            case Format.STRING:
                return self.as_str
            case _:
                raise NotImplementedError(format)

    @property
    def __origin__(self) -> DeferredAnnotation | None:
        if isinstance(self._origin, _Sentinel):
            self._origin, self._args = self._get_origin_and_args()
        return self._origin

    @property
    def __args__(self) -> tuple[DeferredAnnotation, ...]:
        if self._args is None:
            self._origin, self._args = self._get_origin_and_args()
        return self._args

    def _get_origin_and_args(
        self,
    ) -> tuple[None | DeferredAnnotation, tuple[DeferredAnnotation, ...]]:
        if isinstance(self._obj, (str, ast.expr, ForwardRef)):
            if isinstance(self._obj, ast.expr):
                ast_expr = self._obj
            elif isinstance(self._obj, ForwardRef):
                ast_expr = self._obj.__ast_node__
                if ast_expr is None:
                    ast_expr = ast.parse(self._obj.__forward_arg__, mode="eval").body
            else:
                ast_expr = ast.parse(self._obj, mode="eval").body

            origin, args = _extract_origin_and_args_from_ast(
                ast_expr, self.evaluation_context
            )
        else:
            # Use typing directly if it available
            if typing := sys.modules.get("typing"):
                origin = typing.get_origin(self._obj)
                if origin is not None:
                    origin = DeferredAnnotation(origin)
                args = tuple(
                    DeferredAnnotation(arg) for arg in typing.get_args(self._obj)
                )
            else:
                # Potentially standard generics or no origin
                try:
                    base_origin = self._obj.__origin__
                    base_args = self._obj.__args__
                except AttributeError:
                    return None, ()

                origin = DeferredAnnotation(base_origin)

                # Special case - unflatten callable args if not a ParamSpec
                # Being a Concatenate alias would require typing to be imported
                unflatten_args = base_origin is Callable and not (
                    len(base_args) == 2
                    and (
                        base_args[0] is ...
                        or isinstance(base_args[0], (list, tuple, _ParamSpec))
                    )
                )
                if unflatten_args:
                    base_args = (list(base_args[:-1]), base_args[-1])

                args = tuple(DeferredAnnotation(arg) for arg in base_args)

        return origin, args


class ReAnnotate:
    """
    Create a new `__annotate__` callable from existing annotations.

    If the annotations are DeferredAnnotation objects, these are used directly.
    Otherwise they will be converted.

    Internally in Python 3.15+ these are stored as a frozendict to prevent
    modification.
    """

    __slots__ = ("_deferred_annotations",)

    _deferred_annotations: Mapping[str, DeferredAnnotation]

    def __init__(self, annotations: dict[str, t.Any]) -> None:
        new_annos = {
            k: v if isinstance(v, DeferredAnnotation) else DeferredAnnotation(v)
            for k, v in annotations.items()
        }
        self._deferred_annotations = frozendict(new_annos)  # pyright: ignore[reportCallIssue]

    @property
    def deferred_annotations(self) -> dict[str, DeferredAnnotation]:
        return dict(self._deferred_annotations)

    @_overload
    def __call__(self, format: t.Literal[Format.STRING], /) -> dict[str, str]: ...

    @_overload
    def __call__(
        self,
        format: Format,
        /,
    ) -> dict[str, t.Any]: ...

    def __call__(self, format: Format, /) -> dict[str, t.Any]:
        match format:
            case Format.VALUE | Format.FORWARDREF | Format.STRING:
                return {
                    k: v.evaluate(format=format)
                    for k, v in self._deferred_annotations.items()
                }
            case _:
                raise NotImplementedError(format)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.deferred_annotations!r})"


@_overload
def call_annotate_deferred(
    annotate: ReAnnotate,
    *,
    owner: object = ...,
    skip_globals_check: bool = ...,
    _is_evaluate: t.Literal[False] = ...,
) -> dict[str, DeferredAnnotation]: ...


@_overload
def call_annotate_deferred(
    annotate: Callable[[Format], t.Any],
    *,
    owner: object = ...,
    skip_globals_check: bool = ...,
    _is_evaluate: t.Literal[True],
) -> DeferredAnnotation: ...


@_overload
def call_annotate_deferred(
    annotate: Callable[[Format], dict[str, t.Any]],
    *,
    owner: object = ...,
    skip_globals_check: bool = ...,
    _is_evaluate: t.Literal[False] = ...,
) -> dict[str, DeferredAnnotation]: ...


def call_annotate_deferred(
    annotate: ReAnnotate |  Callable[[Format], dict[str, t.Any]] | Callable[[Format], t.Any],
    *,
    owner: object = None,
    skip_globals_check: bool = False,
    _is_evaluate: bool = False,
) -> dict[str, DeferredAnnotation] | DeferredAnnotation:
    """
    Call an annotate function in a way to retrieve deferred annotations.

    Unlike annotationlib.call_annotate_function this includes an option to skip the check that
    ``Format.VALUE_WITH_FAKE_GLOBALS`` is supported. This makes it possible to avoid evaluating the
    annotations, which the check requires. This is intended to make it possible to gather deferred
    annotations without triggering any lazy imports until/unless they are subsequently evaluated.
    This should only be used if it is known that the ``__annotate__`` function has been generated by
    CPython and has not been replaced by the user.

    :param annotate: ``__annotate__`` function
    :param owner: The object that owns the annotate function, if it exists
    :param skip_globals_check: Skip the call to VALUE_WITH_FAKE_GLOBALS - assume it is supported
    :returns: a dictionary of string keys and ``DeferredAnnotation`` values
    """

    try:
        return annotate.deferred_annotations  # type: ignore[union-attr]
    except AttributeError:
        pass

    value_annotations: _Sentinel | dict[str, t.Any] = _sentinel

    module_name = getattr(annotate, "__module__", None)
    if module_name:
        transformer_cls = TRANSFORMERS.get(module_name)
    else:
        transformer_cls = None

    if not skip_globals_check:
        try:
            # If there is no transformer and VALUE annotations work, cache them for later
            if transformer_cls:
                annotate(Format.VALUE_WITH_FAKE_GLOBALS)
            else:
                value_annotations = annotate(Format.VALUE_WITH_FAKE_GLOBALS)
        except NotImplementedError:
            # Deferred annotations and VALUE_WITH_FAKE_GLOBALS are not supported: fallback to VALUE
            return {k: DeferredAnnotation(v) for k, v in annotate(Format.VALUE).items()}
        except Exception:
            pass

    # Very rare case where __annotate__ appears to support VALUE_WITH_FAKE_GLOBALS
    # but is not actually a function.
    if not isinstance(annotate, types.FunctionType):
        # Try calling with VALUE annotations
        try:
            return {k: DeferredAnnotation(v) for k, v in annotate(Format.VALUE).items()}
        except Exception:
            raise TypeError(
                "Evaluating in the fake globals context is "
                f"only supported for functions, not {type(annotate)!r}"
            )

    # Logic taken from call_annotate_function in annotationlib.py
    # Modified from the logic for STRING annotations
    globals = annotationlib._StringifierDict({}, format=Format.STRING)
    is_class = isinstance(owner, type)
    closure, cell_dict = annotationlib._build_closure(
        annotate, owner, is_class, globals, allow_evaluation=False
    )
    func = types.FunctionType(
        annotate.__code__,
        globals,
        closure=closure,
        argdefs=annotate.__defaults__,
        kwdefaults=annotate.__kwdefaults__,
    )
    annos = func(Format.VALUE_WITH_FAKE_GLOBALS)

    context = EvaluationContext(
        globals=annotate.__globals__,
        locals=None,
        owner=owner,
        is_class=is_class,
        cells=cell_dict,
    )

    transformer = transformer_cls(context) if transformer_cls else None

    # Don't add an evaluation context for literal strings in annotations
    # This prevents them from being accidentally evaluated
    # See TestStringLiteral
    if _is_evaluate:
        return DeferredAnnotation(
            (
                annos.__ast_node__
                if isinstance(annos, annotationlib._Stringifier)
                else annotationlib._stringify_single(annos)
            ),
            evaluation_context=context if not isinstance(annos, str) else None,
            transformer=transformer if not isinstance(annos, str) else None,
            resolved_value=value_annotations,
        )
    else:
        # The only instance of _Sentinel that value_annotations can be is _sentinel
        # Type checkers don't necessarily understand this so ignore them here
        if not isinstance(annos, dict):
            if owner:
                errmsg = f"{owner!r}.__annotate__ returned a non-dict"
            else:
                errmsg = f"{annotate!r} returned a non-dict"
            raise TypeError(errmsg)

        if value_annotations is _sentinel:
            deferred_annos = {
                key: DeferredAnnotation(
                    (
                        val.__ast_node__
                        if isinstance(val, annotationlib._Stringifier)
                        else annotationlib._stringify_single(val)
                    ),
                    evaluation_context=context if not isinstance(val, str) else None,
                    transformer=transformer if not isinstance(val, str) else None,
                    resolved_value=_sentinel,
                )
                for key, val in annos.items()
            }
        else:
            # Filter out keys that are not in value annotations
            deferred_annos = {
                key: DeferredAnnotation(
                    (
                        val.__ast_node__
                        if isinstance(val, annotationlib._Stringifier)
                        else annotationlib._stringify_single(val)
                    ),
                    evaluation_context=context if not isinstance(val, str) else None,
                    transformer=transformer if not isinstance(val, str) else None,
                    resolved_value=value_annotations[key],  # type: ignore
                )
                for key, val in annos.items()
                if key in value_annotations  # type: ignore
            }

        return deferred_annos


def call_evaluate_deferred(
    evaluate: Callable[[Format], t.Any],
    *,
    owner: object = None,
    skip_globals_check: bool = False,
) -> DeferredAnnotation:
    return call_annotate_deferred(
        evaluate,
        owner=owner,
        skip_globals_check=skip_globals_check,
        _is_evaluate=True,
    )


def get_deferred_annotations(
    obj: t.Any,
    *,
    skip_globals_check: bool = False,
) -> dict[str, DeferredAnnotation]:
    """
    Extend annotationlib.get_annotations to handle `Format.DEFERRED`
    """
    annotate = getattr(obj, "__annotate__", None)

    if annotate is not None:
        ann = call_annotate_deferred(
            annotate,
            owner=obj,
            skip_globals_check=skip_globals_check,
        )
        # call_annotate_deferred will always return a new dict
        return ann

    # Fallback, try unpatched `__annotations__`
    ann = _get_dunder_annotations(obj)

    if ann is not None:
        return {k: DeferredAnnotation(v) for k, v in ann.items()}
    elif isinstance(obj, type) or callable(obj):
        return {}

    raise TypeError(f"{obj!r} does not have annotations")


# Typing Helpers
def _unwrap_union_syntax(expr: ast.BinOp) -> list[ast.expr]:
    args = []
    left_elt = expr.left
    if isinstance(left_elt, ast.BinOp) and isinstance(left_elt.op, ast.BitOr):
        args.extend(_unwrap_union_syntax(left_elt))
    else:
        args.append(left_elt)
    args.append(expr.right)
    return args


def _extract_origin_and_args_from_ast(
    ast_expr: ast.expr,
    context: EvaluationContext | None,
) -> tuple[None | DeferredAnnotation, tuple[DeferredAnnotation, ...]]:

    origin: None | DeferredAnnotation = None
    args: tuple[DeferredAnnotation, ...] = ()

    if isinstance(ast_expr, ast.Subscript):
        # Handle subscript syntax
        ast_origin = ast_expr.value
        if isinstance(ast_expr.slice, ast.Tuple):
            ast_args = ast_expr.slice.elts
        else:
            ast_args = [ast_expr.slice]

        origin = DeferredAnnotation(ast_origin, evaluation_context=context)
        args = tuple(
            DeferredAnnotation(arg, evaluation_context=context)
            for arg in ast_args
        )  # fmt: skip

    elif isinstance(ast_expr, ast.BinOp) and isinstance(ast_expr.op, ast.BitOr):
        # Handle union syntax
        ast_args = _unwrap_union_syntax(ast_expr)
        origin = DeferredAnnotation(types.UnionType)
        args = tuple(
            DeferredAnnotation(arg, evaluation_context=context)
            for arg in ast_args
        )  # fmt: skip

    return origin, args


def get_origin(anno: DeferredAnnotation) -> DeferredAnnotation | None:
    return anno.__origin__


def get_args(anno: DeferredAnnotation) -> tuple[DeferredAnnotation, ...]:
    return anno.__args__


# Type transformation patching support
# This logic replaces call_annotate_function in annotationlib with one that
# transforms annotate functions from modules that have been registered
_old_call_annotate = annotationlib.call_annotate_function

# Needs to be replaced for Format.VALUE in get_annotations
_old_get_dunder_annotations = annotationlib._get_dunder_annotations


def _patched_call_annotate_function(annotate, format, *, owner=None, _is_evaluate=False, **kwargs):
    if isinstance(annotate, ReAnnotate):
        return annotate(format)

    module = getattr(annotate, "__module__", None)
    if module in TRANSFORMERS:
        if _is_evaluate:
            anno = call_evaluate_deferred(annotate)
            return anno.evaluate(format)
        else:
            # For caching/performance, we replace the original annotate function on the object
            new_annotate = ReAnnotate(call_annotate_deferred(annotate, owner=owner))
            if owner is not None:
                owner.__annotate__ = new_annotate
            return new_annotate(format)

    return _old_call_annotate(  # type: ignore
        annotate,
        format,
        owner=owner,
        _is_evaluate=_is_evaluate,
        **kwargs
    )


def _patched_get_dunder_annotations(obj):
    module = getattr(obj, "__module__", None)
    # Block __annotations__ if the module has a transformer and the object has an
    # __annotate__ function.
    if module in TRANSFORMERS and getattr(obj, "__annotate__", None) is not None:
        return None
    return _old_get_dunder_annotations(obj)


def patch_annotationlib() -> None:
    """
    Patch the annotation retrieval functions in annotationlib to support type transformations.

    This is called automatically when enabling an AnnotationTransformer, but can be called manually
    before other modules may be imported to improve startup time as it traverses all existing modules
    to patch `call_annotate_function` if it has not already been replaced.
    """
    if annotationlib.call_annotate_function is not _patched_call_annotate_function:
        # Update the wrappers as they are being added - done to defer the `functools` import
        from functools import update_wrapper
        update_wrapper(_patched_call_annotate_function, _old_call_annotate)
        update_wrapper(_patched_get_dunder_annotations, _old_get_dunder_annotations)

        annotationlib.call_annotate_function = _patched_call_annotate_function
        annotationlib._get_dunder_annotations = _patched_get_dunder_annotations
        # Attempt to replace all references in existing modules
        # Only for call_annotate_function as _get_dunder_annotations is private
        for name, module in sys.modules.items():
            if name == __name__:
                # Don't replace the function in this module
                continue

            module_dict = module.__dict__
            for k, v in module_dict.copy().items():
                if v is _old_call_annotate:
                    module_dict[k] = _patched_call_annotate_function
