#ifdef COPS_MD4C
#include <dlfcn.h>
#include <md4c.h>
#include <utf8proc.h>

/* Resolve optional libraries only for this command. The loader paths come
 * from the same pkg-config installation as the compile-time headers. */
static __typeof__(&md_parse) section_parse;
static __typeof__(&utf8proc_map) section_map;

static bool md_load(void) {
    void *parser = dlopen(MD4C_PATH, RTLD_NOW | RTLD_LOCAL);
    void *unicode = dlopen(UTF8PROC_PATH, RTLD_NOW | RTLD_LOCAL);
    if (!parser || !unicode) return false;
    void *a = dlsym(parser, "md_parse"), *b = dlsym(unicode, "utf8proc_map");
    _Static_assert(sizeof(a) == sizeof(section_parse) && sizeof(b) == sizeof(section_map),
                   "dlopen function pointer size");
    memcpy(&section_parse, &a, sizeof(a));
    memcpy(&section_map, &b, sizeof(b));
    return section_parse && section_map;
}

/* Locate top-level titles in the original buffer. Leave
 * synthesized text and unusual whitespace to the full block parser. */
struct md_section {
    const char *position;
    char *start, *title;
    utf8proc_uint8_t *folded;
    unsigned first, level, breaks;
    bool selected;
};

struct md_document {
    char *data;
    size_t size, count, codes, passed;
    int depth;
    bool heading, code, git;
    struct md_section sections[512];
    /* Text of each top-level code block, in document order. */
    struct { const char *start, *end; } code_text[256];
};

static int md_begin(MD_BLOCKTYPE type, void *detail, void *arg) {
    struct md_document *doc = arg;
    if (doc->depth++ == 1 && type == MD_BLOCK_H) {
        if (doc->count == COUNT(doc->sections)) return 1;
        doc->heading = true;
        doc->sections[doc->count++].level = ((MD_BLOCK_H_DETAIL *)detail)->level;
    } else if (doc->depth == 2 && type == MD_BLOCK_CODE && doc->codes < COUNT(doc->code_text)) {
        doc->code = true;
        ++doc->codes;
    }
    return 0;
}

static int md_end(MD_BLOCKTYPE type, void *detail, void *arg) {
    (void)type; (void)detail;
    struct md_document *doc = arg;
    if (--doc->depth == 1) doc->heading = doc->code = false;
    return 0;
}

static int md_span(MD_SPANTYPE type, void *detail, void *arg) {
    (void)type; (void)detail; (void)arg;
    return 0;
}

static int md_position(MD_TEXTTYPE type, const char *p, MD_SIZE len, void *arg) {
    struct md_document *doc = arg;
    if (doc->code) {
        /* MD4C passes indentation and line ends from its own memory. */
        uintptr_t offset = (uintptr_t)p - (uintptr_t)doc->data;
        if (offset < doc->size && len <= doc->size - offset) {
            const char *start = doc->data + offset;
            size_t i = doc->codes - 1;
            if (!doc->code_text[i].start) doc->code_text[i].start = start;
            doc->code_text[i].end = start + len;
        }
        return 0;
    }
    if (!doc->heading) return 0;
    struct md_section *h = &doc->sections[doc->count - 1];
    if (type == MD_TEXT_BR || type == MD_TEXT_SOFTBR) {
        if (!h->position) return 1;
        ++h->breaks;
        return 0;
    }
    if (!len) return 0;
    if (!h->position) {
        uintptr_t offset = (uintptr_t)p - (uintptr_t)doc->data;
        if (offset >= doc->size || len > doc->size - offset) return 1;
        h->position = doc->data + offset;
    }
    return 0;
}

static bool md_fold(const char *s, utf8proc_uint8_t **dest) {
    if (!*s || *s == ' ' || s[strlen(s) - 1] == ' ' || strstr(s, "  ") || !py_printable(s)) return false;
    return section_map((const utf8proc_uint8_t *)s, 0, dest, UTF8PROC_NULLTERM | UTF8PROC_CASEFOLD) >= 0;
}

