#ifdef COPS_CRYPTO

static int file_hash(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (argc != 1 || !simple_path(argv[0])) return DEFER;
    FILE *f = open_regular(argv[0]);
    if (!f) return DEFER;
    bool (*hash)(FILE *, unsigned char *) = NULL;
    void *symbol = sibling_symbol("hash.so", "cops_sha256");
    _Static_assert(sizeof(hash) == sizeof(symbol), "dlopen function pointer size");
    memcpy(&hash, &symbol, sizeof(hash));
    unsigned char digest[32];
    bool ok = hash && hash(f, digest);
    fclose(f);
    if (!ok) return DEFER;
    if (json) append(out, "{\"hash\":\"");
    for (unsigned i = 0; i < sizeof(digest); ++i)
        append(out, "%02x", digest[i]);
    if (json) {
        append(out, "\",\"file\":");
        json_path(out, argv[0]);
        append(out, "}");
    }
    append(out, "\n");
    return 0;
}
#endif

static int process_link(int id, int argc, char **argv, bool json, struct output *out) {
    long pid;
    if (argc != 1 || !positive(argv[0], &pid)) return DEFER;
    const char *field = id == 130 ? "cwd" : "exe";
    char path[80], target[PATH_MAX + 1];
    snprintf(path, sizeof(path), "/proc/%ld/%s", pid, field);
    ssize_t n = readlink(path, target, sizeof(target) - 1);
    if (n < 0 || n == (ssize_t)(sizeof(target) - 1)) return DEFER;
    target[n] = 0;
    if (!valid_utf8(target)) return DEFER;
    if (json) {
        append(out, "{\"%s\":", field);
        write_json_string(out, target);
        append(out, "}\n");
    } else
        append(out, "%s\n", target);
    return 0;
}
