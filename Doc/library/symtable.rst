:mod:`!symtable` --- Access to the compiler's symbol tables
===========================================================

.. module:: symtable
   :synopsis: Interface to the compiler's internal symbol tables.

**Source code:** :source:`Lib/symtable.py`

--------------

The :mod:`!symtable` module performs static scope analysis on Python source
code without executing it.  Given source code or an AST, it builds the tree
of lexical scopes and records how every identifier in each scope is bound and
used.

While :mod:`ast` exposes syntactic structure, :mod:`!symtable` applies
Python's name-resolution rules—including ``global``, ``nonlocal``, closures,
class bodies, comprehensions, and :ref:`annotation scopes <annotation-scopes>`.
Use :mod:`!symtable` when building linters, dependency analyzers, or
refactoring tools that need to know whether a name is a local, parameter,
closure variable, import, or global.


Generating Symbol Tables
------------------------

.. function:: symtable(code, filename, compile_type, *, module=None)

   Return the top-level :class:`SymbolTable` for the Python source *code*.
   *code* can be a string, a bytes object, or an AST object,
   as for the built-in :func:`compile`.
   *filename* is the name of the file containing the code, used in error
   messages and table representations.  *compile_type* matches the *mode*
   argument to :func:`compile`: ``'exec'`` for modules, ``'eval'`` for
   expressions, or ``'single'`` for interactive statements.
   The optional argument *module* specifies the module name, needed to
   unambiguously :ref:`filter <warning-filter>` syntax warnings by module name.

   .. versionadded:: 3.15
      Added the *module* parameter.

   .. versionchanged:: 3.16
      *code* can now be an AST object.


How :mod:`!symtable` Models Scopes
----------------------------------

Calling :func:`symtable` returns a tree of :class:`SymbolTable` objects—one
for the top-level module and one for each nested scope inside it (functions,
classes, generator expressions, inlined comprehensions, type parameter lists,
and annotation blocks).  Call :meth:`SymbolTable.get_children` to traverse the
whole tree, or :meth:`Symbol.get_namespace` to jump from a function or class
name directly to its table.

Each :class:`SymbolTable` holds one :class:`Symbol` per identifier that appears
as a name binding or name reference in that scope.  Attribute lookups such as
``obj.attr`` record only ``obj``, because ``attr`` is looked up on the object
at runtime rather than resolved in lexical scope.

A :class:`Symbol` exposes boolean predicates answering two questions:

* **Where does the name live?**

  * :meth:`~Symbol.is_local`: bound in this scope.  At module scope, bound
    names return ``True`` for **both** :meth:`~Symbol.is_local` and
    :meth:`~Symbol.is_global`, because module variables are simultaneously
    local to the module and global.
  * :meth:`~Symbol.is_global`: resolved in the module or :mod:`builtins`
    namespace.  Inside a function or class, check
    ``sym.is_global() and not sym.is_local()`` to find names coming from
    outside the scope (whether declared with ``global`` or referenced
    implicitly).
  * :meth:`~Symbol.is_free`: captured from an enclosing function or annotation
    scope (a :term:`closure variable`).  Unbound globals return ``False`` for
    :meth:`~Symbol.is_free` and ``True`` for :meth:`~Symbol.is_global`.
  * :meth:`~Symbol.is_cell`: a local variable in this scope that at least one
    nested scope captures (either read-only or modified with ``nonlocal``).

* **How is the name bound or used?**

  * :meth:`~Symbol.is_parameter` and :meth:`~Symbol.is_type_parameter` identify
    function parameters and :pep:`695` type parameters.
  * :meth:`~Symbol.is_imported`, :meth:`~Symbol.is_declared_global`, and
    :meth:`~Symbol.is_nonlocal` identify explicit ``import``, ``global``, and
    ``nonlocal`` bindings.
  * :meth:`~Symbol.is_assigned` is ``True`` for assignments, ``def`` and
    ``class`` statements, ``del`` targets, and annotated locals (even without a
    value), but ``False`` for parameters and imports.
  * :meth:`~Symbol.is_annotated` marks names with a type annotation in the
    block.
  * :meth:`~Symbol.is_referenced` is ``True`` when the name's value is read in
    the block.


Worked Examples
---------------

Walking the scope tree
^^^^^^^^^^^^^^^^^^^^^^

To inspect every scope in a module, recurse over
:meth:`SymbolTable.get_children`.  Filtering out
:attr:`SymbolTableType.ANNOTATION` tables and dot-prefixed internal names
keeps the output focused on user-written scopes and variables:

