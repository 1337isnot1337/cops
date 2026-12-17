struct gh_file {
    const char *path;
    struct range lines;
    bool numbered;
};

/* Match quote(path) on each normalized component and urlencode(ref). */
static void gh_encode(struct output *out, const char *s, size_t length, bool form) {
    static const char hex[] = "0123456789ABCDEF";
    for (size_t i = 0; i < length && !out->overflow; ++i) {
        unsigned char c = s[i];
        if (isalnum(c) || strchr("-._~", c)) append_bytes(out, s + i, 1);
        else if (form && c == ' ') append_bytes(out, "+", 1);
        else {
            char escaped[] = {'%', hex[c >> 4], hex[c & 15]};
            append_bytes(out, escaped, sizeof(escaped));
        }
    }
}

static bool gh_api_repo(const char *repo) {
    if (repo) {
        const char *slash = strchr(repo, '/');
        if (!slash || slash == repo || !slash[1] || !strcmp(slash + 1, ".") || !strcmp(slash + 1, "..")) return false;
        for (const char *p = repo; *p; ++p)
            if (p != slash && !(isalnum((unsigned char)*p) || *p == '-' || (p > slash && strchr("._", *p))))
                return false;
    }
    return true;
}

static bool gh_endpoint(struct output *out, const char *repo, const char *path, const char *ref) {
    if (!gh_api_repo(repo) || *path == '/' || !valid_utf8(path) || (ref && !valid_utf8(ref))) return false;
    append(out, "repos/%s/contents", repo ? repo : "{owner}/{repo}");
    while (*path) {
        size_t n = strcspn(path, "/");
        if (n == 2 && !memcmp(path, "..", 2)) return false;
        if (n && (n != 1 || *path != '.')) {
            append_bytes(out, "/", 1);
            gh_encode(out, path, n, false);
        }
        path += n + (path[n] == '/');
    }
    if (ref) {
        append(out, "?ref=");
        gh_encode(out, ref, strlen(ref), true);
    }
    return !out->overflow;
}

/* Decode a line-wrapped, padded GitHub response. For nonstandard input
 * the reference decoder diagnoses the original capture without another GET. */
static bool gh_decode(const unsigned char *s, char *dest, size_t *size) {
    unsigned word = 0, bits = 0, pad = 0;
    size_t n = 0;
    for (; *s; ++s) {
        unsigned c = *s, value;
        if (isspace(c)) continue;
        if (c == '=') {
            if (++pad > 2) return false;
            continue;
        }
        if (pad) return false;
        if (c >= 'A' && c <= 'Z') value = c - 'A';
        else if (c >= 'a' && c <= 'z') value = c - 'a' + 26;
        else if (c >= '0' && c <= '9') value = c - '0' + 52;
        else if (c == '+') value = 62;
        else if (c == '/') value = 63;
        else return false;
        word = (word << 6) | value;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            dest[n++] = (char)(word >> bits);
        }
    }
    if (bits != pad * 2 || (word & ((1u << bits) - 1))) return false;
    dest[n] = 0;
    *size = n;
    return !memchr(dest, 0, n) && (ascii_bytes(dest, n) || valid_utf8(dest));
}

static int gh_directory(json_t *entries, struct output *out) {
    if (!json_is_array(entries)) return DEFER;
    if (out->json) append(out, "{\"entries\":[");
    size_t i;
    json_t *row;
    json_array_foreach(entries, i, row) {
        const char *type = gh_string(row, "type");
        if (!type || strpbrk(type, "\\\n\t\r") || !gh_string(row, "name")) return DEFER;
        if (out->json && i) append(out, ",");
        if (!view_row(out, row, "type,name", out->json)) return DEFER;
    }
    if (out->json) append(out, "]");
    if (json_array_size(entries) >= 1000)
        append(out, out->json ? ",\"possibly_incomplete\":true" : "[GitHub directory limit reached]\n");
    if (out->json) append(out, "}\n");
    return 0;
}

static bool gh_file_text(const struct gh_file *o, const char *sha, char *data, size_t size, struct output *out) {
    if (out->json) {
        append(out, "{\"path\":");
        write_json_string(out, o->path);
        append(out, ",\"sha\":");
        write_json_string(out, sha);
    }
    if (o->lines.first) {
        if (out->json) append(out, ",\"first\":%ld,\"lines\":[", o->lines.first);
        if (size) {
            FILE *input = fmemopen(data, size, "r");
            if (!input) return false;
            struct render_file rendered = {.fd = -1};
            bool ok = read_range(input, o->lines, o->numbered ? o->lines.first : 0, out, &rendered, NULL, NULL);
            fclose(input);
            if (!finish_range(&rendered, out, ok)) return false;
        }
        if (out->json) append(out, "]}");
    } else if (out->json) {
        append(out, ",\"text\":");
        write_json_string(out, data);
        append(out, "}");
    } else {
        out->verbatim = true;
        append_bytes(out, data, size);
    }
    if (out->json) append(out, "\n");
    return !out->overflow;
}

static int render_contents(int id, json_t *doc, const void *options, struct output *out) {
    const char *type = gh_string(doc, "type");
    if (!type || strcmp(type, id == 61 ? "dir" : "file") || json_object_get(doc, "submodule_git_url")) return DEFER;
    if (id == 61) return gh_directory(json_object_get(doc, "entries"), out);
    const char *encoding = gh_string(doc, "encoding"), *sha = gh_string(doc, "sha");
    const char *content = gh_string(doc, "content");
    if (!encoding || strcmp(encoding, "base64") || !sha || !content) return DEFER;
    char *data = malloc(json_string_length(json_object_get(doc, "content")) + 1);
    if (!data) return DEFER;
    size_t size;
    bool ok = gh_decode((const unsigned char *)content, data, &size) && gh_file_text(options, sha, data, size, out);
    free(data);
    return ok ? 0 : DEFER;
}

static int gh_contents(int id, int argc, char **argv, bool json, struct output *out) {
    struct gh_file o = {0};
    const char *repo = NULL, *ref = NULL;
    bool options_after_path = false;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i], *value;
        if (*arg == '-' && o.path) options_after_path = true;
        if (!strcmp(arg, "--json")) json = true;
        else if (id == 62 && (!strcmp(arg, "-n") || !strcmp(arg, "--number"))) o.numbered = true;
        else if ((value = numeric_option(argc, argv, &i, 'R', "--repo"))) {
            if (!*value || *value == '-') return DEFER;
            repo = value;
        } else if (!strcmp(arg, "--ref")) {
            if (++i == argc || *argv[i] == '-') return DEFER;
            ref = argv[i];
        } else if (!strncmp(arg, "--ref=", 6)) ref = arg + 6;
        else if (*arg == '-' || options_after_path) return DEFER;
        else if (!o.path) o.path = arg;
        else if (id == 61 || o.lines.last || !positive(arg, o.lines.first ? &o.lines.last : &o.lines.first))
            return DEFER;
    }
    if (!o.path && id == 62) return DEFER;
    if (!o.path) o.path = ".";
    if (!o.lines.first && o.numbered) o.lines = (struct range){1, LONG_MAX};
    if (!o.lines.last) o.lines.last = o.lines.first;
    if (o.lines.last < o.lines.first) return DEFER;
    struct output endpoint = {0};
    if (!gh_endpoint(&endpoint, repo, o.path, ref)) return DEFER;
    const char *cmd[] = {"gh", "api", "-H", "Accept: application/vnd.github.object+json", endpoint.bytes, NULL};
    return gh_request(id, argc, argv, json, out, cmd, render_contents, &o);
}
