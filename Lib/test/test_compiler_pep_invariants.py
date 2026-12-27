"""Pure-Python PEP verification suite for compiler scope and namespace invariants.

Covers PEP 649 / PEP 749 (deferred annotations & __annotate__), PEP 695
(type parameter & type alias scopes), PEP 709 (inlined comprehensions),
PEP 3155 (__qualname__), and Python Execution Model class/exec namespaces.

Tests are split into two classes:
1. PurePythonBehavioralPEPTests: runtime/semantic behaviors observable in pure
   Python execution without inspecting code objects or bytecode.
2. CodeObjectAndBytecodeInvariantTests: compiler metadata, code-object slot,
   co_flags, and bytecode invariants observable via code attributes or `dis`.
"""

import dis
import inspect
import symtable
import textwrap
import unittest


def _run_module(source, filename="<test_pep>"):
    ns = {}
    code = compile(textwrap.dedent(source), filename, "exec")
    exec(code, ns)
    return ns


def _find_nested_code(code, prefix):
    for const in code.co_consts:
        if isinstance(const, type(code)):
            if const.co_name == prefix or const.co_name.startswith(prefix):
                return const
            found = _find_nested_code(const, prefix)
            if found is not None:
                return found
    return None


class PurePythonBehavioralPEPTests(unittest.TestCase):
    """Runtime behavioral tests grounded in PEPs 649, 695, 709, 749, and 3155."""

    def test_generic_function_annotate_qualname_pep3155_pep649(self):
        # PEP 3155 + PEP 649: __annotate__.__qualname__ on a module-level
        # generic function must include the function's qualname, matching
        # non-generic functions and nested/method generic functions.
        # Unmodified 3.15.2 HEAD drops the function name ('__annotate__')
        # because compile.c skips TypeParametersBlock at stack_size == 2
        # before applying ste_function_name.
        ns = _run_module("""
            def plain(x: int) -> int:
                return x

            def generic[T](x: T) -> T:
                return x

            async def async_generic[T](x: T) -> T:
                return x

            def outer():
                def inner[T](x: T) -> T:
                    return x
                return inner

            class Owner:
                def method[T](self, x: T) -> T:
                    return x
        """)
        self.assertEqual(ns["plain"].__annotate__.__qualname__, "plain.__annotate__")
        self.assertEqual(
            ns["generic"].__annotate__.__qualname__,
            "generic.__annotate__",
        )
        self.assertEqual(
            ns["async_generic"].__annotate__.__qualname__,
            "async_generic.__annotate__",
        )
        self.assertEqual(
            ns["outer"]().__annotate__.__qualname__,
            "outer.<locals>.inner.__annotate__",
        )
        self.assertEqual(
            ns["Owner"].method.__annotate__.__qualname__,
            "Owner.method.__annotate__",
        )

    def test_generic_annotation_lambda_qualname_no_internal_scope_leak(self):
        # PEP 3155 + PEP 649 + PEP 695: annotations on functions evaluate in
        # the enclosing scope, so nested lambdas must not leak the synthetic
        # '<generic parameters of ...>' scope name into __qualname__.
        ns = _run_module("""
            def plain(x: (lambda: 1)):
                pass

            def generic[T](x: (lambda: T)):
                pass

            class Owner:
                def plain_method(self, x: (lambda: 1)):
                    pass

                def generic_method[T](self, x: (lambda: T)):
                    pass
        """)
        self.assertEqual(ns["plain"].__annotations__["x"].__qualname__, "<lambda>")
        self.assertEqual(ns["generic"].__annotations__["x"].__qualname__, "<lambda>")
        self.assertEqual(
            ns["Owner"].plain_method.__annotations__["x"].__qualname__,
            "Owner.<lambda>",
        )
        self.assertEqual(
            ns["Owner"].generic_method.__annotations__["x"].__qualname__,
            "Owner.<lambda>",
        )

    def test_class_body_annotate_func_not_leaked_during_execution_pep749(self):
        # PEP 649 / PEP 749: module __annotate__ is bound at module start to
        # support partially executed modules (circular imports), whereas class
        # bodies assemble __annotate_func__ only at the end of class execution
        # for type.__new__; '__annotate_func__' must not be visible in class
        # locals() mid-body or be pre-overwritten before body completion.
        ns = _run_module("""
            class Probe:
                x: int
                saw_annotate_func = "__annotate_func__" in locals()

            class ExplicitWins:
                x: int
                __annotate_func__ = staticmethod(lambda fmt: {"override": str})
        """)
        self.assertFalse(ns["Probe"].saw_annotate_func)
        self.assertEqual(ns["ExplicitWins"].__annotations__, {"x": int})

    def test_module_partial_execution_annotate_early_pep649_pep749(self):
        # PEP 649 / PEP 749: at module scope, __annotate__ must already exist
        # before subsequent statements execute (supporting partial execution).
        ns = _run_module("""
            x: int = 1
            early = globals()["__annotate__"](1)
            y: str = "hi"
        """)
        self.assertEqual(ns["early"], {"x": int})
        self.assertEqual(ns["__annotate__"](1), {"x": int, "y": str})

    def test_pep709_module_comprehension_exec_separate_globals_locals(self):
        # PEP 709 + Python Execution Model 4.2.2: inside exec(src, g, l) with
        # separate globals and locals dicts, module-level inlined
        # comprehensions must still resolve locals via LOAD_NAME rather than
        # skipping locals via LOAD_GLOBAL, even when globals also defines the name.
        g = {"x": "from_global", "y": "from_global"}
        l = {}
        exec(
            textwrap.dedent("""
                x = "from_local"
                res = [x for _ in [1]]
                walrus = [(z := x) for _ in [1]]
                loop_res = [y for y in ["iter_val"]]
                after_y = y
            """),
            g,
            l,
        )
        self.assertEqual(l["res"], ["from_local"])
        self.assertEqual(l["walrus"], ["from_local"])
        # PEP 572 + PEP 709: walrus in a module-level comprehension targets
        # module globals (DEF_GLOBAL / STORE_GLOBAL), so it writes to `g`,
        # whereas `[x for ...]` reads `x` from `l` via LOAD_NAME.
        self.assertEqual(g["z"], "from_local")
        self.assertNotIn("z", l)
        self.assertEqual(l["loop_res"], ["iter_val"])
        self.assertEqual(l["after_y"], "from_global")

    def test_pep709_class_comprehension_namespace_isolation_and_exec_gl(self):
        # PEP 709 + Python Execution Model 4.2.2: comprehensions in a class
        # body cannot see class-namespace bindings, bypass exec()'s separate
        # locals dict to resolve globals/enclosing functions, and keep loop
        # variables isolated from the class dict and outer functions.
        g = {"ext": "from_global"}
        l = {"ext": "from_exec_local"}
        exec(
            textwrap.dedent("""
                class C:
                    ext = "from_class"
                    from_comp = [ext for _ in [1]]
                    shadow_loop = [ext for ext in ("a", "b")]
                res_comp = C.from_comp
                res_loop = C.shadow_loop
                after_ext = C.ext
            """),
            g,
            l,
        )
        self.assertEqual(l["res_comp"], ["from_global"])
        self.assertEqual(l["res_loop"], ["a", "b"])
        self.assertEqual(l["after_ext"], "from_class")

        with self.assertRaises(NameError):
            _run_module("""
                class Bad:
                    cls_only = 1
                    vals = [cls_only for _ in [1]]
            """)

    def test_pep695_pep649_class_scope_vs_nested_comp_and_lambda(self):
        # PEP 695 + PEP 649: annotation scopes (annotations, TypeAlias,
        # TypeParameters) directly inside a class body see class bindings,
        # whereas nested scopes inside them (comprehensions, lambdas) do not.
        ns = _run_module("""
            x = "global"
            class C:
                x = "class"
                direct_ann: x
                comp_ann: [x for _ in [1]]
                type direct_alias = x
                type comp_alias = [x for _ in [1]]
                type lambda_alias = lambda: x
                def meth[T: [x for _ in [1]]](self, a: x, b: [x for _ in [1]]):
                    return T
        """)
        cls = ns["C"]
        self.assertEqual(cls.__annotations__["direct_ann"], "class")
        self.assertEqual(cls.__annotations__["comp_ann"], ["global"])
        self.assertEqual(cls.direct_alias.__value__, "class")
        self.assertEqual(cls.comp_alias.__value__, ["global"])
        self.assertEqual(cls.lambda_alias.__value__(), "global")
        self.assertEqual(cls.meth.__type_params__[0].__bound__, ["global"])
        self.assertEqual(cls.meth.__annotations__["a"], "class")
        self.assertEqual(cls.meth.__annotations__["b"], ["global"])

    def test_pep649_pep695_format_name_binding_and_shadowing(self):
        # PEP 649 / PEP 695: compiler-generated evaluators use an internal
        # '.format' parameter in pass 1 so user variables named 'format' in
        # annotations, type aliases, or bounds never collide (even as cells).
        ns = _run_module("""
            ann_cell: [(lambda: format) for format in [int]]
            ann_fast: [format for format in [int]]
            type alias_cell = [(lambda: format) for format in [int]]
            type alias_fast = [format for format in [int]]

            def outer(format):
                type local_alias = list[format]
                def inner(x: format):
                    pass
                return local_alias, inner

            class Box:
                format = str
                type cls_alias = list[format]
                cls_ann: list[format]
        """)
        self.assertEqual([fn() for fn in ns["__annotate__"](1)["ann_cell"]], [int])
        self.assertEqual(ns["__annotate__"](1)["ann_fast"], [int])
        self.assertEqual([fn() for fn in ns["alias_cell"].__value__], [int])
        self.assertEqual(ns["alias_fast"].__value__, [int])
        local_alias, inner = ns["outer"](bytes)
        self.assertEqual(local_alias.__value__, list[bytes])
        self.assertEqual(inner.__annotations__, {"x": bytes})
        self.assertEqual(ns["Box"].cls_alias.__value__, list[str])
        self.assertEqual(ns["Box"].__annotations__, {"cls_ann": list[str]})

    def test_pep3155_genexpr_qualname_no_dot_locals(self):
        # Intentional PEP 3155 / CPython convention (not a bug): <genexpr> does
        # not append '.<locals>' before nested children.
        ns = _run_module("""
            def f():
                gen = ((lambda: x) for x in [1])
                return gen.__qualname__, next(gen).__qualname__
        """)
        gen_qn, lam_qn = ns["f"]()
        self.assertEqual(gen_qn, "f.<locals>.<genexpr>")
        self.assertEqual(lam_qn, "f.<locals>.<genexpr>.<lambda>")

    def test_symtable_api_consistency(self):
        # Public symtable API must preserve block hierarchy and identifiers
        # across module, class, generic method, type alias, and comprehension.
        src = textwrap.dedent("""
            import math
            x: int = 1
            class C[T: int]:
                y: T
                def m[U](self, a: U = 1) -> U:
                    return [z for z in (a,)]
            type Alias[V = str] = list[V]
        """)
        st = symtable.symtable(src, "<st>", "exec")
        self.assertEqual(st.get_type(), "module")
        self.assertTrue(st.lookup("math").is_imported())
        children_by_name = {c.get_name(): c for c in st.get_children()}
        self.assertEqual(children_by_name["__annotate__"].get_type(), "annotation")
        tp_c = children_by_name["C"]
        self.assertEqual(tp_c.get_type(), "type parameters")
        cls_c = [c for c in tp_c.get_children() if c.get_type() == "class"][0]
        self.assertEqual(cls_c.get_name(), "C")
        tp_m = [c for c in cls_c.get_children() if c.get_name() == "m"][0]
        self.assertEqual(tp_m.get_type(), "type parameters")
        fn_m = [c for c in tp_m.get_children() if c.get_type() == "function"][0]
        comp_m = [
            c for c in fn_m.get_children()
            if c.get_type() == "inlined comprehension"
        ][0]
        self.assertIn("z", comp_m.get_identifiers())

    def test_pep572_pep695_pep649_walrus_disallowed_in_class_type_ann_comps(self):
        # PEP 572 + PEP 695 + PEP 649: walrus (:=) inside comprehensions in
        # class bodies, type parameter scopes, type aliases, or annotations
        # must raise SyntaxError.
        bad_cases = [
            "class C:\n    [(x := 1) for _ in [1]]\n",
            "class C:\n    x: [(y := 1) for _ in [1]]\n",
            "class C[T: [(x := 1) for _ in [1]]]:\n    pass\n",
            "type A = [(x := 1) for _ in [1]]\n",
            "x: (y := 1)\n",
        ]
        for src in bad_cases:
            with self.subTest(src=src):
                with self.assertRaises(SyntaxError):
                    compile(src, "<bad_walrus>", "exec")


