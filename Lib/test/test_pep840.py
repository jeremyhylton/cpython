import collections
import enum
import symtable
import sys
import unittest


pep840_global = "global_val"


class Pep840ClassNamespaceTests(unittest.TestCase):
    def test_pep840_verbatim_del_example(self):
        ns = {"x": 0}
        exec(
            "def f():\n"
            "    x = 1\n"
            "    class A:\n"
            "        x = 2\n"
            "        del x\n"
            "        a = x\n"
            "    return A\n"
            "res = f()\n",
            ns,
        )
        self.assertEqual(ns["res"].a, 1)
        self.assertEqual(ns["x"], 0)
        self.assertFalse(hasattr(ns["res"], "x"))

    def test_class_local_read_before_assign_in_function(self):
        ns = {"x": 0}
        exec(
            "def f(x):\n"
            "    class A:\n"
            "        a = x\n"
            "        x = 42\n"
            "    return A\n"
            "A = f(1)\n",
            ns,
        )
        self.assertEqual(ns["A"].a, 1)
        self.assertEqual(ns["A"].x, 42)
        self.assertEqual(ns["x"], 0)

    def test_class_local_read_before_assign_at_module_level(self):
        class A:
            a = pep840_global
            pep840_global = "class_val"

        self.assertEqual(A.a, "global_val")
        self.assertEqual(A.pep840_global, "class_val")
        self.assertEqual(pep840_global, "global_val")

    def test_self_aliasing_method_default_decorator_and_base(self):
        def outer():
            x = "enclosing_x"
            def dec(fn):
                fn.tagged = x
                return fn

            class Base:
                kind = "enclosing_base"

            class A(Base):
                x = x
                def method(self, arg=x):
                    return arg

                @dec
                def decorated(self):
                    return "ok"

                def dec(fn):
                    return fn

                class Base:
                    kind = "class_base"

                sub = Base

            return A

        cls = outer()
        self.assertEqual(cls.x, "enclosing_x")
        self.assertEqual(cls().method(), "enclosing_x")
        self.assertEqual(cls.decorated.tagged, "enclosing_x")
        self.assertEqual(cls.__bases__[0].kind, "enclosing_base")
        self.assertEqual(cls.sub.kind, "class_base")

    def test_cython_and_pytest_nested_class_patterns(self):
        # Cython pyclass_scope_T671 pattern: A = A resolves to enclosing A.
        ns = {"A": 1234}
        exec(
            "def simple_inner(a):\n"
            "    A = a\n"
            "    class X:\n"
            "        A = A\n"
            "    return X\n"
            "res = simple_inner(4321).A\n",
            ns,
        )
        self.assertEqual(ns["res"], 4321)

        # pytest pytester pattern: enclosing binding exists without global.
        def run_except_pattern(raise_it):
            try:
                if raise_it:
                    raise SystemExit(7)
            except SystemExit as e:
                ret = e.args[0]
            class Reprec:
                ret = ret
            return Reprec

        self.assertEqual(run_except_pattern(True).ret, 7)
        with self.assertRaises(NameError):
            run_except_pattern(False)

    def test_class_del_locals_dict_in_function_and_module(self):
        ns = {"x": 0}
        exec(
            "def f(var):\n"
            "    x = 10\n"
            "    class A:\n"
            "        x = 20\n"
            "        if var in locals():\n"
            "            del locals()[var]\n"
            "        a = x\n"
            "    return A\n"
            "A1 = f('x')\n"
            "A2 = f('y')\n"
            "class M:\n"
            "    x = 20\n"
            "    del locals()['x']\n"
            "    a = x\n",
            ns,
        )
        self.assertEqual((ns["A1"].a, ns["A2"].a), (10, 20))
        self.assertEqual(ns["M"].a, 0)

    def test_class_builtin_fallback_and_enclosing_override(self):
        def f(bind):
            if bind:
                len = lambda seq: "enclosing"

            class A:
                n = len([1, 2, 3])
                len = 42

            return A

        self.assertEqual(f(False).n, 3)
        self.assertEqual(f(False).len, 42)
        self.assertEqual(f(True).n, "enclosing")
        self.assertEqual(len([1, 2]), 2)

    def test_unbound_freevar_in_nested_class_falls_back_to_global(self):
        def f(bind):
            if bind:
                pep840_global = "enclosing"

            class A:
                a = pep840_global

            return A

        self.assertEqual(f(True).a, "enclosing")
        self.assertEqual(f(False).a, "global_val")

    def test_unbound_freevar_in_nested_class_falls_back_to_builtin(self):
        def f(bind):
            if bind:
                len = lambda seq: 99

            class A:
                n = len([1, 2])

            return A

        self.assertEqual(f(False).n, 2)
        self.assertEqual(f(True).n, 99)

    def test_unbound_class_names_missing_everywhere_raise_nameerror(self):
        def f_freevar():
            if False:
                missing_name = 1

            class A:
                a = missing_name

            return A

        def f_local():
            missing_name = 1
            del missing_name

            class A:
                missing_name = 2
                del missing_name
                a = missing_name

            return A

        with self.assertRaises(NameError):
            f_freevar()
        with self.assertRaises(NameError):
            f_local()

    def test_deleted_enclosing_var_in_nested_class(self):
        def f():
            pep840_global = "enclosing"
            del pep840_global

            class A:
                a = pep840_global

            return A

        self.assertEqual(f().a, "global_val")

    def test_global_and_nonlocal_in_class_body(self):
        ns = {"g": "mod_g"}
        exec(
            "def outer():\n"
            "    g = 'outer_g'\n"
            "    class A:\n"
            "        global g\n"
            "        before = g\n"
            "        g = 'new_mod_g'\n"
            "        after = g\n"
            "        y: g\n"
            "    return A, g\n"
            "cls, outer_g = outer()\n",
            ns,
        )
        self.assertEqual(ns["cls"].before, "mod_g")
        self.assertEqual(ns["cls"].after, "new_mod_g")
        self.assertEqual(ns["cls"].__annotations__["y"], "new_mod_g")
        self.assertEqual(ns["outer_g"], "outer_g")
        self.assertEqual(ns["g"], "new_mod_g")
        self.assertFalse(hasattr(ns["cls"], "g"))

        def outer_nl():
            pep840_global = "outer"

            def inner(bind):
                if bind:
                    pep840_global = "inner"

                class A:
                    nonlocal pep840_global
                    before = pep840_global
                    pep840_global = "from_class"
                    after = pep840_global
                    del pep840_global
                    after_del = pep840_global

                return A

            return inner

        fn = outer_nl()
        a_true = fn(True)
        self.assertEqual((a_true.before, a_true.after, a_true.after_del),
                         ("inner", "from_class", "outer"))
        a_false = fn(False)
        self.assertEqual((a_false.before, a_false.after, a_false.after_del),
                         ("outer", "from_class", "outer"))

        # When outer also deleted/unbound it, nonlocal fallback reaches global.
        def inner_only(bind):
            if bind:
                pep840_global = "only_inner"

            class A:
                nonlocal pep840_global
                a = pep840_global

            return A

        self.assertEqual(inner_only(False).a, "global_val")

    def test_multilevel_enclosing_to_class_freevar(self):
        def outer(bind_o):
            if bind_o:
                pep840_global = "outer"

            def mid():
                def inner(bind_i):
                    if bind_i:
                        pep840_global = "inner"

                    class A:
                        a = pep840_global

                    return A

                return inner

            return mid()

        self.assertEqual(outer(True)(True).a, "inner")
        self.assertEqual(outer(True)(False).a, "outer")
        self.assertEqual(outer(False)(True).a, "inner")
        self.assertEqual(outer(False)(False).a, "global_val")

    def test_multilevel_enclosing_to_class_local_and_outer_mutation(self):
        def outer():
            pep840_global = "outer_v1"

            def inner(bind_i):
                if bind_i:
                    pep840_global = "inner"

                class A:
                    before = pep840_global
                    pep840_global = "class"
                    after = pep840_global
                    del pep840_global
                    after_del = pep840_global

                return A

            a1 = inner(False)
            pep840_global = "outer_v2"
            a2 = inner(False)
            a3 = inner(True)
            return a1, a2, a3

        a1, a2, a3 = outer()
        self.assertEqual((a1.before, a1.after, a1.after_del), ("outer_v1", "class", "outer_v1"))
        self.assertEqual((a2.before, a2.after, a2.after_del), ("outer_v2", "class", "outer_v2"))
        self.assertEqual((a3.before, a3.after, a3.after_del), ("inner", "class", "inner"))

    def test_four_level_enclosing_to_class_builtin(self):
        def l1(b1):
            if b1:
                len = lambda seq: "l1"

            def l2():
                def l3(b3):
                    if b3:
                        len = lambda seq: "l3"

                    def l4(b4):
                        if b4:
                            len = lambda seq: "l4"

                        class A:
                            len = "class"
                            del len
                            res = len([1, 2, 3, 4])

                        return A.res

                    return l4

                return l3

            return l2()

        self.assertEqual(l1(True)(True)(True), "l4")
        self.assertEqual(l1(True)(True)(False), "l3")
        self.assertEqual(l1(True)(False)(False), "l1")
        self.assertEqual(l1(False)(False)(False), 4)

    def test_nested_classes_inside_enclosing_functions(self):
        def outer():
            pep840_global = "outer"

            class Outer:
                pep840_global = "Outer_cls"

                class Inner:
                    pep840_global = "Inner_cls"
                    del pep840_global
                    a = pep840_global

                b = pep840_global

            return Outer

        cls = outer()
        self.assertEqual(cls.b, "Outer_cls")
        self.assertEqual(cls.Inner.a, "outer")

    def test_class_inside_type_parameters_block(self):
        def outer():
            T = "outer_T"

            class C[T]:
                T = "class_T"
                del T
                a = T

            return C, C.__type_params__[0]

        cls, tv = outer()
        self.assertIs(cls.a, tv)

    def test_pep649_annotations_and_type_params_with_class_shadow_and_del(self):
        def outer(bind_o):
            if bind_o:
                pep840_global = "outer"

            def inner(bind_i):
                if bind_i:
                    pep840_global = "inner"

                class A:
                    y: pep840_global
                    type Alias = pep840_global

                    class Inner[U: pep840_global]:
                        pass

                    def meth(self, arg: pep840_global):
                        pass

                return A

            return inner

        a_inner = outer(True)(True)
        self.assertEqual(a_inner.__annotations__["y"], "inner")
        self.assertEqual(a_inner.Alias.__value__, "inner")
        self.assertEqual(a_inner.Inner.__type_params__[0].__bound__, "inner")
        self.assertEqual(a_inner.meth.__annotations__["arg"], "inner")

        a_outer = outer(True)(False)
        self.assertEqual(a_outer.__annotations__["y"], "outer")
        self.assertEqual(a_outer.Alias.__value__, "outer")
        self.assertEqual(a_outer.Inner.__type_params__[0].__bound__, "outer")
        self.assertEqual(a_outer.meth.__annotations__["arg"], "outer")

        a_global = outer(False)(False)
        self.assertEqual(a_global.__annotations__["y"], "global_val")
        self.assertEqual(a_global.Alias.__value__, "global_val")
        self.assertEqual(a_global.Inner.__type_params__[0].__bound__, "global_val")
        self.assertEqual(a_global.meth.__annotations__["arg"], "global_val")

        # When class both binds and deletes the annotated name, PEP 649
        # __annotate__ and PEP 695 scopes check class dict -> enclosing -> global.
        def shadowed_del(bind):
            if bind:
                pep840_global = "enclosing"

            class B:
                y: pep840_global
                type Alias = pep840_global

                class Inner[U: pep840_global]:
                    pass

                def meth(self, arg: pep840_global):
                    pass

                pep840_global = "class"
                del pep840_global

            return B

        b_enc = shadowed_del(True)
        self.assertEqual(b_enc.__annotations__["y"], "enclosing")
        self.assertEqual(b_enc.Alias.__value__, "enclosing")
        self.assertEqual(b_enc.Inner.__type_params__[0].__bound__, "enclosing")
        self.assertEqual(b_enc.meth.__annotations__["arg"], "enclosing")

        b_glb = shadowed_del(False)
        self.assertEqual(b_glb.__annotations__["y"], "global_val")
        self.assertEqual(b_glb.Alias.__value__, "global_val")
        self.assertEqual(b_glb.Inner.__type_params__[0].__bound__, "global_val")
        self.assertEqual(b_glb.meth.__annotations__["arg"], "global_val")

        # Class binds and keeps the name: class dict wins over enclosing.
        def shadowed_kept():
            pep840_global = "enclosing"

            class C:
                y: pep840_global
                type Alias = pep840_global

                class Inner[U: pep840_global]:
                    pass

                def meth(self, arg: pep840_global):
                    pass

                pep840_global = "class"

            return C

        c_cls = shadowed_kept()
        self.assertEqual(c_cls.__annotations__["y"], "class")
        self.assertEqual(c_cls.Alias.__value__, "class")
        self.assertEqual(c_cls.Inner.__type_params__[0].__bound__, "class")
        self.assertEqual(c_cls.meth.__annotations__["arg"], "class")

    def test_pep709_comprehensions_and_genexprs_in_class_body(self):
        # Outermost iterable runs in the class namespace (Approach 3 fallback);
        # comprehension/genexpr bodies skip the class namespace.
        def outer_unbound():
            if False:
                seq = ["never"]

            class A:
                body_list = [seq for _ in (1,)]

            return A

        with self.assertRaises(NameError):
            outer_unbound()

        ns2 = {"seq": ["glb_a"]}
        exec(
            "def outer(bind):\n"
            "    if bind:\n"
            "        seq = ['enc_a', 'enc_b']\n"
            "    class A:\n"
            "        outermost_list = [ch for ch in seq]\n"
            "        outermost_set = {ch for ch in seq}\n"
            "        outermost_dict = {ch: 1 for ch in seq}\n"
            "        outermost_gen = list(ch for ch in seq)\n"
            "        seq = ['cls_only']\n"
            "        body_list = [seq for _ in (1,)]\n"
            "        body_set = {tuple(seq) for _ in (1,)}\n"
            "        body_dict = {tuple(seq): True for _ in (1,)}\n"
            "        body_gen = list(seq for _ in (1,))\n"
            "        del seq\n"
            "        after_del = [ch for ch in seq]\n"
            "    return A\n"
            "a_true = outer(True)\n",
            ns2,
        )
        a_true = ns2["a_true"]
        self.assertEqual(a_true.outermost_list, ["enc_a", "enc_b"])
        self.assertEqual(a_true.outermost_set, {"enc_a", "enc_b"})
        self.assertEqual(a_true.outermost_dict, {"enc_a": 1, "enc_b": 1})
        self.assertEqual(a_true.outermost_gen, ["enc_a", "enc_b"])
        self.assertEqual(a_true.body_list, [["enc_a", "enc_b"]])
        self.assertEqual(a_true.body_set, {("enc_a", "enc_b")})
        self.assertEqual(a_true.body_dict, {("enc_a", "enc_b"): True})
        self.assertEqual(a_true.body_gen, [["enc_a", "enc_b"]])
        self.assertEqual(a_true.after_del, ["enc_a", "enc_b"])

        # Without body references, outermost iterable falls back to enclosing then global.
        ns3 = {"seq": ["glb_a"]}
        exec(
            "def outer_iter_only(bind):\n"
            "    if bind:\n"
            "        seq = ['enc_a']\n"
            "    class A:\n"
            "        out_list = [ch for ch in seq]\n"
            "        out_gen = list(ch for ch in seq)\n"
            "        seq = ['cls']\n"
            "    return A\n"
            "r_true = outer_iter_only(True)\n"
            "r_false = outer_iter_only(False)\n",
            ns3,
        )
        self.assertEqual(ns3["r_true"].out_list, ["enc_a"])
        self.assertEqual(ns3["r_true"].out_gen, ["enc_a"])
        self.assertEqual(ns3["r_false"].out_list, ["glb_a"])
        self.assertEqual(ns3["r_false"].out_gen, ["glb_a"])

        # Comprehension / genexpr body reading a class-bound name skips class dict.
        ns4 = {"tag": "mod_tag"}
        exec(
            "def make():\n"
            "    tag = 'enc_tag'\n"
            "    class Arbiter:\n"
            "        items = [tag + '_1' for _ in (1,)]\n"
            "        pairs = dict((k, tag) for k in ['a'])\n"
            "        def tag(self): return 'cls_tag'\n"
            "    return Arbiter\n"
            "cls = make()\n",
            ns4,
        )
        self.assertEqual(ns4["cls"].items, ["enc_tag_1"])
        self.assertEqual(ns4["cls"].pairs, {"a": "enc_tag"})

    def test_dynamic_class_namespaces_enum_locals_exec_and_prepare(self):
        class PrepareDict(collections.UserDict):
            pass

        class Meta(type):
            @classmethod
            def __prepare__(mcls, name, bases):
                return PrepareDict()

            def __new__(mcls, name, bases, ns):
                return super().__new__(mcls, name, bases, dict(ns))

        def run(bind):
            if bind:
                pep840_global = "enclosing"

            class A(metaclass=Meta):
                a = pep840_global

            class B(metaclass=Meta):
                pep840_global = "class"
                del pep840_global
                a = pep840_global

            class C:
                locals().update({"pep840_global": "from_locals"})
                a = pep840_global
                pep840_global = "after"

            class D:
                exec("pep840_global = 'from_exec'")
                a = pep840_global

            class E(enum.Enum):
                ITEM = pep840_global

            return A.a, B.a, C.a, D.a, E.ITEM.value

        self.assertEqual(run(False), ("global_val", "global_val", "from_locals", "from_exec", "global_val"))
        self.assertEqual(run(True), ("enclosing", "enclosing", "from_locals", "from_exec", "enclosing"))

        class BoomDict(dict):
            def __getitem__(self, key):
                if key == "pep840_global":
                    raise RuntimeError("boom")
                return super().__getitem__(key)

        class BoomMeta(type):
            @classmethod
            def __prepare__(mcls, name, bases):
                return BoomDict()

        def run_boom():
            if False:
                pep840_global = "never"

            class A(metaclass=BoomMeta):
                a = pep840_global

            return A

        with self.assertRaisesRegex(RuntimeError, "boom"):
            run_boom()

    def test_custom_globals_and_builtins_mapping(self):
        class CustomBuiltins(collections.UserDict):
            pass

        class CustomGlobals(dict):
            pass

        ns = CustomGlobals({
            "__name__": "custom_mod",
            "g": "from_custom_globals",
            "__builtins__": CustomBuiltins({
                "b": "from_custom_builtins",
                "__build_class__": __build_class__,
            }),
        })
        exec(
            "def f():\n"
            "    if False:\n"
            "        g = 'never'\n"
            "        b = 'never'\n"
            "    class A:\n"
            "        a = g\n"
            "        c = b\n"
            "    class B:\n"
            "        g = 'cls'\n"
            "        b = 'cls'\n"
            "        del g, b\n"
            "        a = g\n"
            "        c = b\n"
            "    return (A.a, A.c), (B.a, B.c)\n"
            "out = f()\n",
            ns,
        )
        self.assertEqual(
            ns["out"],
            (("from_custom_globals", "from_custom_builtins"),
             ("from_custom_globals", "from_custom_builtins")),
        )

    def test_locals_and_frame_hide_fallback_freevar(self):
        def outer():
            x = 10

            def inner(flag):
                if flag:
                    x = 20
                frame = sys._getframe()
                before_dict = dict(locals())
                has_before = "x" in locals()

                class A:
                    a = x

                after_dict = dict(locals())
                has_after = "x" in locals()
                return before_dict, has_before, A.a, after_dict, has_after, frame.f_locals

            def mid():
                mid_before = dict(locals())
                has_mid_before = "x" in locals()

                class B:
                    x = 30
                    del x
                    a = x

                mid_after = dict(locals())
                has_mid_after = "x" in locals()
                return mid_before, has_mid_before, B.a, mid_after, has_mid_after

            return inner(False), inner(True), mid()

        r_false, r_true, r_mid = outer()
        self.assertNotIn("x", r_false[0])
        self.assertFalse(r_false[1])
        self.assertEqual(r_false[2], 10)
        self.assertNotIn("x", r_false[3])
        self.assertFalse(r_false[4])
        self.assertNotIn("x", r_false[5])

        self.assertEqual(r_true[0]["x"], 20)
        self.assertTrue(r_true[1])
        self.assertEqual(r_true[2], 20)
        self.assertEqual(r_true[3]["x"], 20)
        self.assertTrue(r_true[4])
        self.assertEqual(r_true[5]["x"], 20)

        self.assertNotIn("x", r_mid[0])
        self.assertFalse(r_mid[1])
        self.assertEqual(r_mid[2], 10)
        self.assertNotIn("x", r_mid[3])
        self.assertFalse(r_mid[4])

    def test_symtable_flags_for_class_and_enclosing(self):
        src = (
            "def outer():\n"
            "    x = 1\n"
            "    def mid():\n"
            "        def inner(flag):\n"
            "            if flag:\n"
            "                x = 2\n"
            "            class A:\n"
            "                x = 3\n"
            "                del x\n"
            "                a = x\n"
            "            return A\n"
            "        return inner\n"
            "    return mid\n"
        )
        st = symtable.symtable(src, "<test>", "exec")
        outer_st = next(c for c in st.get_children() if c.get_name() == "outer")
        mid_st = next(c for c in outer_st.get_children() if c.get_name() == "mid")
        inner_st = next(c for c in mid_st.get_children() if c.get_name() == "inner")
        cls_st = next(c for c in inner_st.get_children() if c.get_name() == "A")
        self.assertTrue(outer_st.lookup("x").is_cell())
        self.assertFalse(mid_st.lookup("x").is_free())
        self.assertEqual(mid_st.get_frees(), ())
        self.assertTrue(inner_st.lookup("x").is_cell())
        self.assertFalse(inner_st.lookup("x").is_free())
        self.assertTrue(cls_st.lookup("x").is_local())
        self.assertFalse(cls_st.lookup("x").is_free())
        self.assertFalse(cls_st.lookup("x").is_free_class())

        # Write-only and bare-annotation shadowed class locals allocate zero cells.
        src_no_cell = (
            "def outer():\n"
            "    x = 1\n"
            "    class A:\n"
            "        x: int = 2\n"
            "    return A\n"
        )
        st2 = symtable.symtable(src_no_cell, "<test>", "exec")
        outer2 = next(c for c in st2.get_children() if c.get_name() == "outer")
        self.assertFalse(outer2.lookup("x").is_cell())
        self.assertEqual(outer2.get_cells(), ())

    def test_class_with_super_classdict_and_fallback(self):
        class Base:
            def m(self):
                return "base"

        def outer():
            pep840_global = "enclosing"

            class Child(Base):
                __classdict__ = 123
                y: pep840_global
                pep840_global = "class"
                del pep840_global
                a = pep840_global

                def m(self):
                    return super().m() + "_child"

            return Child

        cls = outer()
        self.assertEqual(cls.a, "enclosing")
        self.assertEqual(cls.__annotations__["y"], "enclosing")
        self.assertEqual(cls.__classdict__, 123)
        self.assertEqual(cls().m(), "base_child")

    def test_regular_functions_preserve_unbound_local_error(self):
        def f_local():
            y = pep840_global
            pep840_global = "local"
            return y, pep840_global

        with self.assertRaises(UnboundLocalError):
            f_local()

        def f_aug():
            pep840_global += "_x"
            return pep840_global

        with self.assertRaises(UnboundLocalError):
            f_aug()

        def outer():
            pep840_global = "enclosing"

            def inner_local():
                y = pep840_global
                pep840_global = "local"
                return y

            def inner_del():
                pep840_global = "local"
                del pep840_global
                return pep840_global

            return inner_local, inner_del

        fn_local, fn_del = outer()
        with self.assertRaises(UnboundLocalError):
            fn_local()
        with self.assertRaises(UnboundLocalError):
            fn_del()

    def test_regular_nested_functions_methods_and_comps_preserve_nameerror(self):
        def top():
            pep840_global = "top"

            def outer(bind):
                if bind:
                    pep840_global = "outer"

                def regular_nested():
                    return pep840_global

                class A:
                    a = pep840_global

                    def method(self):
                        return pep840_global

                return regular_nested, A

            return outer(False)

        regular_nested, cls = top()
        self.assertEqual(cls.a, "top")
        with self.assertRaises(NameError):
            regular_nested()
        with self.assertRaises(NameError):
            cls().method()

        def comp_in_class():
            pep840_global = "top"

            def outer():
                if False:
                    pep840_global = "outer"

                class A:
                    ys = [pep840_global for _ in (1,)]

                return A

            return outer()

        with self.assertRaises(NameError):
            comp_in_class()

    def test_outer_class_global_with_nested_class_fallback(self):
        def outer():
            pep840_global = "outer"

            class OuterC:
                global pep840_global
                outer_g = pep840_global

                class InnerC:
                    y = pep840_global
                    a: pep840_global
                    pep840_global = "innerC"

                class InnerCond:
                    a: pep840_global
                    if False:
                        pep840_global = "innerCond"

            return OuterC

        cls = outer()
        self.assertEqual(cls.outer_g, "global_val")
        self.assertEqual(cls.InnerC.y, "outer")
        self.assertEqual(cls.InnerC.pep840_global, "innerC")
        self.assertEqual(cls.InnerC.__annotations__["a"], "innerC")
        self.assertEqual(cls.InnerCond.__annotations__["a"], "outer")


if __name__ == "__main__":
    unittest.main()
