/* Only local, replayable reads belong here. Keep the entire batch private
 * until all rows succeed natively. Python handles prompts, diagnostics,
 * large previews and unsupported operations from the original argv. */
static int batch_read(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    int first = 0, status = 0;
    bool frame = argc && (!strcmp(argv[0], "-f") || !strcmp(argv[0], "--frame"));
    if (frame && json) return DEFER;
    if (frame || (argc && !strcmp(argv[0], "--json"))) {
        json = !frame;
        ++first;
    }
    if (first == argc || !isdigit((unsigned char)argv[first][0])) return DEFER;
    /* Match local_input(), including /dev/stdin backed by a regular file. */
    if (!freopen("/dev/null", "r", stdin)) return DEFER;
    out->batched = true;
    out->capacity = 8192;
    if (json) append(out, "{\"reads\":[");
    for (int i = first; i <= argc; ++i) {
        if (i < argc && strcmp(argv[i], "::")) continue;
        if (first == i) return DEFER;
        bool nested_json = false;
        const struct entry *entry = by_id(argv[first], &nested_json);
        if (!entry || nested_json) return DEFER;
        int code = entry->id;
        handler fn;
        switch (code) {
        case 10: case 11: case 24: case 54: case 110: case 111: case 112: case 114:
        case 122: case 123: case 124: case 125: case 126:
            fn = implementation(code);
            break;
#ifdef COPS_CRYPTO
        case 27: case 28: case 29:
            fn = cached_symbols;
            break;
#endif
        default:
            return DEFER;
        }
        if (!fn) return DEFER;
        struct output row __attribute__((cleanup(release_output))) = {.batched = true};
        int rc = fn(code, i - first - 1, argv + first + 1, false, &row);
        if ((rc != 0 && rc != 1) || row.overflow || row.size > TEXT_LIMIT) return DEFER;
        if (!status) status = rc;
        if (json) {
            append(out, "{\"id\":%d,\"status\":%d,\"stdout\":", code, rc);
            write_json_string(out, output_text(&row));
            append(out, ",\"stderr\":\"\"}%s", i == argc ? "" : ",");
        } else {
            if (frame) append(out, "@%d %d %zu 0\n", code, rc, row.size);
            append_bytes(out, output_text(&row), row.size);
        }
        if (out->overflow) return DEFER;
        first = i + 1;
    }
    if (json) append(out, "]}\n");
    return status;
}
