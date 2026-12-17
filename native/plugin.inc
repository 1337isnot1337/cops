#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <unistd.h>

/* The kernel still supplies the build directory after an atomic replacement.
 * realpath would fail on the old executable's " (deleted)" suffix. */
static char *sibling_path(const char *filename) {
    char exe[PATH_MAX], *path = NULL;
    ssize_t n = readlink("/proc/self/exe", exe, sizeof(exe));
    if (n < 0) return NULL;
    if ((size_t)n == sizeof(exe)) {
        errno = ENAMETOOLONG;
        return NULL;
    }
    exe[n] = 0;
    char *slash = strrchr(exe, '/');
    if (!slash || exe[0] != '/') {
        errno = EINVAL;
        return NULL;
    }
    *slash = 0;
    if (!strncmp(filename, "../", 3)) {
        slash = strrchr(exe, '/');
        if (slash) *slash = 0;
        filename += 3;
    }
    return asprintf(&path, "%s/%s", exe, filename) < 0 ? NULL : path;
}

/* Tiny entry points leave the parser and handlers importable as bytecode.
   Older layouts can still execute their original scripts directly. */
static inline char *python_entry(bool source) {
    char *script = sibling_path(source ? "../src/cops_source_cli.py" : "../src/cops_cli.py");
    if (script && access(script, X_OK)) {
        free(script);
        script = sibling_path(source ? "../cops_symbol.py" : "../cops.py");
    }
    return script;
}

/* Each process handles one command. A resolved function stays loaded until exit. */
static inline void *sibling_symbol(const char *filename, const char *name) {
    char *path = sibling_path(filename);
    if (!path) return NULL;
    void *module = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    free(path);
    if (!module) return NULL;
    void *symbol = dlsym(module, name);
    if (!symbol) dlclose(module);
    return symbol;
}
