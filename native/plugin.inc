#include <dlfcn.h>

/* Launcher symlinks all resolve to the executable beside its optional modules.
 * Each process handles one command. A resolved function stays loaded until exit. */
static void *sibling_symbol(const char *filename, const char *name) {
    char *exe = realpath("/proc/self/exe", NULL), *path = NULL;
    if (!exe) return NULL;
    char *slash = strrchr(exe, '/');
    if (slash) {
        *slash = 0;
        if (asprintf(&path, "%s/%s", exe, filename) < 0) path = NULL;
    }
    free(exe);
    if (!path) return NULL;
    void *module = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    free(path);
    if (!module) return NULL;
    void *symbol = dlsym(module, name);
    if (!symbol) dlclose(module);
    return symbol;
}