/* Match the block parser's space joining without modifying the section body. */
static void md_join_title(char *title) {
    char *out = title;
    bool space = false;
    for (char *s = title; *s; ++s) {
        if (*s == ' ' || *s == '\t' || *s == '\n') {
            space = out != title;
            continue;
        }
        if (space) *out++ = ' ';
        *out++ = *s;
        space = false;
    }
    *out = 0;
}

/* Return the marker when a line could underline a title. */
static char md_marker(const char *line) {
    size_t indent = strspn(line, " ");
    const char *s = line + indent;
    char marker = *s;
    if (indent > 3 || (marker != '=' && marker != '-')) return 0;
    while (*s == marker) ++s;
    s += strspn(s, " \t");
    return !*s || *s == '\n' ? marker : 0;
}

/* Require the underline immediately after the last line MD4C reported. */
static bool md_underline(const char *end, unsigned level) {
    return *end == '\n' && level <= 2 && md_marker(end + 1) == (level == 1 ? '=' : '-');
}

static bool md_text(const char *line) {
    line += strspn(line, " \t");
    return *line && *line != '\n';
}

/* Return the length of a code fence, or 0 for any other line. */
static size_t md_fence(const char *line) {
    size_t indent = strspn(line, " ");
    const char *s = line + indent;
    if (indent > 3 || (*s != '`' && *s != '~')) return 0;
    size_t width = strspn(s, *s == '`' ? "`" : "~");
    if (width < 3 || (*s == '`' && s[width + strcspn(s + width, "`\n")] == '`')) return 0;
    return width;
}

static bool md_bullet(const char *line) {
    size_t indent = strspn(line, " ");
    const char *s = line + indent;
    return indent <= 3 && (*s == '-' || *s == '*' || *s == '+') &&
           (s[1] == ' ' || s[1] == '\t') && md_text(s + 1);
}

/* Lines arrive in document order, so each code block is passed only once. */
static bool md_in_code(struct md_document *doc, const char *line) {
    line += strspn(line, " ");
    while (doc->passed < doc->codes && (!doc->code_text[doc->passed].end ||
           doc->code_text[doc->passed].end <= line)) ++doc->passed;
    return doc->passed < doc->codes && doc->code_text[doc->passed].start <= line;
}

/* MD4C reads some interrupted paragraphs differently from the full parser.
 * Look for an underline below text that MD4C did not report as a title.
 * Fences and nonempty bullets always end a paragraph, so neither can be a title.
 * Inside a fence, trust MD4C only when this scan agrees. HTML can hide a fence
 * from either one, so stop trusting fences after a line that starts with "<". */
static bool md_stray_underline(struct md_document *doc, const char *line, const char *end) {
    bool text = false, html = false;
    char fence = 0;
    size_t opened = 0;
    while (line && line < end) {
        if (text && md_marker(line) && (!fence || html || !md_in_code(doc, line))) return true;
        const char *s = line + strspn(line, " \t");
        size_t width = md_fence(line);
        if (!fence) {
            if (*s == '<') html = true;
            if (width) {
                fence = *s;
                opened = width;
            }
        } else if (*s == fence && width >= opened && !md_text(s + width)) fence = 0;
        text = !width && md_text(line) && !md_bullet(line);
        line = strchr(line, '\n');
        if (line) ++line;
    }
    return false;
}

enum section_view { SECTION_BODY, SECTION_LOCATIONS, SECTION_TREE };