.. code-block:: python

   import symtable

   source = """
   class Greeter:
       def greet(self, name):
           items = [ch.upper() for ch in name]
           return "".join(items)
   """

   def walk_scopes(table, depth=0):
       if table.get_type() == symtable.SymbolTableType.ANNOTATION:
           return
       indent = "  " * depth
       names = sorted(
           n for n in table.get_identifiers() if not n.startswith(".")
       )
       print(
           f"{indent}{table.get_type().value} {table.get_name()!r} "
           f"(line {table.get_lineno()}): {names}"
       )
       for child in table.get_children():
           walk_scopes(child, depth + 1)

   top = symtable.symtable(source, "example.py", "exec")
   walk_scopes(top)

Output::

   module 'top' (line 0): ['Greeter']
     class 'Greeter' (line 2): ['greet']
       function 'greet' (line 3): ['items', 'name', 'self']
         inlined comprehension '<listcomp>' (line 4): ['ch']

Classifying variables and finding undefined globals
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A common first static-analysis task is classifying every symbol in a function
and flagging implicit globals that are neither defined at module level nor
built-ins:

.. code-block:: python

   import builtins
   import symtable

   source = """
   import math

   TAX_RATE = 0.08
   call_count = 0

   def make_pricer(discount):
       total = 0.0
       def price(amount):
           global call_count
           nonlocal total
           call_count += 1
           net = amount * (1 - discount)
           total += net
           return round(net * (1 + TAX_RATE) + missing_fee, 2)
       return price
   """

   def classify_symbol(sym, *, in_module=False):
       if sym.is_parameter():
           return "parameter"
       if sym.is_imported():
           return "import"
       if sym.is_nonlocal():
           return "nonlocal"
       if sym.is_free():
           return "closure (free)"
       if sym.is_declared_global():
           return "declared global"
       if sym.is_global():
           if in_module and sym.is_local():
               return "module binding"
           return "implicit global"
       if sym.is_local():
           return "local"
       return "other"

   top = symtable.symtable(source, "pricing.py", "exec")
   price_fn = (
       top.lookup("make_pricer")
       .get_namespace()
       .lookup("price")
       .get_namespace()
   )
   for name in sorted(price_fn.get_identifiers()):
       print(f"{name:12s} -> {classify_symbol(price_fn.lookup(name))}")

   known_globals = {
       s.get_name() for s in top.get_symbols() if s.is_local()
   } | set(dir(builtins))

   def find_undefined(table):
       undefined = []
       if table.get_type() != symtable.SymbolTableType.ANNOTATION:
           for sym in table.get_symbols():
               name = sym.get_name()
               if name.startswith("."):
                   continue
               if (
                   sym.is_global()
                   and not sym.is_local()
                   and name not in known_globals
               ):
                   undefined.append((table.get_name(), name))
       for child in table.get_children():
           undefined.extend(find_undefined(child))
       return undefined

   print("undefined:", find_undefined(top))

Output::

   TAX_RATE     -> implicit global
   amount       -> parameter
   call_count   -> declared global
   discount     -> closure (free)
   missing_fee  -> implicit global
   net          -> local
   round        -> implicit global
   total        -> nonlocal
   undefined: [('price', 'missing_fee')]

Note that dynamic constructs such as ``from module import *``, ``exec()``, and
``globals()`` can introduce names at runtime that :mod:`!symtable` cannot
determine statically.

Tracing closures across nested scopes
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

For :class:`Function` scopes, :meth:`Function.get_cells` lists local names
captured by inner scopes and :meth:`Function.get_frees` lists names captured
from enclosing scopes:

.. code-block:: python

   import symtable

   source = """
   def make_multiplier(factor):
       offset = 1
       def multiply(value):
           return value * factor + offset
       return multiply
   """

   top = symtable.symtable(source, "closures.py", "exec")
   outer = top.lookup("make_multiplier").get_namespace()
   inner = outer.lookup("multiply").get_namespace()

   print("outer cells:", outer.get_cells())
   print("inner frees:", inner.get_frees())
   print("outer is_nested():", outer.is_nested())
   print("inner is_nested():", inner.is_nested())

Output::

   outer cells: ('factor', 'offset')
   inner frees: ('factor', 'offset')
   outer is_nested(): False
   inner is_nested(): True


.. _symtable-gotchas:

Common Scope Gotchas
--------------------