class CodeObjectAndBytecodeInvariantTests(unittest.TestCase):
    """Code-object metadata, co_flags, and bytecode invariants."""

    def test_generic_method_has_co_method_flag(self):
        # PEP 703 / inspect.CO_METHOD: functions defined directly inside a
        # class body must carry CO_METHOD even when generic ([T]).
        # Unmodified 3.15.2 HEAD drops CO_METHOD because symtable pushes
        # TypeParametersBlock before ste_new() checks ClassBlock.
        ns = _run_module("""
            class C:
                def plain(self):
                    return 1
                def generic[T](self):
                    return T
                async def async_plain(self):
                    return 1
                async def async_generic[T](self):
                    return T
        """)
        cls = ns["C"]
        for name in ("plain", "generic", "async_plain", "async_generic"):
            with self.subTest(method=name):
                flags = getattr(cls, name).__code__.co_flags
                self.assertTrue(
                    flags & inspect.CO_METHOD,
                    f"{name} missing CO_METHOD (co_flags={flags:#x})",
                )

    def test_annotated_module_no_unused_conditional_annotations_cellvar(self):
        # PEP 649: module __conditional_annotations__ is stored/loaded as a
        # module global (STORE_NAME / LOAD_NAME / LOAD_GLOBAL), never a cell.
        # Unmodified 3.15.2 HEAD erroneously allocates a dead cellvar slot.
        for src in ("x: int = 1\n", "if True:\n    x: int = 1\n"):
            with self.subTest(src=src):
                co = compile(src, "<mod>", "exec")
                self.assertEqual(co.co_cellvars, ())
                self.assertEqual(co.co_nlocals, 0)
                make_cells = [
                    ins for ins in dis.get_instructions(co)
                    if ins.opname == "MAKE_CELL"
                    and ins.argval == "__conditional_annotations__"
                ]
                self.assertEqual(make_cells, [])

    def test_type_alias_and_type_var_evaluators_use_format_param_name(self):
        # PEP 649 / PEP 695: compiler-generated evaluator functions should expose
        # 'format' in co_varnames[0] consistently with __annotate__ rather than
        # leaking '.format' and relying on inspect.py's '.format' workaround.
        ns = _run_module("""
            type Alias[T] = list[T]
            def f[T: int = int, **P = int, *Ts = int]():
                pass
            def g[U: (int, str)]():
                pass
        """)
        t_param, p_param, ts_param = ns["f"].__type_params__
        u_param, = ns["g"].__type_params__
        evaluators = [
            ns["Alias"].evaluate_value,
            t_param.evaluate_bound,
            t_param.evaluate_default,
            p_param.evaluate_default,
            ts_param.evaluate_default,
            u_param.evaluate_constraints,
        ]
        for ev in evaluators:
            with self.subTest(evaluator=ev):
                self.assertEqual(ev.__code__.co_varnames[0], "format")
                args, varargs, varkw = inspect.getargs(ev.__code__)
                self.assertEqual(args, ["format"])
                self.assertIsNone(varargs)
                self.assertIsNone(varkw)

    def test_generic_function_without_defaults_no_phantom_dot_defaults(self):
        # PEP 695: symtable.c checks `args->defaults != NULL` on an ASDL seq
        # that is non-NULL even when empty, allocating a phantom '.defaults'
        # local in <generic parameters of f> when co_argcount == 0.
        src = textwrap.dedent("""
            def generic_no_defaults[T](x: T, /) -> T:
                return x
            async def async_no_defaults[T](x: T, /) -> T:
                return x
        """)
        co = compile(src, "<tp>", "exec")
        for prefix in (
            "<generic parameters of generic_no_defaults>",
            "<generic parameters of async_no_defaults>",
        ):
            with self.subTest(prefix=prefix):
                tp_co = _find_nested_code(co, prefix)
                self.assertIsNotNone(tp_co)
                self.assertEqual(tp_co.co_argcount, 0)
                self.assertNotIn(".defaults", tp_co.co_varnames)
                self.assertNotIn(".kwdefaults", tp_co.co_varnames)

    def test_module_comprehension_preserves_import_originated_call_lowering(self):
        # Unmodified 3.15.2 HEAD's TweakInlinedComprehensionScopes mutates
        # st_top->ste_symbols in place during module-level comprehensions,
        # erasing DEF_IMPORT on 'math' and causing is_import_originated() to
        # emit LOAD_ATTR (sqrt + NULL|self) instead of LOAD_ATTR (sqrt); PUSH_NULL.
        src = textwrap.dedent("""
            import math
            direct = math.sqrt(4)
            in_comp = [math.sqrt(x) for x in [4]]
        """)
        co = compile(src, "<mod_comp>", "exec")
        sqrt_loads = [
            ins for ins in dis.get_instructions(co)
            if ins.opname == "LOAD_ATTR" and ins.argval == "sqrt"
        ]
        self.assertEqual(len(sqrt_loads), 2)
        for ins in sqrt_loads:
            self.assertEqual(
                ins.arg & 1,
                0,
                f"Expected non-method LOAD_ATTR for imported module attr, got {ins.argrepr!r}",
            )

    def test_class_comprehension_does_not_materialize_globals_in_varnames(self):
        # PEP 709: in class-body comprehensions, referenced globals (e.g.
        # 'range', 'int') must not be added to co_varnames (proving the dead
        # in_class_block branch in HEAD's codegen_push_inlined_comprehension_locals
        # must remain inactive).
        src = textwrap.dedent("""
            class C:
                vals = [int(i) for i in range(3)]
        """)
        co = compile(src, "<cls_comp>", "exec")
        cls_co = _find_nested_code(co, "C")
        self.assertIsNotNone(cls_co)
        self.assertEqual(cls_co.co_varnames, ("i",))
        self.assertNotIn("int", cls_co.co_varnames)
        self.assertNotIn("range", cls_co.co_varnames)
        self.assertNotIn(".0", cls_co.co_varnames)

    def test_class_nested_inlined_comprehensions(self):
        # Nested inlined comprehensions inside a class body: inner FREE refs
        # to outer comprehension locals must use FAST (not DEREF_FREE), while
        # FREE refs to an enclosing function shadowed by a class local must
        # still use DEREF_FREE.
        ns = _run_module("""
            class C:
                in_elt = [[a for _ in [0]] for a in [1, 2]]
                in_if = [a for a in [1, 2] if [a for _ in [0]] == [2]]

            def outer():
                y = 10
                class Inner:
                    y = 99
                    vals = [(x, y) for x in [1, 2]]
                    nested = [[(x, y) for _ in [0]] for x in [1]]
                return Inner.vals, Inner.nested

            outer_res = outer()
        """)
        self.assertEqual(ns["C"].in_elt, [[1], [2]])
        self.assertEqual(ns["C"].in_if, [2])
        self.assertEqual(ns["outer_res"], ([(1, 10), (2, 10)], [[(1, 10)]]))


if __name__ == "__main__":
    unittest.main()
