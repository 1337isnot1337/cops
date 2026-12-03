/* Keep libcurl and its dependencies out of unrelated invocations. The installed
   entry points are symlinks, so locate the plugin beside the actual executable. */
#include <dlfcn.h>

static json_t *mail_rpc(const char *method, json_t *params) {
    static void *module;
    static json_t *(*rpc)(const char *, const char *, json_t *);
    if (!rpc) {
        char *exe = realpath("/proc/self/exe", NULL), *plugin = NULL;
        if (exe) {
            char *slash = strrchr(exe, '/');
            if (slash) {
                *slash = 0;
                if (asprintf(&plugin, "%s/mail_transport.so", exe) < 0) plugin = NULL;
            }
            free(exe);
        }
        if (plugin) module = dlopen(plugin, RTLD_NOW | RTLD_LOCAL);
        free(plugin);
        void *symbol = module ? dlsym(module, "cops_mail_rpc") : NULL;
        if (!symbol) {
            if (module) dlclose(module);
            module = NULL;
            fputs("cops: mail: could not load sibling mail_transport.so; rebuild with make\n", stderr);
            return NULL;
        }
        _Static_assert(sizeof(rpc) == sizeof(symbol), "dlopen function pointer size");
        memcpy(&rpc, &symbol, sizeof(rpc));
    }
    return rpc(mail_setting("url"), method, params);
}