**Class bodies do not enclose methods**
   Names defined in a ``class`` body are attributes of the class, not local
   variables visible to methods, comprehensions, or nested classes.  A method
   that references ``timeout`` without ``self.`` looks up a global, even if
   ``timeout`` is defined in the enclosing class:

   .. code-block:: python

      import symtable

      source = """
      class Config:
          timeout = 30
          class Nested:
              pass
          def get_timeout(self):
              return timeout
      """

      top = symtable.symtable(source, "cfg.py", "exec")
      cfg = top.lookup("Config").get_namespace()
      nested_cls = cfg.lookup("Nested").get_namespace()
      method = cfg.lookup("get_timeout").get_namespace()

      print("Nested is_nested():", nested_cls.is_nested())
      print("get_timeout is_nested():", method.is_nested())
      sym = method.lookup("timeout")
      print("timeout global/free:", sym.is_global(), sym.is_free())

   Output::

      Nested is_nested(): False
      get_timeout is_nested(): False
      timeout global/free: True False

   Notice that :meth:`SymbolTable.is_nested` returns ``False`` for both
   ``Nested`` and ``get_timeout``, because a class body does not create
   capturable local variables.  (Only :ref:`annotation scopes
   <annotation-scopes>` inside a class can see class-body names.)

**Private name mangling**
   Within a ``class`` block, identifiers starting with two underscores and not
   ending with two underscores are stored in their mangled ``_ClassName__name``
   form (see :ref:`private-name-mangling`):

   .. code-block:: python

      import symtable

      source = """
      class Account:
          __version = 1
          def get_secret(self):
              __helper = 2
              return __helper + self.__version
      """

      top = symtable.symtable(source, "account.py", "exec")
      cls = top.lookup("Account").get_namespace()
      fn = cls.lookup("get_secret").get_namespace()
      print("Account:", sorted(cls.get_identifiers()))
      print("get_secret:", sorted(fn.get_identifiers()))

   Output::

      Account: ['_Account__version', 'get_secret']
      get_secret: ['_Account__helper', 'self']

**Comprehensions vs. generator expressions**
   Since :pep:`709`, list, set, and dictionary comprehensions execute inline in
   their enclosing scope and appear as
   :attr:`SymbolTableType.INLINED_COMPREHENSION` child tables rather than
   separate functions.  Their iteration variables return ``True`` from
   :meth:`Symbol.is_comp_iter` (and :meth:`Symbol.is_comp_cell` if captured by
   a nested lambda or function).  Generator expressions remain separate
   :attr:`SymbolTableType.FUNCTION` scopes named ``'<genexpr>'``.

**Type parameters and deferred annotations**
   Generic functions, generic classes, and :keyword:`type` statements
   (:pep:`695`) introduce :attr:`SymbolTableType.TYPE_PARAMETERS`,
   :attr:`SymbolTableType.TYPE_ALIAS`, and
   :attr:`SymbolTableType.TYPE_VARIABLE` tables.  Under :pep:`649`,
   annotations generate :attr:`SymbolTableType.ANNOTATION` child tables named
   ``'__annotate__'`` unless ``from __future__ import annotations`` is active:

   .. code-block:: python

      import symtable

      src = "def greet(name: str) -> str:\n    return name\n"
      children = symtable.symtable(src, "a.py", "exec").get_children()
      print([(c.get_type().value, c.get_name()) for c in children])

      fut = "from __future__ import annotations\n" + src
      fut_children = symtable.symtable(fut, "b.py", "exec").get_children()
      print([(c.get_type().value, c.get_name()) for c in fut_children])

   Output::

      [('annotation', '__annotate__'), ('function', 'greet')]
      [('function', 'greet')]

**Compiler-synthesized names**
   Some scopes include internal helper names created by the compiler—most
   commonly dot-prefixed names such as ``'.0'`` (the iterator parameter of a
   generator expression), ``'.format'`` (the format parameter of an
   ``'__annotate__'`` scope), ``'.type_params'``, ``'.generic_base'``, or
   ``'.defaults'``, as well as ``'__classdict__'``.  Tools analyzing user code
   usually ignore names where ``name.startswith(".")``.


Examining Symbol Tables
-----------------------