static int md_render(struct md_document *doc, int argc, char **argv, bool json,
                     enum section_view view, struct output *out) {
    const MD_PARSER parser = {.enter_block = md_begin, .leave_block = md_end,
        .enter_span = md_span, .leave_span = md_span, .text = md_position};
    if (section_parse(doc->data, (MD_SIZE)doc->size, &parser, doc)) return DEFER;
    struct md_section *rows = doc->sections;
    char *line = doc->data, *previous = NULL, *checked = doc->data;
    unsigned number = 1;
    for (size_t i = 0; i < doc->count; ++i) {
        struct md_section *h = &rows[i];
        if (!h->position || h->position < line || h->level < 1 || h->level > 6) return DEFER;
        char *end;
        while ((end = strchr(line, '\n')) && end < h->position) {
            previous = line;
            line = end + 1;
            ++number;
        }
        if (!end) end = doc->data + doc->size;
        if (md_stray_underline(doc, checked, line)) return DEFER;
        h->start = line;
        h->first = number;
        char *s = line + strspn(line, " ");
        if (s - line > 3) return DEFER;
        bool atx = strspn(s, "#") == h->level && (s[h->level] == ' ' || s[h->level] == '\t');
        if (atx) {
            s += h->level;
            s += strspn(s, " \t");
        } else {
            for (unsigned j = 0; j < h->breaks; ++j) {
                if (!*end || !(end = strchr(end + 1, '\n'))) return DEFER;
            }
            if (!md_underline(end, h->level)) return DEFER;
            /* The title may have started earlier if text precedes it. */
            if (previous && line != checked && md_text(previous) && !md_marker(previous)) return DEFER;
        }
        checked = strchr(atx || !*end ? end : end + 1, '\n');
        if (checked) ++checked;
        while (end > s && (end[-1] == ' ' || end[-1] == '\t')) --end;
        if (atx) {
            char *closing = end;
            while (closing > s && closing[-1] == '#') --closing;
            if (closing < end && (closing == s || closing[-1] == ' ' || closing[-1] == '\t')) {
                end = closing;
                while (end > s && (end[-1] == ' ' || end[-1] == '\t')) --end;
            }
        }
        h->title = strndup(s, (size_t)(end - s));
        if (!h->title) return DEFER;
        md_join_title(h->title);
        if (!md_fold(h->title, &h->folded)) return DEFER;
    }
    if (md_stray_underline(doc, checked, doc->data + doc->size)) return DEFER;
    for (char *p = line; *p; ++p) if (*p == '\n' && p[1]) ++number;
    const char *missing[COUNT(doc->sections)];
    size_t misses = 0;
    for (int k = 1; k < argc; ++k) {
        utf8proc_uint8_t *key = NULL;
        if (!md_fold(argv[k], &key)) return DEFER;
        bool exact = false, found = false;
        for (size_t i = 0; i < doc->count; ++i)
            if (!strcmp((char *)rows[i].folded, (char *)key)) exact = true;
        for (size_t i = 0; i < doc->count; ++i) {
            const char *title = (char *)rows[i].folded;
            if (exact ? !strcmp(title, (char *)key) : strstr(title, (char *)key) != NULL)
                rows[i].selected = found = true;
        }
        free(key);
        if (!found) {
            size_t i = 0;
            while (i < misses && strcmp(missing[i], argv[k])) ++i;
            if (i < misses) continue;
            if (misses == COUNT(missing)) return DEFER;
            missing[misses++] = argv[k];
        }
    }
    out->capacity = 8192;
    out->json = json;
    if (json) {
        append(out, "{\"file\":");
        if (doc->git) write_json_string(out, argv[0]);
        else json_path(out, argv[0]);
        append(out, ",\"sections\":[");
    }
    bool bodies = argc > 1 && view == SECTION_BODY;
    unsigned shown = 0, through = 0;
    for (size_t i = 0; i < doc->count; ++i) {
        struct md_section *h = &rows[i];
        if (argc > 1 && (!h->selected || (bodies && h->first <= through))) continue;
        size_t j = i + 1;
        while (j < doc->count && rows[j].level > h->level) ++j;
        through = j < doc->count ? rows[j].first - 1 : number;
        if (json) {
            append(out, "%s{\"heading\":", shown ? "," : "");
            write_json_string(out, h->title);
            append(out, ",\"level\":%u,\"first\":%u,\"last\":%u", h->level, h->first, through);
        } else if (view == SECTION_TREE) {
            append(out, "%*s%s\n", 2 * ((int)h->level - 1), "", h->title);
        } else if (!bodies) {
            append(out, "%u-%u %.*s %s\n", h->first, through, (int)h->level, "######", h->title);
        }
        if (bodies) {
            char *end = j < doc->count ? rows[j].start : doc->data + doc->size;
            if (end > h->start && end[-1] == '\n') --end;
            char saved = *end;
            *end = 0;
            if (json) {
                append(out, ",\"source\":");
                write_json_string(out, h->start);
            } else append(out, "@@%u-%u\n%s\n", h->first, through, h->start);
            *end = saved;
        }
        if (json) append(out, "}");
        ++shown;
    }
    if (json) append(out, "]");
    if (misses) {
        append(out, json ? ",\"missing\":[" : "missing: ");
        for (size_t i = 0; i < misses; ++i) {
            if (i) append(out, json ? "," : ", ");
            if (json) write_json_string(out, missing[i]);
            else append(out, "%s", missing[i]);
        }
        append(out, json ? "]" : "\n");
    }
    if (json) append(out, "}\n");
    return shown && !misses ? 0 : 1;
}

