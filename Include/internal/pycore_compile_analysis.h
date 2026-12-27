#ifndef Py_INTERNAL_COMPILE_ANALYSIS_H
#define Py_INTERNAL_COMPILE_ANALYSIS_H
#ifdef __cplusplus
extern "C" {
#endif

#ifndef Py_BUILD_CORE
#  error "this header requires Py_BUILD_CORE define"
#endif

#include <stdbool.h>
#include <stdint.h>

#include "pycore_ast.h"       // mod_ty, stmt_ty
#include "pycore_symtable.h"  // _PyFutureFeatures

/* Compiler-internal scope classification (distinct from public _symtable block types). */
typedef enum {
    _PY_SCOPE_MODULE = 0,
    _PY_SCOPE_CLASS,
    _PY_SCOPE_FUNCTION,          /* def, async def, lambda */
    _PY_SCOPE_COMPREHENSION,     /* genexp or out-of-line [/{ comp */
    _PY_SCOPE_INLINED_COMP,      /* PEP 709 inlined comp (no separate CodeUnit) */
    _PY_SCOPE_ANNOTATE,          /* PEP 649 __annotate__(format) */
    _PY_SCOPE_TYPE_PARAMS,       /* PEP 695 [T, ...] wrapper scope */
    _PY_SCOPE_TYPE_ALIAS,        /* PEP 695/749 type X = ... (lazy value(format)) */
    _PY_SCOPE_TYPE_VAR_EXPR,     /* PEP 695/749 T: bound or T = default(format) */
} _PyCompile_ScopeKind;

/* Orthogonal Trait 1: Execution flavor */
typedef enum {
    _PY_EXEC_SYNC = 0,
    _PY_EXEC_GENERATOR,
    _PY_EXEC_COROUTINE,
    _PY_EXEC_ASYNC_GENERATOR,
} _PyCompile_ExecFlavor;

/* Orthogonal Trait 2: Class lookup & mangling policy */
typedef enum {
    _PY_CLASS_LOOKUP_NONE = 0,           /* Normal lexical lookup */
    _PY_CLASS_LOOKUP_BODY,               /* Direct ClassBlock: LOAD_NAME / LOAD_FROM_DICT_OR_DEREF */
    _PY_CLASS_LOOKUP_VIA_CLASSDICT,      /* __annotate__ / TypeParams / TypeAlias / TypeVar in class */
} _PyCompile_ClassLookup;

/* Orthogonal Trait 3: Qualname policy */
typedef enum {
    _PY_QUALNAME_NONE = 0,           /* Module */
    _PY_QUALNAME_NESTED,             /* p.<locals>.name or top-level name */
    _PY_QUALNAME_TRANSPARENT_SKIP,   /* TypeParameters (skips self for children) */
    _PY_QUALNAME_FUNC_ANNOTATE,      /* f.__annotate__ */
    _PY_QUALNAME_CLASS_MEMBER,       /* C.name */
} _PyCompile_QualnamePolicy;

/* Slot key distinguishing multiple scopes attached to a single AST node. */
typedef enum {
    _PY_SLOT_PRIMARY = 0,
    _PY_SLOT_ANNOTATE = 1,
    _PY_SLOT_TYPE_PARAMS = 2,
    _PY_SLOT_TYPEVAR_BOUND = 3,
    _PY_SLOT_TYPEVAR_DEFAULT = 4,
} _PyCompile_ScopeSlot;

/* Pre-resolved name operation kind from Pass 1. */
typedef enum {
    _PY_NAMEOP_FAST = 0,
    _PY_NAMEOP_GLOBAL,
    _PY_NAMEOP_DEREF_CELL,
    _PY_NAMEOP_DEREF_FREE,
    _PY_NAMEOP_NAME,
    _PY_NAMEOP_CLASSDICT_OR_DEREF,
    _PY_NAMEOP_CLASSDICT_OR_GLOBAL,
} _PyCompile_NameOpKind;

/* Bit-packing for symbol_map values (stored in PyLong):
 * bits 0..3: _PyCompile_NameOpKind
 * bit  4:    is_global_implicit (for super() optimization & VIA_CLASSDICT)
 * bit  5:    is_explicit_global
 */
#define _PY_SYM_OP_MASK         0x0F
#define _PY_SYM_GLOBAL_IMPLICIT (1 << 4)
#define _PY_SYM_GLOBAL_EXPLICIT (1 << 5)
#define _PY_SYM_PACK(op, is_gi, is_ge) \
    (((long)(op) & _PY_SYM_OP_MASK) | ((is_gi) ? _PY_SYM_GLOBAL_IMPLICIT : 0) | ((is_ge) ? _PY_SYM_GLOBAL_EXPLICIT : 0))
#define _PY_SYM_UNPACK_OP(v)    ((_PyCompile_NameOpKind)((v) & _PY_SYM_OP_MASK))
#define _PY_SYM_IS_GLOBAL_IMPLICIT(v) (((v) & _PY_SYM_GLOBAL_IMPLICIT) != 0)
#define _PY_SYM_IS_GLOBAL_EXPLICIT(v) (((v) & _PY_SYM_GLOBAL_EXPLICIT) != 0)

typedef struct {
    PyObject *local_name;           /* Mangled name in enclosing unit's varnames */
    bool needs_cell_recreation;     /* Make fresh cell inside comprehension */
    bool enclosing_is_free;         /* Enclosing unit holds it as freevar vs cellvar */
} _PyCompile_CompSavedLocal;

typedef struct {
    _PyCompile_CompSavedLocal *saved_locals;
    Py_ssize_t n_saved_locals;
    PyObject *overrides;            /* Dict: mangled name -> packed _PY_SYM_* long */
} _PyCompile_InlinedCompPlan;

typedef struct {
    stmt_ty ann_stmt;               /* Simple AnnAssign node */
    PyObject *mangled_target;       /* Mangled target name */
    int32_t cond_index;             /* -1 if unconditional; >= 0 otherwise */
} _PyCompile_DeferredAnnot;

typedef struct {
    int32_t id;
    int32_t parent_id;              /* -1 for module */
    int32_t owner_func_id;          /* For _PY_SCOPE_ANNOTATE on FunctionDef: func scope id, else -1 */
    void *ast_ptr;                  /* Owning AST node pointer */
    _PyCompile_ScopeKind kind;
    _PyCompile_ExecFlavor exec_flavor;
    _PyCompile_ClassLookup class_lookup;
    _PyCompile_QualnamePolicy qualname_policy;

    PyObject *name;                 /* Code object co_name */
    PyObject *qualname;             /* Pre-computed co_qualname (NULL for module) */
    PyObject *private_class;        /* Enclosing class name for mangling, or NULL */
    PyObject *mangled_whitelist;    /* PySet or NULL (only generic class TypeParams/TypeVar) */
    PyObject *slot0_display_name;   /* Public display name override for varnames slot 0, or NULL */

    int code_flags;                 /* CO_OPTIMIZED, CO_NEWLOCALS, CO_METHOD, ... (excl PyCF_MASK) */
    Py_ssize_t argcount;
    Py_ssize_t posonlyargcount;
    Py_ssize_t kwonlyargcount;
    Py_ssize_t n_params;            /* Number of params (ste_varnames size before inlined comps) */

    PyObject *varnames_dict;        /* PyDict: name -> index */
    PyObject *cellvars_dict;        /* PyDict: name -> index */
    PyObject *freevars_dict;        /* PyDict: name -> n_cellvars + index */

    PyObject *fast_hidden;          /* PySet of CO_FAST_HIDDEN names for Module/Class, or NULL */
    PyObject *symbol_map;           /* PyDict: mangled name -> packed _PY_SYM_* long */

    _PyCompile_InlinedCompPlan *inlined_comp;
    _PyCompile_DeferredAnnot *deferred_annots;
    Py_ssize_t n_deferred_annots;

    bool needs_class_closure;
    bool needs_classdict;
    bool has_conditional_annots;
    bool has_docstring;
    bool has_annotations;
    bool is_inlined_comp;
} _PyCompile_ScopeInfo;

typedef struct {
    void *ast_ptr;
    uint8_t slot;
    int32_t scope_id;
} _PyCompile_ScopeMapEntry;

typedef struct _PyCompile_Analysis {
    _PyCompile_ScopeInfo *scopes;
    Py_ssize_t n_scopes;
    Py_ssize_t cap_scopes;

    _PyCompile_ScopeMapEntry *scope_map;
    Py_ssize_t scope_map_mask;      /* power-of-2 size minus 1 */
    Py_ssize_t scope_map_used;

    PyObject *module_symbols;       /* Frozen PyDict from root ModuleBlock (for super/import checks) */
} _PyCompile_Analysis;

extern int _PyCompile_Analyze(
    struct _mod *mod,
    PyObject *filename,
    _PyFutureFeatures *future,
    int optimize,
    int enable_warnings,
    PyObject *module,
    _PyCompile_Analysis **out_analysis);

extern void _PyCompile_Analysis_Free(_PyCompile_Analysis *analysis);

extern const _PyCompile_ScopeInfo *_PyCompile_LookupScope(
    const _PyCompile_Analysis *analysis,
    void *ast_ptr,
    _PyCompile_ScopeSlot slot);

extern const _PyCompile_ScopeInfo *_PyCompile_LookupScopeOptional(
    const _PyCompile_Analysis *analysis,
    void *ast_ptr,
    _PyCompile_ScopeSlot slot);

extern const _PyCompile_ScopeInfo *_PyCompile_RootScope(
    const _PyCompile_Analysis *analysis);

extern PyObject *_PyCompile_AnalysisMaybeMangle(
    const _PyCompile_ScopeInfo *scope,
    PyObject *name);

extern int _PyCompile_AnalysisResolveName(
    const _PyCompile_ScopeInfo *scope,
    const _PyCompile_InlinedCompPlan *const *inlined_stack,
    int inlined_depth,
    PyObject *mangled,
    _PyCompile_NameOpKind *out_op,
    bool *out_is_global_implicit);

extern int _PyCompile_AnalysisModuleIsImported(
    const _PyCompile_Analysis *analysis,
    PyObject *name);

extern int _PyCompile_AnalysisModuleHasSymbol(
    const _PyCompile_Analysis *analysis,
    PyObject *name);

static inline bool
_PyCompile_ScopeIsFunctionLike(const _PyCompile_ScopeInfo *scope)
{
    return scope->kind != _PY_SCOPE_MODULE && scope->kind != _PY_SCOPE_CLASS;
}

#ifdef __cplusplus
}
#endif
#endif /* !Py_INTERNAL_COMPILE_ANALYSIS_H */