.. class:: SymbolTableType

   An enumeration indicating the type of a :class:`SymbolTable` object.

   .. attribute:: MODULE
      :value: "module"

      Used for the symbol table of a module.

   .. attribute:: FUNCTION
      :value: "function"

      Used for the symbol table of a function or generator expression.

   .. attribute:: CLASS
      :value: "class"

      Used for the symbol table of a class.

   .. attribute:: INLINED_COMPREHENSION
      :value: "inlined comprehension"

      Used for the symbol table of a list, set, or dict comprehension that
      is inlined into the enclosing code unit (see :pep:`709`).  A symbol
      table of this type represents a sub-scope of the enclosing code unit's
      scope, and it does not correspond to a separate compilation unit.

      .. versionadded:: 3.16

   The following members refer to different flavors of
   :ref:`annotation scopes <annotation-scopes>`.

   .. attribute:: ANNOTATION
      :value: "annotation"

      Used for deferred :ref:`annotation scopes <annotation-scopes>` unless
      ``from __future__ import annotations`` is active.

   .. attribute:: TYPE_ALIAS
      :value: "type alias"

      Used for the symbol table of :keyword:`type` constructions.

   .. attribute:: TYPE_PARAMETERS
      :value: "type parameters"

      Used for the symbol table of :ref:`generic functions <generic-functions>`
      or :ref:`generic classes <generic-classes>`.

   .. attribute:: TYPE_VARIABLE
      :value: "type variable"

      Used for the symbol table of the bound, the constraint tuple, or the
      default value of a single type variable in the formal sense, i.e.,
      a :class:`~typing.TypeVar`, a :class:`~typing.TypeVarTuple`, or a
      :class:`~typing.ParamSpec` object (the latter two do not support a bound
      or a constraint tuple).

   .. versionadded:: 3.13

.. class:: SymbolTable

   A namespace table for a block.  The constructor is not public.

   .. method:: get_type()

      Return the type of the symbol table.  Possible values are members
      of the :class:`SymbolTableType` enumeration.

      .. versionchanged:: 3.12
         Added ``'annotation'``, ``'TypeVar bound'``, ``'type alias'``,
         and ``'type parameter'`` as possible return values.

      .. versionchanged:: 3.13
         Return values are members of the :class:`SymbolTableType` enumeration.

         The exact values of the returned string may change in the future,
         and thus, it is recommended to use :class:`SymbolTableType` members
         instead of hard-coded strings.

   .. method:: get_id()

      Return the table's numeric identifier.

   .. method:: get_name()

      Return the table's name.  This is the name of the class if the table is
      for a class, the name of the function if the table is for a function, or
      ``'top'`` if the table is for a module (:meth:`get_type` returns
      :attr:`SymbolTableType.MODULE`).
      For type parameter scopes (which are used for generic classes, functions,
      and type aliases), it is the name of the underlying class, function, or
      type alias.  For type alias scopes, it is the name of the type alias.
      For :class:`~typing.TypeVar` bound scopes, it is the name of the
      ``TypeVar``.  For :attr:`SymbolTableType.ANNOTATION` scopes, it is
      ``'__annotate__'``.  For :attr:`SymbolTableType.INLINED_COMPREHENSION`
      scopes, it is ``'<listcomp>'``, ``'<setcomp>'``, or ``'<dictcomp>'``.

   .. method:: get_lineno()

      Return the 1-based line number of the first line in the block this table
      represents, or ``0`` for a module table.

   .. method:: is_optimized()

      Return ``True`` if the locals in this table can be optimized (for
      example, in a function body).

   .. method:: is_nested()

      Return ``True`` if the block is enclosed in a scope that uses fast
      locals—such as a function, inlined comprehension, or
      :ref:`annotation scope <annotation-scopes>`—so that enclosing local
      variables can be captured by a closure.

      Returns ``False`` for a class or method nested directly inside a class
      body (because class bodies do not enclose nested blocks), and returns
      ``True`` for a generic class or function whose definition sits inside a
      :attr:`SymbolTableType.TYPE_PARAMETERS` scope.

   .. method:: has_children()

      Return ``True`` if the block has nested namespaces within it.  These can
      be obtained with :meth:`get_children`.

   .. method:: get_identifiers()

      Return a view object containing the names of symbols in the table.
      See the :ref:`documentation of view objects <dict-views>`.

   .. method:: lookup(name)

      Look up *name* in the table and return a :class:`Symbol` instance.
      Raise :exc:`KeyError` if *name* is not present in this table.

   .. method:: get_symbols()

      Return a list of :class:`Symbol` instances for names in the table.

   .. method:: get_children()

      Return a list of the nested :class:`SymbolTable` objects directly inside
      this table.


