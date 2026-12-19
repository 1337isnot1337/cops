#include <dirent.h>
#include <sys/random.h>
#include <time.h>

/* Match emit(): count Unicode characters, omit just the final print newline
 * in the artifact, and include the recovery footer inside the display budget. */
static size_t render_chars(const char *s) {
    size_t count = 0;
    for (; *s; ++s) count += (*s & 0xc0) != 0x80;
    return count;
}

static int render_directory(const char *path) {
    if (mkdir(path, 0700) && errno != EEXIST) return -1;
    int fd = open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) return -1;
    struct stat st;
    if (fstat(fd, &st) || st.st_uid != getuid() || fchmod(fd, 0700)) {
        close(fd);
        return -1;
    }
    return fd;
}

struct render_file {
    char directory[PATH_MAX], name[40];
    int dir, fd;
    unsigned days;
    size_t chars, kept;
    struct gzip_writer gzip;
};

/* Only names created with COPS_OUTPUT_DAYS enabled are eligible. Keep this
 * filter in sync with the portable writer, which uses eight random characters. */
static void render_expire(int dir, unsigned days) {
    time_t now = time(NULL);
    if (now == (time_t)-1) return;
    int fd = dup(dir);
    if (fd < 0) return;
    DIR *entries = fdopendir(fd);
    if (!entries) {
        close(fd);
        return;
    }
    regex_t names;
    if (!regcomp(&names, "^expiring-(text-([a-z0-9_]{8}|[0-9a-f]{16})[.]txt([.]gz)?|"
                         "qa-[a-z0-9_]{8}[.]txt|verify-[a-z0-9_]{8}[.]log[.]gz)$", REG_EXTENDED | REG_NOSUB)) {
        struct dirent *entry;
        while ((entry = readdir(entries))) {
            const char *name = entry->d_name;
            struct stat st;
            if (regexec(&names, name, 0, NULL, 0) ||
                fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) || !S_ISREG(st.st_mode) ||
                st.st_uid != getuid() || st.st_nlink != 1 || difftime(now, st.st_mtime) <= 86400 * days)
                continue;
            unlinkat(dir, name, 0);
        }
        regfree(&names);
    }
    closedir(entries);
}

/* The first command in a fresh profile may need to create the state home.
 * Leave all existing ancestor permissions alone. */
static bool render_parents(char *path) {
    if (!mkdir(path, 0700) || errno == EEXIST) return true;
    if (errno != ENOENT) return false;
    for (char *slash = strchr(path + 1, '/'); slash; slash = strchr(slash + 1, '/')) {
        *slash = 0;
        bool ok = !mkdir(path, 0700) || errno == EEXIST;
        *slash = '/';
        if (!ok) return false;
    }
    return !mkdir(path, 0700) || errno == EEXIST;
}

static bool render_open(struct render_file *file, bool verify) {
    const char *state = getenv("XDG_STATE_HOME"), *home = getenv("HOME");
    if (!state && !home) return false;
    char parent[PATH_MAX];
    int n = snprintf(parent, sizeof(parent), "%s%s/cops", state ? state : home, state ? "" : "/.local/state");
    if (n <= 0 || (size_t)n >= sizeof(parent) || *parent != '/' || !valid_utf8(parent)) return false;
    if (!render_parents(parent)) return false;
    n = snprintf(file->directory, sizeof(file->directory), "%s/output", parent);
    if (n <= 0 || (size_t)n >= sizeof(file->directory)) return false;
    int dir = render_directory(file->directory);
    if (dir < 0) return false;
    const char *gzip = getenv("COPS_TEXT_GZIP");
    file->gzip.enabled = !verify && gzip && !strcmp(gzip, "1");
    const char *days = getenv("COPS_OUTPUT_DAYS");
    if (days && *days && *days != '0' && strlen(days) <= 4 && !days[strspn(days, "0123456789")])
        file->days = (unsigned)atoi(days);
    uint64_t id;
    int fd = -1;
    if (getrandom(&id, sizeof(id), 0) == sizeof(id)) {
        const char *prefix = file->days ? "expiring-" : "";
        if (verify) {
            char tag[9] = {0};
            for (size_t i = 0; i < 8; ++i, id /= 36) tag[i] = "0123456789abcdefghijklmnopqrstuvwxyz"[id % 36];
            snprintf(file->name, sizeof(file->name), "%sverify-%s.log.gz", prefix, tag);
        } else {
            snprintf(file->name, sizeof(file->name), "%stext-%016" PRIx64 ".txt%s",
                     prefix, id, file->gzip.enabled ? ".gz" : "");
        }
        fd = openat(dir, file->name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd >= 0 && !gzip_begin(&file->gzip, fd)) {
            close(fd);
            unlinkat(dir, file->name, 0);
            fd = -1;
        }
    }
    if (fd < 0) {
        close(dir);
        return false;
    }
    file->dir = dir;
    file->fd = fd;
    return true;
}