static int markdown_sections(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    enum section_view view = SECTION_BODY;
    bool git = false;
    while (argc && argv[0][0] == '-') {
        const char *flags = argv[0] + 1;
        if (!strcmp(flags, "-git")) flags = "G";
        else if (!strcmp(flags, "-locations")) flags = "l";
        else if (!strcmp(flags, "-tree")) flags = "t";
        if (!*flags) return DEFER;
        for (; *flags; ++flags) {
            if (*flags == 'G') git = true;
            else if (*flags == 'l' && view != SECTION_TREE) view = SECTION_LOCATIONS;
            else if (*flags == 't' && view != SECTION_LOCATIONS) view = SECTION_TREE;
            else return DEFER;
        }
        ++argv;
        --argc;
    }
    if (!argc || !simple_path(argv[0])) return DEFER;
    for (int i = 1; i < argc; ++i)
        if (argv[i][0] == '-' || !valid_utf8(argv[i])) return DEFER;
    if (!md_load()) return DEFER;
    git = git && strchr(argv[0], ':');
    char *data;
#ifdef COPS_JANSSON
    struct window_file file = {.path = argv[0]};
    if (git) {
        int rc = window_blobs(&file, 1, true);
        if (rc) {
            free(file.blob);
            return rc;
        }
        /* Keep the original bytes for the full parser, before CRLF and BOM handling. */
        data = memchr(file.blob, 0, file.length) ? NULL : strdup(file.blob);
        if (!data) {
            pass_window_blobs(&file, 1);
            free(file.blob);
            return DEFER;
        }
    } else
#else
    if (git) return DEFER;
#endif
    {
        data = small_text(argv[0], 4 * 1024 * 1024);
        if (!data) return DEFER;
    }
    struct md_document doc = {.data = data, .git = git};
    char *s = data + (!strncmp(data, "\xef\xbb\xbf", 3) ? 3 : 0);
    while (*s) {
        if (*s == '\r') {
            data[doc.size++] = '\n';
            s += s[1] == '\n' ? 2 : 1;
        } else data[doc.size++] = *s++;
    }
    data[doc.size] = 0;
    int rc = valid_utf8(data) ? md_render(&doc, argc, argv, json, view, out) : DEFER;
    for (size_t i = 0; i < doc.count; ++i) {
        free(doc.sections[i].title);
        free(doc.sections[i].folded);
    }
#ifdef COPS_JANSSON
    if (git && (rc == DEFER || out->overflow)) pass_window_blobs(&file, 1);
    free(file.blob);
#endif
    free(data);
    return rc;
}
#endif
