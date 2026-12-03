static json_t *mail_rpc(const char *method, json_t *params) {
    static json_t *(*rpc)(const char *, const char *, json_t *);
    if (!rpc) {
        void *symbol = sibling_symbol("mail_transport.so", "cops_mail_rpc");
        if (!symbol) {
            fputs("cops: mail: could not load sibling mail_transport.so; rebuild with make\n", stderr);
            return NULL;
        }
        _Static_assert(sizeof(rpc) == sizeof(symbol), "dlopen function pointer size");
        memcpy(&rpc, &symbol, sizeof(rpc));
    }
    return rpc(mail_setting("url"), method, params);
}