static bool render_footer(struct output *out, const struct render_file *file) {
    char footer[PATH_MAX + 128];
    const char *rest = file->gzip.enabled ? "gzip -dc -- FILE | tail -c+00000" : "tail -c+00000 FILE";
    int n = snprintf(footer, sizeof(footer),
                     "\n[Rendered output: %zu characters. Rest: %s]\nFull text: %s/%s\n",
                     file->chars, rest, file->directory, file->name);
    if (n <= 0 || (size_t)n >= sizeof(footer) || strlen(file->directory) + strlen(file->name) + 1 >= PATH_MAX)
        return false;
    size_t keep = TEXT_LIMIT - render_chars(footer);
    char *end = out->large;
    while (keep--) {
        do ++end; while ((*end & 0xc0) == 0x80);
    }
    char *offset = strchr(footer, '+') + 1;
    size_t next = (size_t)(end - out->large) + 1;  /* tail uses one-based byte offsets. */
    for (int i = 4; i >= 0; --i, next /= 10) offset[i] = '0' + next % 10;
    if ((size_t)(end - out->large) + n >= out->capacity) return false;
    memcpy(end, footer, (size_t)n + 1);
    out->size = (size_t)(end - out->large) + n;
    return true;
}

static bool render_close(struct render_file *file, struct output *out, bool ok) {
    ok = gzip_finish(&file->gzip) && ok;
    ok = !close(file->fd) && ok && render_footer(out, file);
    if (!ok) unlinkat(file->dir, file->name, 0);
    else if (file->days) render_expire(file->dir, file->days);
    close(file->dir);
    return ok;
}

static bool render_preview(struct output *out) {
    char *data = out->large;
    size_t trim = out->verbatim ? 0 : 1;
    if (trim && (!out->size || data[out->size - 1] != '\n')) return false;
    size_t length = out->size;
    if (!ascii_bytes(data, out->size)) {
        /* A sampled log may contain NULs before the rest of its text. */
        const unsigned char *p = (const unsigned char *)data, *end = p + out->size;
        length = 0;
        while (p < end) {
            unsigned c = path_point(&p);
            if (c >= 0xdc80 && c <= 0xdcff) return false;
            ++length;
        }
    }
    if (length <= TEXT_LIMIT) return true;
    struct render_file file = {.chars = length - trim};
    if (!render_open(&file, false)) return false;
    return render_close(&file, out, write_block(&file.gzip, file.fd, data, out->size - trim));
}

/* Keep only the longest possible UTF-8 preview and the pending final newline.
 * The latter is written only if more text arrives. Each flush is made at
 * a complete UTF-8 character, even for lines spanning multiple buffers. */
static bool render_flush(struct render_file *file, struct output *out) {
    if (!file->kept && !render_open(file, false)) return false;
    bool lf = out->size > file->kept && out->large[out->size - 1] == '\n';
    size_t length = out->size - file->kept - lf;
    char *pending = out->large + file->kept;
    if (length && !write_block(&file->gzip, file->fd, pending, length)) return false;
    file->chars += ascii_bytes(pending, length) ? length : render_chars(pending) - lf;
    file->kept = 4 * TEXT_LIMIT;
    out->size = file->kept;
    if (lf) out->large[out->size++] = '\n';
    out->large[out->size] = 0;
    return true;
}
