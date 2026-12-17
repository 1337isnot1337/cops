#ifdef COPS_ZLIB
#include <dlfcn.h>
#include <zlib.h>
#endif

/* Local saves use an anonymous file in the destination
 * directory. No name is visible until the whole result has been written.
 * Unsupported filesystems, aliases and new directories use save_json(). */
struct local_save {
    int dir, fd;
    char path[PATH_MAX];
    const char *name;
    bool compressed;
#ifdef COPS_ZLIB
    gzFile gzip;
    __typeof__(&gzwrite) write_gz;
    __typeof__(&gzclose) close_gz;
#endif
    struct output buffer;
};

/* gzdopen takes ownership of its descriptor. Keep the original open for
 * linkat until the compressor has written its trailer and closed cleanly. */
static bool save_compressor(struct local_save *s) {
    if (!s->compressed) return true;
#ifdef COPS_ZLIB
    void *lib = dlopen(ZLIB_PATH, RTLD_NOW | RTLD_LOCAL);
    if (!lib) return false;
    void *start = dlsym(lib, "gzdopen"), *put = dlsym(lib, "gzwrite"), *finish = dlsym(lib, "gzclose");
    if (!start || !put || !finish) return false;
    __typeof__(&gzdopen) open_gz;
    _Static_assert(sizeof(start) == sizeof(open_gz) && sizeof(put) == sizeof(s->write_gz) &&
                   sizeof(finish) == sizeof(s->close_gz), "dlopen function pointer size");
    memcpy(&open_gz, &start, sizeof(start));
    memcpy(&s->write_gz, &put, sizeof(put));
    memcpy(&s->close_gz, &finish, sizeof(finish));
    /* Let gzwrite/gzclose report file size limits before publication. */
    if (signal(SIGXFSZ, SIG_IGN) == SIG_ERR) return false;
    int fd = fcntl(s->fd, F_DUPFD_CLOEXEC, 3);
    if (fd < 0) return false;
    if ((s->gzip = open_gz(fd, "wb1"))) return true;
    close(fd);
#endif
    return false;
}

static bool save_finish(struct local_save *s) {
#ifdef COPS_ZLIB
    if (s->gzip) {
        int status = s->close_gz(s->gzip);
        s->gzip = NULL;
        return status == Z_OK;
    }
#else
    (void)s;
#endif
    return true;
}

static void save_discard(struct local_save **saved) {
    struct local_save *s = *saved;
    if (!s) return;
    save_finish(s);
    if (s->fd >= 0) close(s->fd);
    if (s->dir >= 0) close(s->dir);
    release_output(&s->buffer);
}

/* Leave the path and output buffers untouched on ordinary reads. */
#define LOCAL_SAVE(name, dest, gz) struct local_save *name __attribute__((cleanup(save_discard))) = \
    (dest) ? &(struct local_save){.dir = -1, .fd = -1, .compressed = (gz), \
                                  .buffer = {.capacity = 8192, .pretty = true}} : NULL

static const char *save_tail(int *argc, char **argv, bool *compressed) {
    if (*argc < 3) return NULL;
    const char *flag = argv[*argc - 2];
    *compressed = !strcmp(flag, "--save-gz");
    if (!*compressed && strcmp(flag, "--save")) return NULL;
    *argc -= 2;
    return argv[*argc + 1];
}

static bool save_distinct(const struct local_save *s, int source) {
    struct stat current, input;
    if (!fstatat(s->dir, s->name, &current, AT_SYMLINK_NOFOLLOW)) {
        if (!S_ISREG(current.st_mode) || fstat(source, &input) ||
            (input.st_dev == current.st_dev && input.st_ino == current.st_ino)) return false;
    } else if (errno != ENOENT) return false;
    return true;
}

static bool save_begin(struct local_save *s, const char *dest, int source) {
    /* Readers with several inputs check the same destination against each one. */
    if (s->fd >= 0) return save_distinct(s, source);
    if (!simple_path(dest)) return false;
    size_t used = 0;
    if (*dest != '/') {
        if (!getcwd(s->path, sizeof(s->path)) || !valid_utf8(s->path)) return false;
        used = strlen(s->path);
        if (used > 1) s->path[used++] = '/';
    }
    if (strlen(dest) >= sizeof(s->path) - used) return false;
    strcpy(s->path + used, dest);
    char *slash = strrchr(s->path, '/');
    s->name = slash + 1;
    if (strlen(s->name) > NAME_MAX - 10 || !strcmp(s->name, "..")) return false;
    *slash = 0;
    s->dir = open(*s->path ? s->path : "/", O_PATH | O_DIRECTORY | O_CLOEXEC);
    *slash = '/';
    if (s->dir < 0) return false;
    if (!save_distinct(s, source)) return false;
    s->fd = openat(s->dir, ".", O_TMPFILE | O_WRONLY | O_CLOEXEC, 0600);
    return s->fd >= 0 && save_compressor(s);
}

static bool save_write(struct local_save *s, const char *data, size_t size) {
    if (!s->compressed) return capture_block(s->fd, data, size);
#ifdef COPS_ZLIB
    return s->gzip && size <= INT_MAX && s->write_gz(s->gzip, data, (unsigned)size) == (int)size;
#else
    return false;
#endif
}

static bool save_flush(struct local_save *s) {
    struct output *b = &s->buffer;
    if (b->overflow || !save_write(s, output_text(b), b->size)) return false;
    b->size = 0;
    return true;
}

static bool save_commit(struct local_save *s) {
    uint64_t id;
    if (!save_flush(s) || !save_finish(s) || getrandom(&id, sizeof(id), 0) != sizeof(id)) return false;
    char temp[40], proc[48];
    snprintf(temp, sizeof(temp), ".cops-%016" PRIx64 ".tmp", id);
    snprintf(proc, sizeof(proc), "/proc/self/fd/%d", s->fd);
    if (linkat(AT_FDCWD, proc, s->dir, temp, AT_SYMLINK_FOLLOW)) return false;
    int rc = close(s->fd);
    s->fd = -1;
    if (!rc && !renameat(s->dir, temp, s->dir, s->name)) return true;
    unlinkat(s->dir, temp, 0);
    return false;
}

static int publish_projection(struct local_save *s, struct output *out, int status) {
    if (status == DEFER || out->overflow) return DEFER;
    if (out->json) {
        if (out->size < 2 || strcmp(output_text(out) + out->size - 2, "}\n")) return DEFER;
        out->size -= 2;
        append(out, ",\"saved_to\":");
        write_json_string(out, s->path);
        append(out, "}\n");
    } else append(out, "%sSaved: %s\n", out->size ? "" : "\n", s->path);
    return !out->overflow && save_commit(s) ? status : DEFER;
}