.. class:: Function

   A namespace for a function, method, or generator expression.  This class
   inherits from :class:`SymbolTable`.

   .. method:: get_parameters()

      Return a tuple containing names of parameters to this function.

   .. method:: get_locals()

      Return a tuple containing names of locals in this function (including
      parameters and cell variables).

   .. method:: get_globals()

      Return a tuple containing names of globals in this function (both
      explicitly declared and implicitly referenced).

   .. method:: get_nonlocals()

      Return a tuple containing names of explicitly declared nonlocals in this
      function.

   .. method:: get_frees()

      Return a tuple containing names of
      :term:`free (closure) variables <closure variable>` in this function.

   .. method:: get_cells()

      Return a tuple containing names of
      :term:`cell variables <closure variable>` in this table (locals captured
      by nested scopes).

      .. versionadded:: 3.15


.. class:: Class

   A namespace of a class.  This class inherits from :class:`SymbolTable`.


.. class:: Symbol

   An entry in a :class:`SymbolTable` corresponding to an identifier in the
   source.  The constructor is not public.

   .. method:: get_name()

      Return the symbol's name.

   .. method:: is_referenced()

      Return ``True`` if the symbol is read or otherwise used in its block.

   .. method:: is_imported()

      Return ``True`` if the symbol is created from an import statement.

   .. method:: is_parameter()

      Return ``True`` if the symbol is a parameter.

   .. method:: is_type_parameter()

      Return ``True`` if the symbol is a type parameter.

      .. versionadded:: 3.14

   .. method:: is_global()

      Return ``True`` if the symbol resolves in the module or :mod:`builtins`
      namespace.  This is ``True`` for module-level bindings, names declared
      with ``global``, and names referenced without a local or enclosing-scope
      binding.

   .. method:: is_nonlocal()

      Return ``True`` if the symbol is declared with ``nonlocal``.

   .. method:: is_declared_global()

      Return ``True`` if the symbol is declared global with a ``global``
      statement.

   .. method:: is_local()

      Return ``True`` if the symbol is local to its block.  At module scope,
      bound names are both local to the module and global, so both
      :meth:`is_local` and :meth:`is_global` return ``True``.

   .. method:: is_annotated()

      Return ``True`` if the symbol is annotated.

      .. versionadded:: 3.6

   .. method:: is_free()

      Return ``True`` if the symbol is a :term:`closure variable` captured from
      an enclosing function or annotation scope (whether read-only or rebound
      with ``nonlocal``).  Unbound global names return ``False``.

   .. method:: is_cell()

      Return ``True`` if the symbol is a local variable captured by at least
      one nested block.

      .. versionadded:: 3.15

   .. method:: is_free_class()

      Return ``True`` if a class-scoped symbol is bypassed by a method inside
      that class so that the method captures the enclosing function's variable
      instead.

      Consider the following example::

         def f():
             x = 1  # function-scoped
             class C:
                 x = 2  # class-scoped
                 def method(self):
                     return x

      In this example, the class-scoped symbol ``x`` is marked with
      ``is_free_class() == True``, allowing ``C.method`` to capture ``f``'s
      ``x`` (returning ``1`` at runtime rather than ``2``).

      .. versionadded:: 3.14

   .. method:: is_assigned()

      Return ``True`` if the symbol is assigned to in its block (including
      ``def``, ``class``, ``del``, and annotated locals).

   .. method:: is_comp_iter()

      Return ``True`` if the symbol is a comprehension iteration variable.

      .. versionadded:: 3.14

   .. method:: is_comp_cell()

      Return ``True`` if the symbol is a cell in an inlined comprehension.

      .. versionadded:: 3.14

   .. method:: is_namespace()

      Return ``True`` if name binding introduces a new namespace.

      If the name is used as the target of a function or class statement, this
      will be ``True``.

      For example::

         >>> import symtable
         >>> src = "def some_func(): pass"
         >>> table = symtable.symtable(src, "string", "exec")
         >>> table.lookup("some_func").is_namespace()
         True

      Note that a single name can be bound to multiple objects.  If the result
      is ``True``, the name may also be bound to other objects, like an int or
      list, that do not introduce a new namespace.

   .. method:: get_namespaces()

      Return a list of namespaces bound to this name.

   .. method:: get_namespace()

      Return the single namespace bound to this name.  If more than one or no
      namespace is bound to this name, a :exc:`ValueError` is raised.


.. _symtable-cli:

Command-Line Usage
------------------

.. versionadded:: 3.13

The :mod:`!symtable` module can be executed as a script from the command line.

.. code-block:: sh

   python -m symtable [infile...]

Symbol tables are generated for the specified Python source files and
dumped to stdout.
If no input file is specified, the content is read from stdin.
